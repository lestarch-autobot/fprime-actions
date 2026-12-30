#!/usr/bin/env python3
"""Grade each module's Software Description Document and publish ``sdd/``
artifacts onto the baseline branch.

The grade is purely structural (no human or LLM adjudication) and derived
from the module's ``docs/sdd.md``.  It counts filled sections and tables,
never words:

    * bronze:   no SDD, or no filled introduction (a stock template)
    * silver:   the introduction is filled
    * gold:     the design section is also filled and the port table is
                present (when the component declares ports); requirements
                and the ground interface tables may be missing
    * platinum: every expected section is filled and every table is present:
                requirements, ports, one per interface kind the FPP model
                declares, and an idiosyncrasies table, which may be empty

A section is filled when it, or a subsection, holds any content (text, a
table, a diagram, code) and no placeholder marker; HTML comments are not
content.  The introduction is the section headed "Introduction" or
"Overview", or else the text directly under the document title.  The expected sections
are configurable through ``sdd.sections`` in the checklist config file
(``.github/module-checklist.yml``): a list of heading keywords.

Output layout (matching the checks publisher)::

    <dest>/<module>/<sdd-subdir>/summary.json
    <dest>/<module>/<sdd-subdir>/index.html
    <dest>/<module>/<sdd-subdir>/sdd.md      (verbatim copy, when present)
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# The shared config loader lives in the sibling coverage-common action.
_COMMON_SCRIPTS = str(Path(__file__).resolve().parents[2] / "coverage-common" / "scripts")
if _COMMON_SCRIPTS not in sys.path:
    sys.path.insert(0, _COMMON_SCRIPTS)

from _config import docs_site, load_config
from _doxygen import doxygen_class_page, find_component_classes
from _fpp import FppModel, load_module_model

SCHEMA_VERSION = 1

_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_DIVIDER_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\||$)")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# A table row holding no text, only pipes, dashes and spaces.
_EMPTY_ROW_RE = re.compile(r"^[\s|:\-]*\|[\s|:\-]*$")
# Markers of unwritten text.  Only markers count: ordinary words and
# phrases ("placeholder", "fill in", "to be done") appear in finished
# designs.
_PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBW|TBR|FIXME|XXX)\b|(?i:\btbd\b|\blorem ipsum\b)")

#: FPP item kind -> keywords that identify its interface table header.
TABLE_KEYWORDS = {
    "commands": ("command", "opcode", "mnemonic"),
    "telemetry": ("telemetry", "channel"),
    "events": ("event",),
    "parameters": ("parameter",),
    "ports": ("port",),
    "data_products": ("product", "record", "container"),
}


#: Heading keyword of each section a complete SDD holds.  A section matches
#: when its heading, numbering stripped, contains the keyword.
DEFAULT_SECTIONS = (
    "introduction",
    "requirements",
    "design",
    "ground interface",
    "example uses",
    "idiosyncrasies",
    "tests",
)
_INTRO_KEYWORDS = ("introduction", "overview")
_GROUND_KINDS = ("commands", "telemetry", "events", "parameters", "data_products")


@dataclass(frozen=True)
class SddThresholds:
    """What a complete SDD holds."""

    sections: tuple = DEFAULT_SECTIONS


def sdd_thresholds(config: dict) -> SddThresholds:
    """Read ``sdd:`` overrides from the checklist config, if any."""
    section = config.get("sdd") or {}
    for key in ("min_section_words", "silver_sections", "gold_sections", "gold_words"):
        if key in section:
            print(f"config: sdd.{key} is no longer used; the SDD grade does not count words", file=sys.stderr)
    sections = section.get("sections")
    if sections is None:
        return SddThresholds()
    if not isinstance(sections, list) or not all(isinstance(s, str) and s.strip() for s in sections):
        print("config: sdd.sections is not a list of headings; using the default", file=sys.stderr)
        return SddThresholds()
    return SddThresholds(sections=tuple(s.strip().lower() for s in sections))


@dataclass
class Section:
    title: str
    level: int = 0
    content_lines: int = 0
    placeholder_hits: int = 0
    tables: int = 0
    children: List["Section"] = field(default_factory=list)

    @property
    def key(self) -> str:
        """Heading text lowered, without numbering or markup."""
        return re.sub(r"^[\d.\s]+", "", re.sub(r"[`*_]", "", self.title)).strip().lower()

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    @property
    def own_filled(self) -> bool:
        """Holds content of its own, subsections aside, and no placeholder marker."""
        return bool(self.content_lines) and not self.placeholder_hits

    @property
    def filled(self) -> bool:
        """Holds content, here or in a subsection, and no placeholder marker."""
        nodes = list(self.walk())
        return any(n.content_lines for n in nodes) and not any(n.placeholder_hits for n in nodes)

    @property
    def has_table(self) -> bool:
        return any(n.tables for n in self.walk())


def _is_table_header(lines: List[str], i: int) -> bool:
    return "|" in lines[i] and i + 1 < len(lines) and bool(_DIVIDER_RE.match(lines[i + 1]))


def _is_fence(stripped: str, in_code: bool) -> bool:
    """Whether a stripped line opens or closes a fenced code block.

    A one-line span such as ```` ```code``` ```` opens nothing, and inside
    a block only a bare fence closes it.
    """
    if not stripped.startswith(("```", "~~~")):
        return False
    rest = stripped.lstrip(stripped[0])
    if in_code:
        return not rest
    return stripped[0] not in rest


def _keyword_in(keywords, text: str) -> bool:
    """Whether ``text`` holds one of the keywords as a whole word (or its plural)."""
    return any(re.search(rf"\b{re.escape(k)}s?\b", text) for k in keywords)


def _split_sections(lines: List[str]) -> List[Section]:
    """Split the document into its heading-delimited sections, in order.

    Each section records its own content lines, placeholder markers and
    tables, and the sections nested under it.  Any non-blank line that is
    not a heading or a table divider is content; code fences are content
    and are not searched for headings or placeholders.
    """
    sections: List[Section] = []
    current = Section(title="(preamble)")
    stack: List[Section] = []
    in_code = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if _is_fence(stripped, in_code):
            in_code = not in_code
            current.content_lines += 1
            continue
        if in_code:
            continue
        match = _HEADING_RE.match(line)
        if match:
            sections.append(current)
            level = len(line.lstrip()) - len(line.lstrip().lstrip("#"))
            current = Section(title=match.group(1).strip(), level=level)
            while stack and stack[-1].level >= level:
                stack.pop()
            if stack:
                stack[-1].children.append(current)
            stack.append(current)
            continue
        if not stripped or _DIVIDER_RE.match(line) or _EMPTY_ROW_RE.match(line):
            continue
        if _is_table_header(lines, i):
            current.tables += 1
        current.placeholder_hits += len(_PLACEHOLDER_RE.findall(line))
        current.content_lines += 1
    sections.append(current)
    return sections


def _table_kinds(lines: List[str], sections: List[Section]) -> List[str]:
    """FPP item kinds covered by interface tables in the document.

    A table covers a kind when its header row names it, or when it sits
    in a section whose heading names it.
    """
    kinds: set[str] = set()
    in_code = False
    for i, line in enumerate(lines):
        if _is_fence(line.strip(), in_code):
            in_code = not in_code
            continue
        if in_code or not _is_table_header(lines, i):
            continue
        header = line.lower()
        for kind, keywords in TABLE_KEYWORDS.items():
            if _keyword_in(keywords, header):
                kinds.add(kind)
    for section in sections:
        if not section.tables:
            continue
        for kind, keywords in TABLE_KEYWORDS.items():
            if _keyword_in(keywords, section.key):
                kinds.add(kind)
    return sorted(kinds)


def _find(sections: List[Section], *keywords: str) -> Optional[Section]:
    """The section headed by a keyword: one named exactly so, else the
    first whose heading holds it, preferring a filled one."""
    matches = [s for s in sections if s.key in keywords] or [
        s for s in sections if any(k in s.key for k in keywords)
    ]
    return next((s for s in matches if s.filled), matches[0] if matches else None)


def grade_sdd(
    text: Optional[str],
    thresholds: SddThresholds,
    model: Optional[FppModel] = None,
) -> dict:
    """Grade an SDD's text; ``text=None`` means no SDD exists (bronze).

    Returns a metrics dict including the ``tier`` and, in ``missing``, what
    keeps the document from platinum.
    """
    if text is None:
        return {"tier": "bronze", "has_sdd": False}

    # HTML comments are template guidance, not content; keep the line count.
    text = _HTML_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    lines = text.splitlines()
    sections = _split_sections(lines)
    headed = [s for s in sections if s.title != "(preamble)"]
    # The document title is not a section; text directly under it can
    # serve as the introduction.
    title = headed[0] if headed and headed[0].level == 1 else None
    if title is not None:
        headed = headed[1:]
    table_kinds = _table_kinds(lines, headed)

    # Which FPP item kinds the module declares, keyed like TABLE_KEYWORDS.
    declared: list[str] = []
    if model is not None:
        declared_items = {
            "commands": model.commands,
            "telemetry": model.telemetry,
            "events": model.events,
            "parameters": model.parameters,
            "ports": model.component_has_ports,
            "data_products": model.records or model.containers,
        }
        declared = [k for k in TABLE_KEYWORDS if declared_items[k]]

    def is_filled(*keywords: str) -> bool:
        section = _find(headed, *keywords)
        return section is not None and section.filled

    def has_table(*keywords: str) -> bool:
        return any(s.has_table for s in headed if any(k in s.key for k in keywords))

    # The introduction is a top-level section headed exactly so; without
    # that heading, the text directly under the title.
    top_level = min((s.level for s in headed), default=0)
    intros = [s for s in headed if s.level == top_level and s.key in _INTRO_KEYWORDS]
    if intros:
        has_intro = any(s.filled for s in intros)
    else:
        has_intro = title is not None and title.own_filled
    gold_missing: list[str] = []
    if not has_intro:
        gold_missing.append("introduction section")
    if not is_filled("design"):
        gold_missing.append("design section")
    if "ports" in declared and "ports" not in table_kinds:
        gold_missing.append("ports table")

    platinum_missing: list[str] = []
    for name in thresholds.sections:
        if name not in ("introduction", "design") and not is_filled(name):
            platinum_missing.append(f"{name} section")
    if not has_table("requirement"):
        platinum_missing.append("requirements table")
    for kind in _GROUND_KINDS:
        if kind in declared and kind not in table_kinds:
            platinum_missing.append(f"{kind.replace('_', ' ')} table")
    if not has_table("idiosyncras"):
        platinum_missing.append("idiosyncrasies table")

    tier = "bronze"
    if has_intro:
        tier = "silver"
        if not gold_missing:
            tier = "gold"
            if not platinum_missing:
                tier = "platinum"

    return {
        "tier": tier,
        "has_sdd": True,
        "sections": len(headed),
        "filled_sections": len([s for s in headed if s.filled]),
        "placeholder_hits": sum(s.placeholder_hits for s in sections),
        "table_kinds": table_kinds,
        "declared_kinds": sorted(declared),
        "missing": gold_missing + platinum_missing,
    }


CSS = """\
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
       margin: 0; padding: 1.5rem; color: #1f2328; }
h1 { margin: 0 0 0.25rem 0; font-size: 1.2rem; }
.meta { color: #57606a; font-size: 0.9rem; margin-bottom: 1rem; }
.meta a, table a { color: #0969da; text-decoration: none; }
table { border-collapse: collapse; min-width: 24rem; }
th, td { padding: 0.4rem 0.75rem; text-align: left; border-top: 1px solid #eaeef2; }
th { font-weight: 500; color: #57606a; font-size: 0.85rem; border-bottom: 1px solid #eaeef2; }
.badge { display: inline-block; padding: 0.05rem 0.55rem; border-radius: 2em;
         font-size: 0.78rem; font-weight: 600; border: 1px solid transparent; }
.badge-platinum { background: #eef1f4; color: #24292f; border-color: #afb8c1; }
.badge-gold     { background: #fff3c4; color: #7d5a00; border-color: #d4af37; }
.badge-silver   { background: #f0f0f0; color: #57606a; border-color: #c0c0c0; }
.badge-bronze   { background: #f5e0d1; color: #8a4412; border-color: #cd7f32; }
a.badge { text-decoration: none; }
.missing { color: #6e7781; font-style: italic; }
"""

METRIC_LABELS = [
    ("sections", "Sections"),
    ("filled_sections", "Filled sections"),
    ("placeholder_hits", "Placeholder markers"),
    ("table_kinds", "Interface tables"),
    ("declared_kinds", "FPP-declared kinds"),
    ("missing", "Missing for platinum"),
]


def render_page(
    module_path: str, metrics: dict, *, ref: str, commit: str, generated_at: str, subdirectory: str = "sdd"
) -> str:
    tier = metrics["tier"]
    # Relative path from the SDD page's directory up to the tree root.
    depth = len([part for part in f"{module_path}/{subdirectory}".split("/") if part])
    root = "../" * depth
    rows = []
    if metrics.get("has_sdd"):
        rendered = metrics.get("rendered_url")
        doc_html = '<a href="sdd.md">sdd.md</a>'
        if rendered:
            doc_html = (
                f'<a href="{html.escape(rendered)}">rendered view</a> &middot; '
                '<a href="sdd.md">raw markdown</a>'
            )
        rows.append(f"<tr><td>Document</td><td>{doc_html}</td></tr>")
        for key, label in METRIC_LABELS:
            value = metrics.get(key)
            if isinstance(value, list):
                value = ", ".join(value) if value else "none"
            rows.append(f"<tr><td>{label}</td><td>{html.escape(str(value))}</td></tr>")
    else:
        rows.append('<tr><td>Document</td><td><span class="missing">no docs/sdd.md found</span></td></tr>')
    doxygen = metrics.get("doxygen") or []
    if doxygen:
        links = " &middot; ".join(
            f'<a href="{html.escape(d["url"])}"><code>{html.escape(d["name"])}</code></a>'
            for d in doxygen
        )
        rows.append(f"<tr><td>API documentation (Doxygen)</td><td>{links}</td></tr>")
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>SDD \u2014 {html.escape(module_path)}</title>"
        f"<style>{CSS}</style></head><body>"
        f"<h1>Software Description Document \u2014 <code>{html.escape(module_path)}</code> "
        f'<a class="badge badge-{tier}" href="{root}grades.html#sdd-{tier}" '
        f'title="What {tier.capitalize()} means">{tier.capitalize()}</a></h1>'
        f'<div class="meta"><a href="../index.html">\u2190 module</a> &middot; '
        f"<code>{html.escape(ref)}</code> @ <code>{html.escape(commit[:12])}</code> "
        f"&middot; generated {html.escape(generated_at)}</div>"
        "<table><thead><tr><th>Metric</th><th>Value</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        "</body></html>\n"
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="Repository checkout root")
    parser.add_argument("--dest", type=Path, required=True, help="Output tree (baseline worktree)")
    parser.add_argument(
        "--modules-jsonl", type=Path, required=True,
        help="JSON-Lines module list from coverage-common/scripts/discover.py",
    )
    parser.add_argument(
        "--sdd-subdirectory", default="sdd",
        help='Subdirectory under each module for SDD artifacts (default: "sdd")',
    )
    parser.add_argument(
        "--config", type=Path, default=None,
        help="Checklist config file (e.g. .github/module-checklist.yml)",
    )
    parser.add_argument("--ref", default="", help="Source ref name")
    parser.add_argument("--commit", default="", help="Source commit SHA")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    config = load_config(args.config)
    thresholds = sdd_thresholds(config)
    site = docs_site(config)
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    modules: list[str] = []
    with args.modules_jsonl.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                modules.append(json.loads(line)["path"])

    for module_path in modules:
        module_dir = root / module_path
        sdd_path = module_dir / "docs" / "sdd.md"
        text = None
        if sdd_path.is_file():
            text = sdd_path.read_text(encoding="utf-8", errors="replace")
        metrics = grade_sdd(text, thresholds, load_module_model(module_dir))
        if site and args.ref:
            if text is not None:
                metrics["rendered_url"] = site.sdd_url(args.ref, module_path)
            metrics["doxygen"] = [
                {"name": name, "url": site.doxygen_url(args.ref, doxygen_class_page(name))}
                for name in find_component_classes(module_dir)
            ]

        out_dir = args.dest / module_path / args.sdd_subdirectory
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "summary.json").write_text(
            json.dumps(
                {
                    "schema": SCHEMA_VERSION,
                    "artifact": "sdd",
                    "generated_at": generated_at,
                    "ref": args.ref,
                    "commit": args.commit,
                    **metrics,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        (out_dir / "index.html").write_text(
            render_page(
                module_path,
                metrics,
                ref=args.ref,
                commit=args.commit,
                generated_at=generated_at,
                subdirectory=args.sdd_subdirectory,
            ),
            encoding="utf-8",
        )
        if text is not None:
            (out_dir / "sdd.md").write_text(text, encoding="utf-8")
        elif (out_dir / "sdd.md").exists():
            (out_dir / "sdd.md").unlink()

    print(f"check_sdd: wrote SDD grades for {len(modules)} module(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

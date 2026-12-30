#!/usr/bin/env python3
"""Run the static checklist checks for every discovered module and write
per-module ``checks/summary.json`` + ``checks/index.html`` artifacts.

The *static* checks (pure model/source/doc parsing -- R1-R8, D1-D5, I1,
I3, U3) run in-process here.  The build-level checks (D6, I2, I4, U1, U4,
U5, C1) are separate CI steps; their JSON-Lines records (written via each
script's ``--json-output``) can be merged in with ``--extra-results`` so
the published summary covers everything the pipeline ran.

Output layout (matching the coverage/codeql publishers)::

    <dest>/<module>/<checks-subdir>/summary.json
    <dest>/<module>/<checks-subdir>/index.html

With ``--tool-results`` (a directory of ``<module>/checklist.json`` and
``checklist.md`` written by fprime-auto-checklist, see the checklist-run
action), a module's checks are the ones the tool recorded -- the same check
ids, decided from the evidence of the CI jobs -- and its filled checklist is
published beside them::

    <dest>/<module>/<checklist-subdir>/checklist.md
    <dest>/<module>/<checklist-subdir>/checklist.json

Modules the tool produced nothing for fall back to the static checks here.

Exit code: 0 always by default (publisher mode); ``--gate`` exits 1 when
any check failed, for use as a CI gate.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import shutil
import sys
import tempfile
import urllib.parse
from pathlib import Path

import check_command_handlers
import check_dp_priorities
import check_dp_priority_configurable
import check_include_dependencies
import check_port_handlers
import check_req_commands
import check_req_data_products
import check_req_design_mapping
import check_req_events
import check_req_parameters
import check_req_parent_trace
import check_req_ports
import check_req_telemetry
import check_req_verification
import check_sm_actions
import check_ut_include_dependencies

SCHEMA_VERSION = 1

#: (check id, module) ordered as they appear on the report page.
STATIC_CHECKS = [
    ("R1", check_req_commands),
    ("R2", check_req_telemetry),
    ("R3", check_req_events),
    ("R4", check_req_parameters),
    ("R5", check_req_data_products),
    ("R6", check_req_ports),
    ("R7", check_req_parent_trace),
    ("R8", check_req_verification),
    ("D1", check_port_handlers),
    ("D2", check_command_handlers),
    ("D3", check_sm_actions),
    ("D4", check_dp_priorities),
    ("D5", check_req_design_mapping),
    ("I1", check_include_dependencies),
    ("I3", check_dp_priority_configurable),
    ("U3", check_ut_include_dependencies),
]

CATEGORY_LABELS = {
    "requirements": "Requirements",
    "design": "Design",
    "implementation": "Implementation",
    "unit-testing": "Unit Testing",
    "close-out": "Close-out",
}

CSS = """\
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
       margin: 0; padding: 1.5rem; color: #1f2328; }
h1 { margin: 0 0 0.25rem 0; font-size: 1.2rem; }
.meta { color: #57606a; font-size: 0.9rem; margin-bottom: 1rem; }
.meta a { color: #0969da; text-decoration: none; }
table { border-collapse: collapse; min-width: 40rem; }
th, td { padding: 0.4rem 0.75rem; text-align: left; border-top: 1px solid #eaeef2; vertical-align: top; }
th { font-weight: 500; color: #57606a; font-size: 0.85rem; border-bottom: 1px solid #eaeef2; }
.status { display: inline-block; padding: 0.05rem 0.55rem; border-radius: 2em;
          font-size: 0.78rem; font-weight: 600; }
.status-pass { background: #dafbe1; color: #116329; }
.status-fail { background: #ffebe9; color: #a40e26; }
.status-skip { background: #f0f0f0; color: #57606a; }
ul { margin: 0.25rem 0 0.25rem 1rem; padding: 0; font-size: 0.85rem; }
.section { font-weight: 600; background: #f6f8fa; }
.status-yes { background: #dafbe1; color: #116329; }
.status-no { background: #ffebe9; color: #a40e26; }
.status-na, .status-unchecked { background: #f0f0f0; color: #57606a; }
.status-review { background: #ddf4ff; color: #0550ae; }
td.item { max-width: 34rem; }
td.notes { font-size: 0.85rem; max-width: 44rem; overflow-wrap: anywhere; }
.by { color: #57606a; font-size: 0.78rem; white-space: nowrap; }
"""

#: Section titles of the Component Development Checklist.
SECTION_LABELS = {
    "1": "1. Requirements",
    "2": "2. Design",
    "3": "3. Implementation",
    "4": "4. Unit Testing",
    "5": "5. Close-Out",
}

#: Where the static-analysis results the checklist rows were decided from are published, per module
#: and overall: clang-tidy, and the rules fed in from another engine.
ANALYSIS_SUBDIR = "static-analysis"
ANALYSIS_LABEL = "Static Analysis (Checklist) [clang-tidy]"
#: These findings carry no severity; any of them grades gold.
ANALYSIS_SEVERITIES = ("error", "medium", "low")  # worst first
SEVERITY_LABELS = {"error": "High", "medium": "Medium", "low": "Low"}


def run_static_checks(module_path: str, root: Path, results_file: Path) -> None:
    for _check_id, mod in STATIC_CHECKS:
        argv = [
            "--module", str(root / module_path),
            "--json-output", str(results_file),
        ]
        try:
            mod.main(argv)
        except SystemExit:
            pass
        except Exception as exc:  # noqa: BLE001 -- one bad check must not kill the run
            print(f"ERROR: {mod.__name__} crashed on {module_path}: {exc}", file=sys.stderr)


def tool_checks(tool_results: Path | None, module_path: str) -> tuple[list[dict], dict, dict] | None:
    """(checks, row counts, the checklist document) the tool recorded for the module, or None when it has none."""
    if tool_results is None:
        return None
    try:
        doc = json.loads((tool_results / module_path / "checklist.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    checks = doc.get("checks") if isinstance(doc, dict) else None
    if not isinstance(checks, dict) or not isinstance(doc.get("items"), list):
        return None
    records = [c for c in checks.values() if isinstance(c, dict) and c.get("id") and c.get("category") in CATEGORY_LABELS]
    summary = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
    tool = doc.get("tool") if isinstance(doc.get("tool"), dict) else {}
    # The rows the checklist badge is graded from (see coverage-common _tiers.checklist_tier)
    items = [
        {
            "id": str(item["id"]),
            "status": str(item.get("status", "")),
            "stale": any(str(note).startswith("STALE") for note in item.get("notes") or []),
            "kind": str(item.get("kind", "")),
        }
        for item in doc["items"]
        if isinstance(item, dict) and item.get("id")
    ]
    return records, {"rows": summary, "tool_version": str(tool.get("version", "")), "items": items}, doc


def _linked(text: str) -> str:
    """Escaped text with its URLs made links."""
    return re.sub(
        r"https?://[^\s<>()\[\]]+",
        lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>',
        html.escape(str(text), quote=False),
    )


def _page(title: str, heading: str, meta: str, body: str) -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>{title}</title><style>{CSS}</style></head><body>"
        f"<h1>{heading}</h1>"
        f'<div class="meta">{meta}</div>{body}</body></html>\n'
    )


def render_checklist_page(
    module_path: str, doc: dict, *, ref: str, commit: str, generated_at: str, raw_href: str
) -> str:
    """The filled Component Development Checklist of a module: one row per checklist item."""
    rows = []
    section = None
    for item in doc.get("items") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        item_section = str(item.get("section") or str(item["id"]).split(".")[0])
        if item_section != section:
            section = item_section
            label = SECTION_LABELS.get(section, section)
            rows.append(f'<tr class="section"><td colspan="4">{html.escape(label)}</td></tr>')
        status = str(item.get("status", ""))
        css = re.sub(r"[^a-z]", "", status.lower()) or "unchecked"
        by = " by review" if item.get("kind") in ("review", "override") else ""
        at = f'<div class="by">@{html.escape(str(item["commit"])[:12])}{by}</div>' if item.get("commit") else ""
        notes = [str(n) for n in item.get("notes") or []]
        shown = "".join(f"<li>{_linked(n)}</li>" for n in notes[:20])
        if len(notes) > 20:
            shown += f"<li>... {len(notes) - 20} more</li>"
        rows.append(
            f"<tr><td><code>{html.escape(str(item['id']))}</code></td>"
            f'<td class="item">{html.escape(str(item.get("text", "")))}</td>'
            f'<td><span class="status status-{css}">{html.escape(status)}</span>{at}</td>'
            f'<td class="notes">{f"<ul>{shown}</ul>" if shown else ""}</td></tr>'
        )
    counts = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
    tool = doc.get("tool") if isinstance(doc.get("tool"), dict) else {}
    tally = ", ".join(f"{html.escape(str(k))} {int(v)}" for k, v in counts.items() if isinstance(v, int) and v)
    meta = (
        '<a href="../index.html">\u2190 module</a> &middot; '
        f"<code>{html.escape(ref)}</code> @ <code>{html.escape(commit[:12])}</code> "
        f"&middot; generated {html.escape(generated_at)}"
        f" &middot; checklist version {html.escape(str(doc.get('checklist_version', '')))}"
        f" &middot; filled by fprime-auto-checklist {html.escape(str(tool.get('version', '')))}"
        f' &middot; <a href="{html.escape(raw_href)}">Markdown</a>'
        + (f"<br>{tally}" if tally else "")
    )
    return _page(
        f"Checklist \u2014 {html.escape(module_path)}",
        f"Component Development Checklist \u2014 <code>{html.escape(module_path)}</code>",
        meta,
        "<table><thead><tr><th>#</th><th>Item</th><th>Status</th><th>Notes</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>",
    )


def analysis_findings(doc: dict) -> list[dict] | None:
    """The static-analysis findings the tool recorded for a module; None when the scan did not cover it."""
    scan = doc.get("codeql")
    if not isinstance(scan, dict) or not scan.get("ran") or not isinstance(scan.get("findings"), dict):
        return None
    found = [f for rule in scan["findings"].values() if isinstance(rule, list) for f in rule if isinstance(f, dict)]
    return sorted(
        found,
        key=lambda f: (
            ANALYSIS_SEVERITIES.index(finding_severity(f)),
            str(f.get("file")),
            int(f.get("line") or 0),
            str(f.get("rule")),
        ),
    )


def finding_severity(finding: dict) -> str:
    """error | medium | low, as the tool recorded it; a finding of a tool too old to say is medium."""
    severity = str(finding.get("severity") or "")
    return severity if severity in ANALYSIS_SEVERITIES else "medium"


def analysis_summary(findings: list[dict], suppressed: int) -> dict:
    count = len(findings)
    by_severity = {sev: sum(1 for f in findings if finding_severity(f) == sev) for sev in ANALYSIS_SEVERITIES}
    worst = next((sev for sev in ANALYSIS_SEVERITIES if by_severity[sev]), None)
    return {
        "findings": count,
        "by_severity": by_severity,
        "worst": worst,
        # coverage-common _tiers.codeql_tier: clean platinum, low/medium gold, error silver
        "tier": "platinum" if worst is None else ("silver" if worst == "error" else "gold"),
        "dismissed": suppressed,
        "label": ANALYSIS_LABEL,
        # Decides the static-analysis grade: it is what the checklist rows were decided from
        "graded": True,
    }


def source_link(finding: dict, repo_url: str, commit: str) -> str:
    """``file:line`` of a finding, linked to that line of the scanned commit when the repository is known."""
    path, line = str(finding.get("file", "")), int(finding.get("line") or 0)
    text = f"<code>{html.escape(path)}:{line}</code>"
    parts = path.split("/")
    if not repo_url or not commit or not path or path.startswith("/") or ".." in parts:
        return text
    url = f"{repo_url.rstrip('/')}/blob/{commit}/{urllib.parse.quote(path)}" + (f"#L{line}" if line > 0 else "")
    return f'<a href="{html.escape(url, quote=True)}">{text}</a>'


def render_analysis_page(
    title: str,
    findings: list[dict],
    *,
    back: str,
    ref: str,
    commit: str,
    generated_at: str,
    note: str = "",
    repo_url: str = "",
) -> str:
    rows = "".join(
        f"<tr><td><code>{html.escape(str(f.get('rule', '')))}</code></td>"
        f"<td>{SEVERITY_LABELS[finding_severity(f)]}</td>"
        f"<td>{source_link(f, repo_url, commit)}</td>"
        f'<td class="notes">{html.escape(str(f.get("message", "")))}</td></tr>'
        for f in findings
    )
    body = (
        "<table><thead><tr><th>Rule</th><th>Severity</th><th>Location</th><th>Message</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        if findings
        else "<p>No findings.</p>"
    )
    meta = (
        f"{back} &middot; <code>{html.escape(ref)}</code> @ <code>{html.escape(commit[:12])}</code> "
        f"&middot; generated {html.escape(generated_at)} &middot; {len(findings)} finding(s)"
        + (f"<br>{html.escape(note)}" if note else "")
    )
    return _page(f"{ANALYSIS_LABEL} \u2014 {html.escape(title)}", f"{ANALYSIS_LABEL} \u2014 <code>{html.escape(title)}</code>", meta, body)


def publish_analysis(out_dir: Path, summary: dict | None, page: str) -> None:
    """Write a static-analysis summary and page, or remove a stale one when there is none."""
    if summary is None:
        if out_dir.is_dir():
            shutil.rmtree(out_dir)
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (out_dir / "index.html").write_text(page, encoding="utf-8")


def normalize_module(record_module: str, root: Path) -> str:
    """Reduce an absolute or root-relative module path to root-relative."""
    path = Path(record_module)
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix().strip("/")


def render_module_page(
    module_path: str, checks: list[dict], *, ref: str, commit: str, generated_at: str
) -> str:
    """The checks of a module the checklist tool filled no checklist for."""
    rows = []
    for category in CATEGORY_LABELS:
        in_category = [c for c in checks if c.get("category") == category]
        if not in_category:
            continue
        rows.append(
            f'<tr class="section"><td colspan="4">{html.escape(CATEGORY_LABELS[category])}</td></tr>'
        )
        for check in in_category:
            status = check.get("status", "skip")
            if status not in ("pass", "fail", "skip"):
                status = "skip"
            failures = check.get("failures") or []
            notes = ""
            if failures:
                items = "".join(f"<li>{html.escape(f)}</li>" for f in failures[:20])
                more = f"<li>... {len(failures) - 20} more</li>" if len(failures) > 20 else ""
                notes = f"<ul>{items}{more}</ul>"
            elif check.get("detail"):
                notes = html.escape(str(check["detail"]))
            rows.append(
                f"<tr><td><code>{html.escape(check.get('id', '?'))}</code></td>"
                f"<td>{html.escape(check.get('name', ''))}</td>"
                f'<td><span class="status status-{status}">{status.upper()}</span></td>'
                f"<td>{notes}</td></tr>"
            )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>Checks \u2014 {html.escape(module_path)}</title>"
        f"<style>{CSS}</style></head><body>"
        f"<h1>Checklist checks \u2014 <code>{html.escape(module_path)}</code></h1>"
        f'<div class="meta"><a href="../index.html">\u2190 module</a> &middot; '
        f"<code>{html.escape(ref)}</code> @ <code>{html.escape(commit[:12])}</code> "
        f"&middot; generated {html.escape(generated_at)}"
        " &middot; no filled checklist: the static checks only</div>"
        "<table><thead><tr><th>ID</th><th>Check</th><th>Status</th><th>Notes</th></tr></thead>"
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
        "--checks-subdirectory", default="checks",
        help='Subdirectory under each module for check artifacts (default: "checks")',
    )
    parser.add_argument(
        "--extra-results", type=Path, action="append", default=[],
        help="JSON-Lines file(s) of additional check results to merge (from build-level checks)",
    )
    parser.add_argument(
        "--tool-results", type=Path, default=None,
        help="Directory of <module>/checklist.json + checklist.md written by fprime-auto-checklist",
    )
    parser.add_argument(
        "--checklist-subdirectory", default="checklist",
        help='Subdirectory under each module for the filled checklist (default: "checklist")',
    )
    parser.add_argument("--ref", default="", help="Source ref name")
    parser.add_argument("--commit", default="", help="Source commit SHA")
    parser.add_argument("--repo-url", default="", help="Repository URL; findings link to their source line when given")
    parser.add_argument(
        "--gate", action="store_true",
        help="Exit non-zero when any check failed (CI gate mode)",
    )
    args = parser.parse_args(argv)

    root = args.root.resolve()
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    modules = []
    with args.modules_jsonl.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                modules.append(json.loads(line)["path"])

    scratch_dir = tempfile.TemporaryDirectory(prefix="component-checks-")
    results_file = Path(scratch_dir.name) / "_checks_results.jsonl"

    from_tool = {m: found for m in modules if (found := tool_checks(args.tool_results, m)) is not None}
    for module_path in modules:
        if module_path not in from_tool:
            run_static_checks(module_path, root, results_file)

    by_module: dict[str, list[dict]] = {m: list(from_tool[m][0]) if m in from_tool else [] for m in modules}
    all_findings: list[dict] = []
    all_suppressed = 0
    scanned = 0
    sources = [results_file] + list(args.extra_results)
    for source in sources:
        if not source.is_file():
            continue
        with source.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                module_path = normalize_module(record.get("module", ""), root)
                if module_path in by_module:
                    # Last record for a given check id wins.
                    by_module[module_path] = [
                        c for c in by_module[module_path] if c.get("id") != record.get("id")
                    ] + [record]
                else:
                    print(
                        f"WARNING: dropping result for unknown module "
                        f"'{record.get('module', '')}'",
                        file=sys.stderr,
                    )
    scratch_dir.cleanup()

    any_failed = False
    for module_path, checks in by_module.items():
        checks.sort(key=lambda c: (c.get("category", ""), c.get("id", "")))
        passed = sum(1 for c in checks if c.get("status") == "pass")
        failed = sum(1 for c in checks if c.get("status") == "fail")
        skipped = sum(1 for c in checks if c.get("status") == "skip")
        any_failed = any_failed or failed > 0
        out_dir = args.dest / module_path / args.checks_subdirectory
        out_dir.mkdir(parents=True, exist_ok=True)
        checklist = {}
        checklist_href = ""
        checklist_dir = args.dest / module_path / args.checklist_subdirectory
        if module_path in from_tool:
            checklist = from_tool[module_path][1]
            checklist_dir.mkdir(parents=True, exist_ok=True)
            for name in ("checklist.md", "checklist.json"):
                source = args.tool_results / module_path / name
                if source.is_file():
                    shutil.copyfile(source, checklist_dir / name)
            checklist_href = f"../{args.checklist_subdirectory}/checklist.md"
            doc = from_tool[module_path][2]
            findings = analysis_findings(doc)
            scan = doc.get("codeql") if isinstance(doc.get("codeql"), dict) else {}
            suppressed = sum(len(v) for v in (scan.get("suppressed") or {}).values() if isinstance(v, list))
            aside = int(scan.get("autocode_findings") or 0)
            publish_analysis(
                args.dest / module_path / ANALYSIS_SUBDIR,
                None if findings is None else analysis_summary(findings, suppressed),
                render_analysis_page(
                    module_path,
                    findings or [],
                    back='<a href="../index.html">\u2190 module</a>',
                    ref=args.ref,
                    commit=args.commit,
                    generated_at=generated_at,
                    note=f"{aside} finding(s) in auto-coded files were set aside." if aside else "",
                    repo_url=args.repo_url,
                ),
            )
            if findings is not None:
                scanned += 1
                all_findings += findings
                all_suppressed += suppressed
        elif args.tool_results is not None and checklist_dir.is_dir():
            # The tool ran but not for this module: a checklist of an older commit must not stay published.
            shutil.rmtree(checklist_dir)
        if args.tool_results is not None and module_path not in from_tool:
            publish_analysis(args.dest / module_path / ANALYSIS_SUBDIR, None, "")
        (out_dir / "summary.json").write_text(
            json.dumps(
                {
                    "schema": SCHEMA_VERSION,
                    "generated_at": generated_at,
                    "ref": args.ref,
                    "commit": args.commit,
                    "passed": passed,
                    "failed": failed,
                    "skipped": skipped,
                    "checks": checks,
                    **({"checklist": checklist} if checklist else {}),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        if module_path in from_tool:
            # The page of a filled checklist is the checklist itself, row by row
            page = render_checklist_page(
                module_path,
                from_tool[module_path][2],
                ref=args.ref,
                commit=args.commit,
                generated_at=generated_at,
                raw_href=checklist_href,
            )
        else:
            page = render_module_page(
                module_path, checks, ref=args.ref, commit=args.commit, generated_at=generated_at
            )
        (out_dir / "index.html").write_text(page, encoding="utf-8")

    if args.tool_results is not None:
        publish_analysis(
            args.dest / ANALYSIS_SUBDIR,
            analysis_summary(all_findings, all_suppressed) if scanned else None,
            render_analysis_page(
                f"{scanned} module(s)",
                all_findings,
                back='<a href="../index.html">\u2190 all modules</a>',
                ref=args.ref,
                commit=args.commit,
                generated_at=generated_at,
                repo_url=args.repo_url,
            ),
        )

    print(f"run_checks: wrote check summaries for {len(by_module)} module(s)", file=sys.stderr)
    return 1 if (args.gate and any_failed) else 0


if __name__ == "__main__":
    sys.exit(main())

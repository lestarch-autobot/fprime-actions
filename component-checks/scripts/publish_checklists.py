#!/usr/bin/env python3
"""Fill the F´ Component Development Checklist for every module with
``fprime-auto-checklist`` and publish it.

For each module of the discovery list the tool is run at the close-out
stage; a checklist committed beside the module (``docs/checklist.md``)
is passed as ``--previous`` so the rows a reviewer decided are carried
and only the automatable rows are redone.  Outputs:

    <dest>/<module>/<checks-subdir>/checklist.md   the filled checklist
    <dest>/<module>/<checks-subdir>/summary.json   counts read by catalog.py
    <dest>/<module>/<checks-subdir>/index.html     the checklist as a page

``summary.json`` keeps the ``passed`` / ``failed`` / ``skipped`` keys of
the earlier component checks (YES / NO / REVIEW + UNCHECKED), so the
landing-page badge is computed from the checklist rows.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA_VERSION = 2

SECTION_CATEGORY = {
    "1": "requirements",
    "2": "design",
    "3": "implementation",
    "4": "unit-testing",
    "5": "close-out",
}
CATEGORY_LABELS = {
    "requirements": "1. Requirements",
    "design": "2. Design",
    "implementation": "3. Implementation",
    "unit-testing": "4. Unit Testing",
    "close-out": "5. Close-Out",
}
#: Checklist status -> status of the summary.json check entry.
STATUS_MAP = {"YES": "pass", "NO": "fail", "N/A": "na", "REVIEW": "skip", "UNCHECKED": "skip"}
STATUS_CLASS = {"YES": "pass", "NO": "fail", "N/A": "na", "REVIEW": "review", "UNCHECKED": "skip"}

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
          font-size: 0.78rem; font-weight: 600; white-space: nowrap; }
.status-pass { background: #dafbe1; color: #116329; }
.status-fail { background: #fff1e5; color: #953800; }
.status-na { background: #f6f8fa; color: #57606a; }
.status-review { background: #ddf4ff; color: #0550ae; }
.status-skip { background: #eaeef2; color: #1f2328; }
ul { margin: 0.25rem 0 0.25rem 1rem; padding: 0; font-size: 0.85rem; }
.section { font-weight: 600; background: #f6f8fa; }
"""


def run_tool(
    module_path: str,
    root: Path,
    out_md: Path,
    out_json: Path,
    work_dir: Path,
    *,
    tool: str,
    previous_name: str,
    tool_args: list[str],
) -> bool:
    """Run the checklist tool for one module; True when it wrote both outputs."""
    command = [
        tool, "run",
        "--module", module_path,
        "--stage", "closeout",
        "-o", str(out_md),
        "--json-output", str(out_json),
        "--work-dir", str(work_dir),
    ]
    previous = root / module_path / previous_name
    if previous.is_file():
        command += ["--previous", str(previous)]
    command += tool_args
    # The exit status reports open rows, not a tool failure: the outputs decide.
    proc = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)  # noqa: S603
    if out_md.is_file() and out_json.is_file():
        return True
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-5:])
    print(f"ERROR: {tool} produced no checklist for {module_path} (exit {proc.returncode}):\n{tail}", file=sys.stderr)
    return False


def summarize(doc: dict) -> dict:
    """Reduce the tool's JSON to the summary.json counts and per-row entries."""
    checks = []
    counts = {"pass": 0, "fail": 0, "skip": 0, "na": 0}
    review = 0
    for item in doc.get("items") or []:
        verdict = str(item.get("status", "UNCHECKED"))
        status = STATUS_MAP.get(verdict, "skip")
        counts[status] += 1
        review += verdict == "REVIEW"
        notes = [str(n) for n in item.get("notes") or []]
        checks.append(
            {
                "id": str(item.get("id", "?")),
                "name": str(item.get("text", "")),
                "category": SECTION_CATEGORY.get(str(item.get("section", "")), "close-out"),
                "status": status,
                "verdict": verdict,
                "decided_by": item.get("kind") or "tool",
                "failures": notes if status == "fail" else [],
                "notes": notes,
            }
        )
    return {
        "passed": counts["pass"],
        "failed": counts["fail"],
        "skipped": counts["skip"],
        "not_applicable": counts["na"],
        "review": review,
        "unchecked": counts["skip"] - review,
        "checks": checks,
    }


def render_module_page(
    module_path: str, summary: dict, *, tool_label: str, ref: str, commit: str, generated_at: str
) -> str:
    rows = []
    checks = summary["checks"]
    for category, label in CATEGORY_LABELS.items():
        in_category = [c for c in checks if c.get("category") == category]
        if not in_category:
            continue
        rows.append(f'<tr class="section"><td colspan="4">{html.escape(label)}</td></tr>')
        for check in in_category:
            verdict = check["verdict"]
            css = STATUS_CLASS.get(verdict, "skip")
            by = check.get("decided_by")
            suffix = "" if by in (None, "tool") else f" ({html.escape(str(by))})"
            notes = "".join(f"<li>{html.escape(n)}</li>" for n in check["notes"])
            rows.append(
                f"<tr><td><code>{html.escape(check['id'])}</code></td>"
                f"<td>{html.escape(check['name'])}</td>"
                f'<td><span class="status status-{css}">{html.escape(verdict)}</span>{suffix}</td>'
                f"<td>{f'<ul>{notes}</ul>' if notes else ''}</td></tr>"
            )
    counts = (
        f"{summary['passed']} yes &middot; {summary['failed']} no &middot; "
        f"{summary['not_applicable']} n/a &middot; {summary['review']} review &middot; "
        f"{summary['unchecked']} unchecked"
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>Checklist \u2014 {html.escape(module_path)}</title>"
        f"<style>{CSS}</style></head><body>"
        f"<h1>Component Development Checklist \u2014 <code>{html.escape(module_path)}</code></h1>"
        f'<div class="meta"><a href="../index.html">\u2190 module</a> &middot; '
        f"<code>{html.escape(ref)}</code> @ <code>{html.escape(commit[:12])}</code> "
        f"&middot; generated {html.escape(generated_at)} by {html.escape(tool_label)} "
        f'&middot; <a href="checklist.md">checklist.md</a><br>{counts}</div>'
        "<table><thead><tr><th>Item</th><th>Description</th><th>Status</th><th>Notes</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        "</body></html>\n"
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path("."), help="Repository checkout root")
    parser.add_argument("--dest", type=Path, required=True, help="Output tree (baseline worktree)")
    parser.add_argument(
        "--modules-jsonl", type=Path, required=True,
        help="JSON-Lines module list from coverage-common/scripts/discover.py",
    )
    parser.add_argument(
        "--checks-subdirectory", default="checks",
        help='Subdirectory under each module for checklist artifacts (default: "checks")',
    )
    parser.add_argument("--tool", default="fprime-auto-checklist", help="Checklist tool executable")
    parser.add_argument(
        "--tool-args", default="",
        help="Extra arguments for every `fprime-auto-checklist run` (shell-quoted), e.g. "
        "'--analyzer clang-tidy --hardware-from-ci'",
    )
    parser.add_argument(
        "--previous-name", default="docs/checklist.md",
        help="Committed checklist, relative to the module, whose review decisions are carried",
    )
    parser.add_argument("--ref", default="", help="Source ref name")
    parser.add_argument("--commit", default="", help="Source commit SHA")
    parser.add_argument("--gate", action="store_true", help="Exit non-zero when any checklist row is NO")
    args = parser.parse_args(argv)

    if shutil.which(args.tool) is None:
        print(f"ERROR: '{args.tool}' not found; install fprime-auto-checklist first", file=sys.stderr)
        return 2

    root = args.root.resolve()
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tool_args = shlex.split(args.tool_args)
    modules = [json.loads(line)["path"] for line in args.modules_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]

    written = 0
    any_failed = False
    with tempfile.TemporaryDirectory(prefix="component-checklists-") as scratch:
        for index, module_path in enumerate(modules):
            work = Path(scratch) / str(index)
            work.mkdir()
            out_md, out_json = work / "checklist.md", work / "checklist.json"
            if not run_tool(
                module_path, root, out_md, out_json, work / "work",
                tool=args.tool, previous_name=args.previous_name, tool_args=tool_args,
            ):
                continue
            doc = json.loads(out_json.read_text(encoding="utf-8"))
            summary = summarize(doc)
            any_failed = any_failed or summary["failed"] > 0
            tool = doc.get("tool") if isinstance(doc.get("tool"), dict) else {}
            tool_label = f"{tool.get('name', 'fprime-auto-checklist')} {tool.get('version', '')}".strip()
            out_dir = args.dest / module_path / args.checks_subdirectory
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out_md, out_dir / "checklist.md")
            (out_dir / "summary.json").write_text(
                json.dumps(
                    {
                        "schema": SCHEMA_VERSION,
                        "generated_at": generated_at,
                        "ref": args.ref,
                        "commit": args.commit,
                        "tool": tool_label,
                        "checklist_version": doc.get("checklist_version"),
                        "checklist": "checklist.md",
                        **summary,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            (out_dir / "index.html").write_text(
                render_module_page(
                    module_path, summary, tool_label=tool_label,
                    ref=args.ref, commit=args.commit, generated_at=generated_at,
                ),
                encoding="utf-8",
            )
            written += 1

    print(f"publish_checklists: wrote {written} of {len(modules)} checklist(s)", file=sys.stderr)
    if written < len(modules):
        return 1
    return 1 if (args.gate and any_failed) else 0


if __name__ == "__main__":
    sys.exit(main())

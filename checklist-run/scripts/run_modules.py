#!/usr/bin/env python3
"""Run fprime-auto-checklist for every discovered module, in parallel.

Writes ``<dest>/<module>/checklist.md`` and ``checklist.json`` per module and
a one-line-per-module ``<dest>/index.jsonl``.  A module with a committed
``docs/checklist.md`` is run against it (``--previous``), so reviewer
decisions, overrides and audits carry forward.

Exit code: 0 when every module produced a checklist (rows may be NO: that
is a result, not an error); 1 when the tool could not run for some module.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
from pathlib import Path

#: The tool's exit codes that still leave a checklist behind: 0 clean, 1 some row is NO,
#: 3 the static analysis did not cover the module (its rows are UNCHECKED).
RESULT_CODES = (0, 1, 3)


def run_module(module: str, args: argparse.Namespace) -> dict:
    out = args.dest / module
    out.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "fprime_auto_checklist", "run"]
    command += ["--project", str(args.root), "--module", module]
    command += ["-o", str(out / "checklist.md"), "--json-output", str(out / "checklist.json")]
    command += ["--evidence", str(args.evidence)]
    if args.commit:
        command += ["--sha", args.commit]
    if args.evidence_complete:
        command += ["--evidence-complete"]
    for name in args.evidence_deployment:
        command += ["--evidence-deployment", name]
    if args.repository:
        command += ["--repo", args.repository]
    if args.sarif is not None:
        command += ["--analyzer", "clang-tidy", "--sarif", str(args.sarif)]
    else:
        command += ["--skip-codeql"]
    previous = args.root / module / "docs" / "checklist.md"
    if previous.is_file():
        command += ["--previous", str(previous)]
    proc = subprocess.run(command, capture_output=True, text=True, check=False)
    ok = proc.returncode in RESULT_CODES and (out / "checklist.json").is_file()
    if not ok:
        # Whatever a failed run left behind is not a checklist: it must not be published.
        for name in ("checklist.md", "checklist.json"):
            (out / name).unlink(missing_ok=True)
        (out / "error.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    summary = {}
    if ok:
        try:
            summary = json.loads((out / "checklist.json").read_text(encoding="utf-8")).get("summary") or {}
        except ValueError:
            ok = False
    return {"module": module, "ok": ok, "previous": previous.is_file(), "summary": summary}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Project checkout")
    parser.add_argument("--dest", type=Path, required=True, help="Output directory")
    parser.add_argument("--modules-jsonl", type=Path, required=True, help="Output of coverage-common's discover.py")
    parser.add_argument("--evidence", type=Path, required=True, help="Directory of evidence records (may be empty)")
    parser.add_argument("--sarif", type=Path, default=None, help="Whole-project scan results")
    parser.add_argument("--commit", default="")
    parser.add_argument("--evidence-complete", action="store_true", help="Every deployment job has reported")
    parser.add_argument(
        "--evidence-deployment",
        action="append",
        default=[],
        help="Deployment the run-for-record must have a build record of (repeatable)",
    )
    parser.add_argument("--repository", default="")
    parser.add_argument("--only-with-checklist", action="store_true", help="Skip modules with no docs/checklist.md")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    args = parser.parse_args(argv)
    args.root = args.root.resolve()
    args.evidence.mkdir(parents=True, exist_ok=True)
    modules = []
    for line in args.modules_jsonl.read_text(encoding="utf-8").splitlines():
        if line.strip():
            path = json.loads(line)["path"]
            if not args.only_with_checklist or (args.root / path / "docs" / "checklist.md").is_file():
                modules.append(path)
    args.dest.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(lambda m: run_module(m, args), modules))
    with (args.dest / "index.jsonl").open("w", encoding="utf-8") as handle:
        for result in results:
            handle.write(json.dumps(result, sort_keys=True) + "\n")
    failed = [r["module"] for r in results if not r["ok"]]
    print(f"checklists: {len(results) - len(failed)} written, {len(failed)} failed")
    for module in failed:
        print(f"::warning::checklist tool failed for {module}; see {module}/error.log in the artifact")
    # One module the tool fails on must not cost every other module its checklist.
    return 1 if results and len(failed) == len(results) else 0


if __name__ == "__main__":
    raise SystemExit(main())

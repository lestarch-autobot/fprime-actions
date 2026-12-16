#!/usr/bin/env python3
"""Write one hardware-run evidence record without the checklist tool.

Hardware runners are often small self-hosted machines; this needs only the
Python standard library.  The record is the same JSON line that
``fprime-auto-checklist evidence hardware`` writes.
"""

import argparse
import json
import os
from pathlib import Path


_PASS = ("pass", "success")
_FAIL = ("fail", "failure", "cancelled", "skipped", "timed_out")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="Deployment name; joins this run to its build record")
    parser.add_argument("--platform", default="")
    parser.add_argument("--status", default="pass", help="pass/fail, or a GitHub step outcome")
    parser.add_argument("--sha", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--output", "-o", type=Path, required=True)
    args = parser.parse_args()
    env = os.environ
    source = {"workflow": env.get("GITHUB_WORKFLOW", ""), "job": env.get("GITHUB_JOB", ""), "event": env.get("GITHUB_EVENT_NAME", "")}
    if env.get("GITHUB_SERVER_URL") and env.get("GITHUB_REPOSITORY") and env.get("GITHUB_RUN_ID"):
        source["run_url"] = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    status = args.status.strip().lower()
    sha = args.sha.strip().lower()
    if status not in _PASS + _FAIL:
        parser.error(f"--status {args.status!r} is not pass, fail, or a GitHub step outcome")
    if len(sha) not in (40, 64) or any(c not in "0123456789abcdef" for c in sha):
        parser.error("--sha must be the full commit id the job ran")
    if not args.platform.strip():
        parser.error("--platform is required: a hardware run is joined to the build of the same platform")
    record = {
        "schema": 1,
        "kind": "hardware",
        "status": "pass" if status in _PASS else "fail",
        "deployment": args.name,
        "sha": sha,
        "platform": args.platform.strip(),
        "source": {k: v for k, v in source.items() if v},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")
    print(f"wrote 1 hardware evidence record to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

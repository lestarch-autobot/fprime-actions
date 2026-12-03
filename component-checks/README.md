# nasa/fprime-actions/component-checks

Component checklist checks: a set of standalone CI-gate scripts covering the
F´ component development checklist (requirements, design, implementation,
unit testing, close-out), plus a composite action that publishes each
module's filled checklist to the baseline branch (`coverage/<ref-name>`) and adds a **Checks**
badge column to the checklist landing page, next to the existing coverage
and CodeQL (static analysis) badges.


## The check scripts

Every script lives in [`scripts/`](scripts/), takes `--module <dir>`, prints
a clear, actionable message per problem, and exits non-zero on failure so it
can run directly as a CI gate. Each also supports `--json-output <file>` to
append a JSON-Lines record for aggregation, and `--requirements <file>` to
override the requirements source (default: the module's `docs/*.md` /
`docs/*.csv` requirement tables).

### Requirements

| ID | Script                       | Verifies                                                     |
|----|------------------------------|--------------------------------------------------------------|
| R1 | `check_req_commands.py`      | A requirement references every FPP command                   |
| R2 | `check_req_telemetry.py`     | A requirement references every telemetry channel             |
| R3 | `check_req_events.py`        | A requirement references every event (EVR)                   |
| R4 | `check_req_parameters.py`    | A requirement references every parameter                     |
| R5 | `check_req_data_products.py` | A requirement references every data product                  |
| R6 | `check_req_ports.py`         | A requirement references every port/interface                |
| R7 | `check_req_parent_trace.py`  | Every requirement traces to a parent (Parent/Trace column)   |
| R8 | `check_req_verification.py`  | Every requirement has a verification method (T/A/I/D)        |

### Design

| ID | Script                        | Verifies                                                     |
|----|-------------------------------|--------------------------------------------------------------|
| D1 | `check_port_handlers.py`      | Every typed input port has a `<port>_handler` override       |
| D2 | `check_command_handlers.py`   | Every command has a `<CMD>_cmdHandler`                       |
| D3 | `check_sm_actions.py`         | Every state-machine action has an `action_<name>` impl       |
| D4 | `check_dp_priorities.py`      | Every data product container has a `default priority`        |
| D5 | `check_req_design_mapping.py` | Every requirement maps to a design artifact                  |
| D6 | `check_fpp_generate.py`       | FPP passes `fpp-check` (and optionally `fprime-util build`)  |

### Implementation

| ID | Script                              | Verifies                                                |
|----|-------------------------------------|----------------------------------------------------------|
| I1 | `check_include_dependencies.py`     | Source `#include` deps are declared in CMakeLists         |
| I2 | `check_build_warnings.py`           | Builds (or scans build logs) with zero compiler warnings  |
| I3 | `check_dp_priority_configurable.py` | Data product priorities configurable via command/param    |
| I4 | `check_static_analysis.py`          | No CodeQL SARIF findings at/above a severity threshold    |

### Unit testing

| ID | Script                             | Verifies                                                  |
|----|------------------------------------|------------------------------------------------------------|
| U1 | `check_ut_artifacts.py`            | UT results are published (e.g. on the coverage branch)     |
| U3 | `check_ut_include_dependencies.py` | UT `#include` deps are declared in the module's CMake      |
| U4 | `check_leaks.py`                   | `fprime-util check --leak` passes with no leaks            |
| U5 | `check_coverage_threshold.py`      | Line coverage meets a configurable threshold               |

### Close-out

| ID | Script                    | Verifies                                                       |
|----|---------------------------|----------------------------------------------------------------|
| C1 | `check_topology_build.py` | Component is instantiated and the topology builds per target   |

The FPP model is read with a lightweight regex-level parser (no build cache
needed); the requirements source is the SDD requirement table
(`Requirement | Description | [Parent] | Verification Method`, plus optional
`Design` column) or a CSV with equivalent columns.

## The publish action

The composite action in this directory fills the F´ Component Development
Checklist for every module discovered by
`coverage-common/scripts/discover.py` with
[`fprime-auto-checklist`](https://github.com/LeStarch/fprime-auto-checklist)
(`scripts/publish_checklists.py`), writes

- `<module>/checks/checklist.md` — the filled checklist,
- `<module>/checks/index.html` — the same rows as a page,
- `<module>/checks/summary.json` — the row counts,

to the baseline branch, and regenerates `index.html`/`catalog.json` so every
module row carries a **Checks** badge computed from the checklist rows
(YES = passed, NO = failed, REVIEW/UNCHECKED = open; N/A rows are not
graded). Platinum is a complete checklist: no NO row and no open row.
Otherwise the share of YES rows among YES + NO + open rows decides: gold
>= 90%, silver >= 80%, bronze below.

A checklist committed beside a module (`docs/checklist.md`) is passed to the
tool as `--previous`: the rows a reviewer decided are carried (or marked
STALE when their inputs changed) and every row a tool can decide is redone.

The workflow must install `fprime-auto-checklist` and its analyzer and
generate the build cache before this action runs; the action does not
install anything.  The standalone check scripts and `run_checks.py` remain
for use as individual CI gates.

## Required permissions

```yaml
permissions:
  contents: write
  checks: read     # the CI-status row (5.5) reads the commit's check runs
```

## Inputs

| Input                    | Default                        | Description                                                    |
|--------------------------|--------------------------------|----------------------------------------------------------------|
| `working-directory`      | `.`                            | Repository checkout root (modules discovered here).            |
| `baseline-branch-prefix` | `coverage`                     | Prefix applied to `<ref-name>` to form the baseline branch.    |
| `checks-subdirectory`    | `checks`                       | Subdirectory under each module holding the checklist.          |
| `checklist-args`         | `""`                           | Extra arguments for every `fprime-auto-checklist run`, e.g. `--analyzer clang-tidy --hardware-from-ci`. |
| `ci-ignore`              | `""`                           | Newline-separated check-run names row 5.5 ignores (the job running this action). |
| `github-token`           | `${{ github.token }}`          | Token used to read the commit's check runs.                    |
| `config-file`            | `.github/module-checklist.yml` | Checklist config file (coverage tier thresholds; Checks badge cut-offs are fixed: platinum no NO or open row, gold >= 90% YES, silver >= 80%). |

## Outputs

| Output            | Description                                              |
|-------------------|----------------------------------------------------------|
| `baseline-branch` | Name of the baseline branch written (e.g. `coverage/devel`). |

## Usage

```yaml
name: "Component Checks"
on:
  push:
    branches: [devel, release/**]
permissions:
  contents: write
  checks: read
jobs:
  component-checks:
    runs-on: ubuntu-latest
    concurrency:
      group: baseline-publish-${{ github.ref }}
      cancel-in-progress: false
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      # ... install fprime-auto-checklist + its analyzer, generate the build cache ...
      - uses: nasa/fprime-actions/component-checks@devel
        with:
          checklist-args: "--analyzer clang-tidy"
          ci-ignore: component-checks
```

Run a single check locally:

```console
$ python3 component-checks/scripts/check_req_commands.py --module Svc/CmdDispatcher
```

Or everything as a gate:

```console
$ python3 coverage-common/scripts/discover.py --root . > /tmp/modules.jsonl
$ PYTHONPATH=component-checks/scripts python3 component-checks/scripts/run_checks.py \
    --root . --dest /tmp/checks --modules-jsonl /tmp/modules.jsonl --gate
```

## Tests

```console
$ python3 component-checks/tests/test_checks.py
```

No external dependencies; the runner exits non-zero on any failure.


# nasa/fprime-actions/component-checks

Component checklist checks: a set of standalone CI-gate scripts covering the
F´ component development checklist (requirements, design, implementation,
unit testing, close-out), plus a composite action that publishes per-module
results to the baseline branch (`coverage/<ref-name>`) and adds a **Checks**
badge column to the checklist landing page, next to the existing coverage
and CodeQL (static analysis) badges.

Post-merge/git-side steps of the checklist (test code committed to git, CI
pipeline status) are intentionally **not** implemented here.

## Run-for-record checklists

With `checklist: true` the action also fills every module's checklist with
[fprime-auto-checklist](https://github.com/LeStarch/fprime-auto-checklist)
from the evidence this commit's other workflow runs uploaded (see
[`checklist-run`](../checklist-run/)), and publishes
`<module>/checklist/checklist.md` and `checklist.json` on the baseline
branch. The published checks are then the ones the tool recorded. The job
needs the F´ tools and `permissions: { contents: write, actions: read, checks: read }`.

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

The composite action in this directory runs the *static* checks (R1-R8,
D1-D5, I1, I3, U3) for every module discovered by
`coverage-common/scripts/discover.py`, writes
`<module>/checks/summary.json` + `<module>/checks/index.html` to the
baseline branch, and regenerates `index.html`/`catalog.json` so every module
row gains a **Checklist** badge.

## Grades

A module's grade is the lowest tier of its graded categories, and each tier
also requires the bars of the tiers below it. The generated `grades.html`
appendix page holds this table; every badge on the pages links to its cell.

| Category | Bronze | Silver | Gold | Platinum |
|---|---|---|---|---|
| Build and CI | Compiles and CI passes | as bronze | as bronze | as bronze |
| Unit test coverage (line) | nothing required | unit tests exist; >= 80% | >= 90% | >= 95% |
| SDD (`docs/sdd.md`) | nothing required | not a template: at least one filled section | introduction and design sections filled; port table present | every section filled; every table present, including an idiosyncrasies table (may be empty) |
| Static analysis | nothing required | nothing required | no high severity finding | no findings |
| Checklist | nothing required | nothing required | published; no NO and no UNCHECKED in the critical rows | no row NO, UNCHECKED, awaiting review or STALE; runs on hardware |
| Integration tests (not graded yet) | - | - | at least one exercises the component | all pass |
| Integration test coverage (not graded yet) | - | - | - | high line coverage |

* **Ungraded** sits below bronze: "CI passes" (5.5) is answered NO.
* **Coverage** cut-offs come from `coverage.tiers` in the config file. A
  module with no unit test coverage is bronze.
* **Checklist** is graded from the rows of the filled checklist
  (`checklist: true`). The critical rows are requirements (section 1),
  design (2), unit testing (4, which holds the leak check), "builds into a
  deployment" (5.2) and "CI passes" (5.5); any other row may be NO at gold.
  Platinum needs the hardware run (5.3) answered YES, or N/A by a recorded
  human decision; N/A otherwise never counts against a tier. A module with
  no filled checklist cannot pass silver, whatever its check results.
* **SDD** is graded from structure, never from word counts. A section is
  filled when it or a subsection holds any content (text, a table, a
  diagram) and no TBD/TODO marker. At gold the port table is required when
  the FPP model declares ports; requirements and the ground interface
  tables may be missing. Platinum requires the sections `Introduction`,
  `Requirements`, `Design`, `Ground Interface`, `Example Uses`,
  `Idiosyncrasies` and `Tests` (override with `sdd.sections` in the config
  file), a requirements table, and a table for each interface kind the
  model declares.
* **Integration tests and their coverage** are published and shown, but do
  not affect any grade until their bars are enabled.

Results from the build-level checks (D6, I2, I4, U1, U4, U5, C1), run as
earlier workflow steps with `--json-output`, can be merged in via the
`extra-results` input.

## Required permissions

```yaml
permissions:
  contents: write
```

## Inputs

| Input                    | Default                        | Description                                                    |
|--------------------------|--------------------------------|----------------------------------------------------------------|
| `working-directory`      | `.`                            | Repository checkout root (modules discovered here).            |
| `baseline-branch-prefix` | `coverage`                     | Prefix applied to `<ref-name>` to form the baseline branch.    |
| `checks-subdirectory`    | `checks`                       | Subdirectory under each module holding check results.          |
| `extra-results`          | `""`                           | Newline-separated JSON-Lines result files to merge.            |
| `config-file`            | `.github/module-checklist.yml` | Checklist config file (coverage tier thresholds and SDD sections; see Grades above). |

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
      - uses: nasa/fprime-actions/component-checks@devel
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


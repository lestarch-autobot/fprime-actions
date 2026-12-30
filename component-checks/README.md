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

After publishing, the action runs the pull-request summary on this commit's
own artifacts against the record it just filled and fails if any row differs:
the record and the summary must decide the same evidence alike, or every pull
request would show a change it did not make.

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

For a module the checklist tool filled a checklist for, `checks/index.html` is
that checklist (every row with its status and notes, linked to the Markdown),
and `<module>/static-analysis/` holds the static-analysis findings the
checklist rows were decided from (clang-tidy, plus any CodeQL rules fed in),
each with the severity of its rule and a link to its line of the scanned
commit. That report decides the **Static
Analysis** grade, so the grade matches the checklist; other static-analysis
reports (the CodeQL scans) stay linked and are shown "not graded". A module
the scan did not cover has no static-analysis grade.

## Grades

A module's grade is the lowest of its category grades. The generated
`grades.html` appendix page holds this table; every badge on the pages
links to its cell. `-` means nothing is required.

| Category | Bronze | Silver | Gold | Platinum |
|---|---|---|---|---|
| Build and CI | Builds, passes CI | Builds, passes CI | Builds, passes CI | Builds, passes CI |
| Unit test coverage | - | UT coverage >= 80% | UT coverage >= 90% | UT coverage >= 95% |
| SDD (`docs/sdd.md`) | - | Has an introduction | Introduction, design section, port table | All sections, all tables |
| Static analysis | - | - | No high severity findings | No findings |
| Checklist | - | - | No NO nor UNCHECKED in critical rows | No NO nor UNCHECKED rows; runs on hardware |
| Integration tests (not graded yet) | - | - | Has integration tests | All pass |
| Integration test coverage (not graded yet) | - | - | - | High coverage |

* **Ungraded** sits below bronze: "CI passes" (5.5) is answered NO.
* **Coverage** is line coverage; cut-offs come from `coverage.tiers` in the
  config file.
* **Checklist** is graded from the rows of the filled checklist
  (`checklist: true`). The critical rows are requirements (section 1),
  design (2), unit testing (4, which holds the leak check), "builds into a
  deployment" (5.2) and "CI passes" (5.5). Platinum needs the hardware run
  (5.3) answered YES, or N/A by a recorded human decision, and no row in
  review or stale; N/A otherwise never counts against a tier. A module with no filled checklist is capped
  at silver.
* **SDD** is graded from structure, never from word counts. A section is
  filled when it or a subsection holds any content (text, a table, a
  diagram) and no TBD/TODO marker; HTML comments are not content. The
  introduction is the section headed "Introduction" or "Overview", or else
  the text directly under the document title. The port table is required
  when the component declares ports. Platinum requires the sections
  `Introduction`, `Requirements`, `Design`, `Ground Interface`,
  `Example Uses`, `Idiosyncrasies` and `Tests` (override with
  `sdd.sections` in the config file), a requirements table, a table for
  each interface kind the model declares, and an idiosyncrasies table,
  which may be empty.
* **Integration tests and their coverage** are published and shown, but do
  not affect any grade.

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


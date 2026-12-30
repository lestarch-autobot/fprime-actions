# nasa/fprime-actions/checklist-run

Fills the F´ Component Development Checklist of every module with
[fprime-auto-checklist](https://github.com/LeStarch/fprime-auto-checklist)
and uploads `<module>/checklist.md` and `checklist.json` as the artifact
`checklist-results`.

## The checklist pipeline

Existing jobs record what they proved; one step at the end reads the records.

| Action | Where it runs | What it does |
|---|---|---|
| [`checklist-evidence`](../checklist-evidence/) | last step of a job that builds, tests, measures coverage, builds a deployment, or runs one on hardware | uploads a `checklist-evidence-*` artifact |
| [`clang-tidy-scan`](../clang-tidy-scan/) | after a build | runs the checklist rules, publishes SARIF (`checklist-scan`) and code-scanning alerts |
| `checklist-run` (this action) | after the scan | fills the checklists (`checklist-results`) |
| [`checklist-summary`](../checklist-summary/) | pull requests, in a `workflow_run` job | posts the developer summary as a sticky comment |
| [`component-checks`](../component-checks/) with `checklist: true` | nightly / release pushes | run-for-record: fills the checklists from the commit's evidence and publishes them to `coverage/<ref>` |
| [`checklist-collect`](../checklist-collect/) | used by the two above | downloads a commit's checklist artifacts |
| [`checklist-setup`](../checklist-setup/) | used by all | installs the tool (`tool-version`, default: latest) and builds the clang-tidy plugin |

The same jobs run on a pull request and for the record; only the last step
differs. A row whose evidence is missing is `UNCHECKED`, never `YES`.
A committed `docs/checklist.md` is read as the previous checklist, so
reviewer decisions, overrides and audits carry forward.

## Usage

```yaml
- uses: nasa/fprime-actions/clang-tidy-scan@devel
  id: scan
- uses: nasa/fprime-actions/checklist-run@devel
  with:
    sarif: ${{ steps.scan.outputs.sarif }}
```

Inputs are described in [`action.yml`](action.yml).

# nasa/fprime-actions/checklist-summary

Posts one sticky pull-request comment with:

- rows that turned YES to NO or NO to YES against the published checklists
  of the base branch (not for new components);
- the NO rows of the components the pull request changes;
- components whose line coverage dropped by more than `coverage-drop` points.

It replaces `coverage-check` + `coverage-comment`. Run it from a
`workflow_run` workflow that lists every workflow uploading checklist
artifacts. It writes the comment once per full run: each call checks
(`workflows-done`) whether every workflow in that list has finished for the
commit, and only the last one posts; a re-run posts again. A row a finished
job did not decide reads UNCHECKED and is reported as a change; "CI passes"
(5.5) is left out, since the pull request shows it. It never checks out or
runs pull-request code.

```yaml
on:
  workflow_run:
    workflows: ["Framework", "Coverage Check"]
    types: [completed]
permissions:
  contents: read
  actions: read
  pull-requests: write
jobs:
  summary:
    if: github.event.workflow_run.event == 'pull_request'
    runs-on: ubuntu-latest
    concurrency:
      group: checklist-summary-${{ github.event.workflow_run.head_sha }}
    steps:
      - uses: nasa/fprime-actions/checklist-summary@devel
```

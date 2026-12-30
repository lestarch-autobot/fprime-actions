# nasa/fprime-actions/checklist-collect

Downloads the checklist artifacts (`checklist-evidence-*`,
`checklist-results`, `checklist-scan` and `checklist-scan-*` (one scan per
platform, joined into one file so a finding on any platform counts), and optionally another engine's
SARIF) of every workflow run of one commit. Used by
[`checklist-summary`](../checklist-summary/) and
[`component-checks`](../component-checks/); needs `actions: read`.
Runs of another head repository are not read.

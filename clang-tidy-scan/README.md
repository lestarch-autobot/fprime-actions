# nasa/fprime-actions/clang-tidy-scan

Runs the F´ checklist rules (the `cpp/fprime/*` rule ids, implemented as a
clang-tidy plugin in fprime-auto-checklist) over every translation unit of a
build already made in the job, and publishes the findings as a job summary,
a `checklist-scan` SARIF artifact and code-scanning alerts
(`security-events: write`; skipped for pull requests from forks).

Projects that also run another engine can add its findings for named rules:
`feed-sarif` and `feed-rules`. Each finding is reported once and tagged
`both`, `clang-tidy-only` or `codeql-only`. List a rule only where that
engine is shown to find more.

```yaml
- run: fprime-util generate && fprime-util build --all
- uses: nasa/fprime-actions/clang-tidy-scan@devel
```

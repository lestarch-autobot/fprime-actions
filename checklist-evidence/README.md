# nasa/fprime-actions/checklist-evidence

Records what the calling job proved, for the component checklists. Add it as
the last step of an existing job; it takes a few seconds and never fails the
job. See [`checklist-run`](../checklist-run/) for the whole pipeline.

| `kind` | Job | Checklist row |
|---|---|---|
| `build` | compiles with `-Werror` | 3.2; 3.1 (dependencies listed in CMake, judged with the build cache) |
| `unit-tests` | runs the unit tests (`run-unit-tests` with `junit-output`) | 4.1; 4.4 when run under AddressSanitizer with leak detection (Linux); 4.2 (unit-test dependencies listed in CMake) |
| `coverage` | `coverage-common` | 4.5 |
| `deployment` | builds a topology | 5.2 |
| `hardware` | runs a deployment on hardware | 5.3 (joined to the `deployment` record of the same `name`) |

```yaml
- uses: nasa/fprime-actions/run-unit-tests@devel
  with:
    junit-output: ${{ runner.temp }}/unit-tests.xml
- uses: nasa/fprime-actions/checklist-evidence@devel
  if: always()
  with:
    kind: unit-tests
    build-cache: build-fprime-automatic-native-ut
    junit: ${{ runner.temp }}/unit-tests.xml
```

`hardware` needs only Python 3 on the runner; the other kinds need the F´
tools of the job. In a matrix, set `artifact-suffix`.

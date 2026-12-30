# nasa/fprime-actions/soak-setup

The `soak-setup` action stages a previously-built F´ deployment onto a
self-hosted runner and starts the persistent GDS + FSW services a soak runs
against. It runs in two steps:

1. **Setup** ([`scripts/setup.sh`](scripts/setup.sh)) — stages artifacts into
   `$HOME/fprime-soak-<deployment-name>/`, builds the soak venv (installs
   `fprime-gds`), and starts the persistent GDS systemd service
   `fprime-soak-gds-<deployment-name>`.
2. **Deploy** ([`scripts/deploy.sh`](scripts/deploy.sh)) — brings up the FSW for
   the target platform.

Everything is namespaced by `deployment-name` (install dir, systemd services,
and ZMQ sockets) so multiple deployments can soak on one runner.

The systemd unit files are rendered from templates in
[`templates/`](templates/) (`gds.service.template`, `fsw.service.template`).
Only the flags that must be namespaced per deployment are injected on the GDS
`ExecStart` line: `--no-app`, `--logs`, `--dictionary`, and `--zmq-transport`.
**Communication selection is owned by the deployment's `fprime-gds.yml`** — the
action no longer hardcodes comm per platform, so whatever the deployment ships
(UART, IP, radio framing, file-uplink pacing, …) is what the GDS uses.

> [!WARNING]
> **This action runs privileged commands and has security implications —
> examine it carefully before use.** It installs and manages `systemd` services
> and grants Linux capabilities. The only commands invoked via `sudo` are
> `systemctl`, `journalctl`, `setcap`, and `tee` pinned to the service-file
> path `/etc/systemd/system/fprime-soak-*.service`. Passwordless `sudo` should be
> granted for exactly these commands — and nothing else — on the target
> hardware (the runner, and the remote Pi for `linux-remote`).
> Only enable this on hardware you control and are willing to grant that access.

## A deployment with its own ground

By default the ground service is `fprime-gds`, and the periodic
[`soak-test`](../soak-test/) reads its logs and runs the integration tests. A
deployment that conducts its own soak (a ground other than `fprime-gds`, tests
timed to communication passes, its own record and verdict) sets two inputs:

- `ground-command`: the command of the persistent ground service. It runs in
  the install directory with the soak venv first on `PATH`. The contents of
  `artifacts/ground/` are staged into the install directory, so the command
  can be a script or a configuration file of that directory. Python tools it
  needs come from `artifacts/requirements.txt`.
- [`soak-test`](../soak-test/) `judge-command`: the command that judges the
  run.

Files the flight software reads from its working directory (a parameter
database, tables, sequences) go in `artifacts/flight/`; they are copied beside
`bin/` in the FSW install directory, which is the FSW working directory.

One such setup is the conductor of
[`fprime-link-emulator`](https://github.com/lestarch-autobot/fprime-link-emulator)
(`fprime-link-emulator-conduct`, judged by `fprime-link-emulator-report --window`).

## Service scope

| `service-scope` | Units | Needs |
|-----------------|-------|-------|
| `system` (default) | `/etc/systemd/system/fprime-soak-*.service` | The passwordless `sudo` rules of the warning above. Grants `CAP_SYS_NICE` to the FSW. |
| `user` | `~/.config/systemd/user/fprime-soak-*.service`, managed with `systemctl --user` | No `sudo`. Lingering for the service user on each host (`loginctl enable-linger`, once), so the services outlive the login. The FSW gets no `CAP_SYS_NICE`: real-time thread priorities are not set. |

## Platforms

Selected by the `platform` input, handled inline in the two scripts:

| `platform`     | FSW location                                    | GDS communication          |
|----------------|-------------------------------------------------|----------------------------|
| `linux`        | local runner                                    | per deployment `fprime-gds.yml` |
| `linux-remote` | remote Pi over SSH (user `fprime`)              | per deployment `fprime-gds.yml` |
| `pico2`        | board flashed by `fprime-ci`; serial verified   | per deployment `fprime-gds.yml` |

## Artifact contract

The calling workflow uploads a soak artifact; the action expects it staged at
the runner's working directory before it runs.

For `linux` / `linux-remote`, artifacts are downloaded into `./artifacts/`:

```
artifacts/build-artifacts/<arch>/<deployment>/bin/<binary>
artifacts/build-artifacts/<arch>/<deployment>/dict/*TopologyDictionary.json
artifacts/int/                  # optional; integration tests run by soak-test
artifacts/fprime-gds.yml        # optional; the deployment's own GDS config
artifacts/requirements.txt      # optional; Python packages of the soak venv
artifacts/ground/               # optional; staged into the install directory (ground-command)
artifacts/flight/               # optional; staged into the FSW working directory
```

`bin/` holds one executable; other files beside it (data files a build
installs) are ignored.

For `pico2`, `fprime-ci` produces an `archive.tar.gz` at the working directory
which the action extracts in place, plus the target repo checked out at `./`:

```
build-artifacts/<arch>/<deployment>/dict/*TopologyDictionary.json
<project>/<deployment>/test/int/     # integration tests from the checkout
fprime-gds.yml                       # optional; the deployment's own GDS config
```

## Inputs

| Input             | Default        | Description                                                                          |
|-------------------|----------------|--------------------------------------------------------------------------------------|
| `deployment-name` | *(required)*   | Namespaces the install dir, systemd services, and ZMQ sockets.                       |
| `platform`        | *(required)*   | `linux` \| `linux-remote` \| `pico2`.                                                |
| `fsw-ip`          | `""`           | Remote FSW IP (`linux-remote` only). SSH user is `fprime`.                            |
| `fsw-args`        | `""`           | Launch args for the remote FSW (`linux-remote` only). Deployment-specific: a TCP FSW wants e.g. `-a <addr> -p <port>`, a radio-only FSW takes none. |
| `fsw-device`      | `/dev/pico2`   | FSW serial device (`pico2` only).                                                    |
| `ground-command`  | `""`           | Command of the ground service in place of `fprime-gds`; see "A deployment with its own ground". |
| `service-scope`   | `system`       | `system` \| `user`; see "Service scope".                                             |
| `gds-args`        | `""`           | Extra flags appended to `fprime-gds`. Communication selection is driven by the deployment's `fprime-gds.yml`; only the namespaced `--zmq-transport` flag is added automatically. |

## Usage

```yaml
# linux / linux-remote: download the built artifact first
- uses: actions/download-artifact@v4
  with:
    name: my-soak-artifact
    path: artifacts
- uses: nasa/fprime-actions/soak-setup@devel
  with:
    deployment-name: my-deployment
    platform: linux
```

> **Things to know for an unattended soak**
>
> - Give `soak-setup`, `soak-test` and `soak-summary` one `concurrency:` group without
>   `cancel-in-progress`: a test that runs during a setup finds no install directory.
> - Setup deletes the install directory, and with it a record kept inside it. A setup that
>   fails after that point leaves no ground running; run it again.
> - Changing `service-scope` of a soak that is set up leaves the units of the other scope
>   running: stop and disable them by hand first.
> - `ground-command` is the `ExecStart` of a unit, not a shell line: one line, no pipes; put
>   more in a script and name it (`sh soak/ground.sh`, since artifacts lose executable bits).
> - A service must be active with no restart 12 s after its start, or setup fails.
> - In `user` scope setup refuses a host whose service user has no lingering.

> In `system` scope (the default):
>
> Requires a self-hosted runner with `systemd` and passwordless `sudo` limited
> to `systemctl`, `journalctl`, `setcap`, and `tee` pinned to
> `/etc/systemd/system/fprime-soak-*.service`. Meant to run once (setup); the
> periodic [`soak-test`](../soak-test/) action runs on a schedule against the
> services it leaves running.

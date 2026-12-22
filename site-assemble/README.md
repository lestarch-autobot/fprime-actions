# nasa/fprime-actions/site-assemble

Composite action that assembles one GitHub Pages site from every baseline
branch written by [`coverage-update`](../coverage-update/),
[`codeql-publish`](../codeql-publish/) and
[`component-checks`](../component-checks/).

| Baseline branch | Published at |
|---|---|
| `coverage/devel` | `<site>/devel/` (and the alias `<site>/latest/`) |
| `coverage/v4.4.0` | `<site>/v4.4.0/` |
| `coverage/release/v4.4.x` | `<site>/release/v4.4.x/` |

The action only writes the site to a directory; the caller uploads and
deploys it.

## Usage

```yaml
permissions:
  contents: read
  pages: write
  id-token: write

jobs:
  publish:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deploy.outputs.page_url }}
    steps:
      - uses: actions/checkout@v4
      - id: site
        uses: nasa/fprime-actions/site-assemble@devel
      - uses: actions/upload-pages-artifact@v3
        with:
          path: ${{ steps.site.outputs.path }}
      - id: deploy
        uses: actions/deploy-pages@v4
```

The repository's Pages source must be **GitHub Actions** (Settings → Pages).
The `github-pages` environment accepts deployments from the default branch
only, so run the workflow on the default branch whichever ref was published.

## What it does

1. Lists the branches `<baseline-branch-prefix>/*` of `origin` and extracts
   the tip of each into `<output-directory>/<ref-name>/`.
2. Rewrites, in the text files of each version, links to the site root
   (`https://<owner>.github.io/<repo>/...`, root-absolute
   `href="/<repo>/..."` and Markdown `](/<repo>/...)`) so they stay in that
   version's sub-directory. A link that already names a published version
   or an alias is a link to that version and is left alone, unless the
   version's own files hold that path.
3. Writes at the root:
   * `index.html` &mdash; the versions, grouped as development, releases
     (newest first) and branches;
   * `versions.json` &mdash; the same list for tools;
   * `404.html` &mdash; sends a path under an alias to its version, and a
     path under no published version (a deep link from before the versioned
     layout, e.g. `<site>/Svc/PrmDb/checks/index.html`) to the default
     version;
   * `<alias>/` &mdash; one redirect page per HTML page of the version the
     alias names, to that page.

A baseline branch is skipped with a warning, and the rest of the site is
published, when its name:

* is not usable as a site directory, or is one the root needs
  (`index.html`, `404.html`, `versions.json`, `*_404.png`);
* collides with an alias;
* is a top-level entry of the default version (e.g. `coverage/Svc`): links
  from before the versioned layout address that path.

## Limits

* Redirects are made by pages. A deep link from before the versioned
  layout, and a file under an alias that is not an HTML page (e.g.
  `latest/Svc/PrmDb/checks/summary.json`), are redirected by the script of
  `404.html`: a client that runs no JavaScript (`curl`, a link checker) gets
  the HTTP status 404 for them. Tools should address the version
  (`devel/...`).
* An alias is a set of redirects, not a copy: a Pages artifact may not
  contain symbolic links, and a site is limited to 1 GB. The action prints
  the site's size, warns above 900 MiB and fails above 1 GB; publish fewer
  versions with `exclude`.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `working-directory` | `.` | Checkout whose `origin` holds the baseline branches. |
| `baseline-branch-prefix` | `coverage` | Prefix of the baseline branches. |
| `output-directory` | `$RUNNER_TEMP/fprime-site` | Where the site is written (replaced). |
| `site-url` | `https://<owner>.github.io/<repo>` | URL the site root is served at. |
| `default-version` | `devel` | Version old deep links are redirected to. |
| `aliases` | `latest=devel` | `<alias>=<version>`, separated by commas or newlines. |
| `exclude` | | Versions not published: name patterns (`v4.3.*`, `release/*`), separated by commas or newlines. |
| `title` | `F´ Component Quality` | Title of the index page. |

## Outputs

| Output | Meaning |
|---|---|
| `path` | Directory holding the assembled site. |

## Tests

```bash
python3 site-assemble/tests/test_assemble.py
```

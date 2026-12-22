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
   (`https://<owner>.github.io/<repo>/...` and root-absolute
   `href="/<repo>/..."`) so they stay in that version's sub-directory. A
   link that already names a published version or an alias is left alone.
3. Writes at the root:
   * `index.html` &mdash; the versions, grouped as development, releases
     (newest first) and branches;
   * `versions.json` &mdash; the same list for tools;
   * `404.html` &mdash; sends a path under an alias to its version, and a
     path under no published version (a deep link from before the versioned
     layout, e.g. `<site>/Svc/PrmDb/checks/index.html`) to the default
     version;
   * `<alias>/index.html` &mdash; a redirect to the version the alias names.

A baseline branch whose name is not usable as a site directory, or collides
with an alias, is skipped with a warning; the rest of the site is published.

An alias is a redirect, not a copy: a Pages artifact may not contain
symbolic links, and a site is limited to 1 GB. The action prints the site's
size and warns above 900 MiB.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `working-directory` | `.` | Checkout whose `origin` holds the baseline branches. |
| `baseline-branch-prefix` | `coverage` | Prefix of the baseline branches. |
| `output-directory` | `$RUNNER_TEMP/fprime-site` | Where the site is written (replaced). |
| `site-url` | `https://<owner>.github.io/<repo>` | URL the site root is served at. |
| `default-version` | `devel` | Version old deep links are redirected to. |
| `aliases` | `latest=devel` | `<alias>=<version>`, separated by commas or newlines. |
| `title` | `F´ Component Quality` | Title of the index page. |

## Outputs

| Output | Meaning |
|---|---|
| `path` | Directory holding the assembled site. |

## Tests

```bash
python3 site-assemble/tests/test_assemble.py
```

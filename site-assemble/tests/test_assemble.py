"""Unit tests for the site-assemble action's helper script.

Run with:  python3 site-assemble/tests/test_assemble.py

No external dependencies (the 404 redirect test needs node and is skipped
without it).  Each test prints OK or FAIL and the runner exits 1 on any
failure.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS_DIR = HERE.parent / "scripts"

sys.path.insert(0, str(SCRIPTS_DIR))

import assemble  # noqa: E402

SITE = "https://nasa.github.io/fprime"
KEPT = ["devel", "v4.4.0", "release/v4.4.x", "latest"]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
    )


def _make_remote(root: Path, branches: dict) -> Path:
    """A repository with one orphan branch per entry of ``branches`` (name -> files)."""
    remote = root / "remote"
    remote.mkdir()
    _git(remote, "init", "--quiet")
    for branch, files in branches.items():
        _git(remote, "checkout", "--quiet", "--orphan", branch)
        _git(remote, "rm", "-rf", "--quiet", "--ignore-unmatch", ".")
        for name, content in files.items():
            path = remote / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        _git(remote, "add", "-A")
        _git(remote, "commit", "--quiet", "-m", branch)
    clone = root / "clone"
    clone.mkdir()
    _git(clone, "init", "--quiet")
    _git(clone, "remote", "add", "origin", str(remote))
    return clone


def _assemble(branches: dict, aliases=None, default="devel"):
    root = Path(tempfile.mkdtemp())
    clone = _make_remote(root, branches)
    dest = root / "site"
    versions = assemble.assemble(
        clone,
        "origin",
        "coverage",
        dest,
        SITE,
        default,
        {"latest": "devel"} if aliases is None else aliases,
        "Quality",
        "https://github.com/nasa/fprime",
    )
    return root, dest, versions


def test_rewrite_absolute_link_stays_in_version():
    rewrite = assemble.link_rewriter(SITE, "v4.4.0", KEPT)
    text = "[c](https://nasa.github.io/fprime/Svc/PrmDb/checks/index.html)"
    assert rewrite(text) == "[c](https://nasa.github.io/fprime/v4.4.0/Svc/PrmDb/checks/index.html)"
    assert rewrite('<a href="http://nasa.github.io/fprime/">') == (
        '<a href="http://nasa.github.io/fprime/v4.4.0/">'
    )
    assert rewrite('<a href="https://nasa.github.io/fprime">') == (
        '<a href="https://nasa.github.io/fprime/v4.4.0/">'
    )
    assert rewrite("see https://nasa.github.io/fprime/x.html#row?a=1.") == (
        "see https://nasa.github.io/fprime/v4.4.0/x.html#row?a=1."
    )


def test_rewrite_root_absolute_link_stays_in_version():
    rewrite = assemble.link_rewriter(SITE, "release/v4.4.x", KEPT)
    assert rewrite('<a href="/fprime/Svc/index.html">') == (
        '<a href="/fprime/release/v4.4.x/Svc/index.html">'
    )
    assert rewrite("<img src='/fprime/a.png'>") == "<img src='/fprime/release/v4.4.x/a.png'>"
    assert rewrite('<a href="/fprime">') == '<a href="/fprime/release/v4.4.x/">'


def test_rewrite_leaves_other_links_alone():
    rewrite = assemble.link_rewriter(SITE, "v4.4.0", KEPT)
    for text in [
        '<a href="https://nasa.github.io/fprime-gds/x.html">',
        '<a href="https://nasa.github.io/fpp/">',
        '<a href="https://github.com/nasa/fprime/commit/abc">',
        '<a href="../../index.html">',
        '<a href="/fprime-gds/x">',
        '<a href="https://nasa.github.io/fprime/devel/Svc/index.html">',
        '<a href="https://nasa.github.io/fprime/latest/">',
        '<a href="/fprime/release/v4.4.x/index.html">',
        '<a href="https://nasa.github.io/fprime/v4.4.0/x.html">',
    ]:
        assert rewrite(text) == text, text
    # a version whose name only starts like a published one is not that version
    assert rewrite('"https://nasa.github.io/fprime/develop/x"') == (
        '"https://nasa.github.io/fprime/v4.4.0/develop/x"'
    )


def test_rewrite_is_stable_when_applied_twice():
    rewrite = assemble.link_rewriter(SITE, "v4.4.0", KEPT)
    once = rewrite('<a href="https://nasa.github.io/fprime/Svc/x.html">')
    assert rewrite(once) == once


def test_assemble_layout_and_relinking():
    link = "https://nasa.github.io/fprime/Svc/A/checks/index.html"
    root, dest, versions = _assemble(
        {
            "coverage/devel": {
                "index.html": "devel",
                "ingenuity_404.png": "png",
                "catalog.json": json.dumps({"commit": "a" * 40}),
                "Svc/A/sdd/sdd.md": f"[c]({link})",
            },
            "coverage/v4.4.0": {"index.html": "v440", "Svc/A/sdd/sdd.md": f"[c]({link})"},
            "coverage/release/v4.4.x": {"index.html": '<a href="/fprime/grades.html">'},
            "other/branch": {"index.html": "not a baseline"},
        }
    )
    try:
        assert sorted(v.name for v in versions) == ["devel", "release/v4.4.x", "v4.4.0"]
        assert (dest / "devel" / "index.html").read_text() == "devel"
        assert "fprime/devel/Svc/A/checks" in (dest / "devel/Svc/A/sdd/sdd.md").read_text()
        assert "fprime/v4.4.0/Svc/A/checks" in (dest / "v4.4.0/Svc/A/sdd/sdd.md").read_text()
        assert (dest / "release/v4.4.x/index.html").read_text() == (
            '<a href="/fprime/release/v4.4.x/grades.html">'
        )
        assert not (dest / "branch").exists()
        index = (dest / "index.html").read_text()
        for href in ['href="devel/"', 'href="v4.4.0/"', 'href="release/v4.4.x/"', 'href="latest/"']:
            assert href in index, href
        assert "aaaaaaaaaa" in index
        assert '"../devel/"' in (dest / "latest" / "index.html").read_text()
        assert (dest / "ingenuity_404.png").is_file()
        assert (dest / ".nojekyll").is_file()
        listing = json.loads((dest / "versions.json").read_text())
        assert [v["name"] for v in listing["versions"]] == ["devel", "v4.4.0", "release/v4.4.x"]
        assert listing["aliases"] == {"latest": "devel"}
    finally:
        shutil.rmtree(root)


def test_assemble_drops_symbolic_links():
    root = Path(tempfile.mkdtemp())
    try:
        clone = _make_remote(root, {"coverage/devel": {"index.html": "x"}})
        remote = root / "remote"
        (remote / "link").symlink_to("index.html")
        _git(remote, "add", "-A")
        _git(remote, "commit", "--quiet", "-m", "link")
        dest = root / "site"
        assemble.assemble(clone, "origin", "coverage", dest, SITE, "devel", {}, "Quality")
        assert not (dest / "devel" / "link").exists()
        assert not (dest / "devel" / "link").is_symlink()
    finally:
        shutil.rmtree(root)


def _expect_value_error(branches, aliases=None, default="devel"):
    root = Path(tempfile.mkdtemp())
    try:
        clone = _make_remote(root, branches)
        try:
            assemble.assemble(
                clone, "origin", "coverage", root / "site", SITE, default,
                {"latest": "devel"} if aliases is None else aliases, "Quality",
            )
        except ValueError:
            return
        assert False, "expected a ValueError"
    finally:
        shutil.rmtree(root)


def test_assemble_rejects_missing_default_and_bad_aliases():
    devel = {"coverage/devel": {"index.html": "x"}}
    _expect_value_error({"coverage/v1.0.0": {"index.html": "x"}}, aliases={})
    _expect_value_error(devel, aliases={"latest": "v9.9.9"})
    _expect_value_error(devel, aliases={"devel": "devel"})
    _expect_value_error(devel, aliases={"index.html": "devel"})


def test_assemble_skips_unusable_branches():
    root = Path(tempfile.mkdtemp())
    try:
        page = {"index.html": "x"}
        clone = _make_remote(
            root,
            {
                "coverage/devel": page,
                "coverage/v1.0.0": page,
                "coverage/latest": page,
                "coverage/stable/v1": page,
                "coverage/index.html": page,
                "coverage/a+b": page,
            },
        )
        dest = root / "site"
        versions = assemble.assemble(
            clone, "origin", "coverage", dest, SITE, "devel",
            {"latest": "devel", "stable": "v1.0.0"}, "Quality",
        )
        assert sorted(v.name for v in versions) == ["devel", "v1.0.0"]
        assert sorted(p.name for p in dest.iterdir() if p.is_dir()) == [
            "devel", "latest", "stable", "v1.0.0",
        ]
        assert '"../devel/"' in (dest / "latest" / "index.html").read_text()
        assert "<h1>" in (dest / "index.html").read_text()
    finally:
        shutil.rmtree(root)


def test_release_order():
    names = ["v4.4.0", "v4.10.0", "v4.4.2", "v4.3.0", "v4.4.0a1", "devel", "release/v4.4.x", "main"]
    versions = [assemble.Version(name, "", "") for name in names]
    groups = dict(assemble.group_versions(versions, "devel"))
    assert [v.name for v in groups["Development"]] == ["devel"]
    assert [v.name for v in groups["Releases"]] == [
        "v4.10.0", "v4.4.2", "v4.4.0", "v4.4.0a1", "v4.3.0",
    ]
    assert [v.name for v in groups["Branches"]] == ["main", "release/v4.4.x"]


def test_parse_aliases():
    assert assemble.parse_aliases("latest=devel, stable=v4.4.2\n") == {
        "latest": "devel",
        "stable": "v4.4.2",
    }
    assert assemble.parse_aliases("") == {}
    try:
        assemble.parse_aliases("latest")
        assert False, "expected a ValueError"
    except ValueError:
        pass


def _redirect(page: str, path: str):
    """Run the 404 page's script for ``path``; return where it redirects, or None."""
    script = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
    harness = (
        "var out = null;"
        "var document = {documentElement: {style: {}}};"
        f"var location = {{pathname: {json.dumps(path)}, search: '?q=1', hash: '#h',"
        " replace: function (u) { out = u; }};"
        + script
        + "console.log(JSON.stringify(out));"
    )
    result = subprocess.run(["node", "-e", harness], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def test_not_found_page_redirects():
    if not shutil.which("node"):
        print("     (skipped: node not found)")
        return
    versions = [assemble.Version(n, "", "") for n in ["devel", "v4.4.0", "release/v4.4.x"]]
    page = assemble.render_not_found(
        versions, {"latest": "devel"}, "devel", "/fprime", "Quality", "ingenuity_404.png"
    )
    # pre-versioning deep link -> default version
    assert _redirect(page, "/fprime/Svc/PrmDb/checks/index.html") == (
        "/fprime/devel/Svc/PrmDb/checks/index.html?q=1#h"
    )
    # alias -> its version, at any depth
    assert _redirect(page, "/fprime/latest/Svc/PrmDb/index.html") == (
        "/fprime/devel/Svc/PrmDb/index.html?q=1#h"
    )
    # missing page of a published version: no redirect (and so no loop)
    assert _redirect(page, "/fprime/devel/missing.html") is None
    assert _redirect(page, "/fprime/v4.4.0/missing.html") is None
    assert _redirect(page, "/fprime/release/v4.4.x/missing.html") is None
    # an unpublished version name is treated as an old deep link
    assert _redirect(page, "/fprime/v4.4.9/index.html") == "/fprime/devel/v4.4.9/index.html?q=1#h"
    assert _redirect(page, "/fprime/release/other/x") == "/fprime/devel/release/other/x?q=1#h"
    assert 'src="/fprime/ingenuity_404.png"' in page


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for test in tests:
        try:
            test()
            print(f"OK   {test.__name__}")
        except Exception:
            failures += 1
            print(f"FAIL {test.__name__}")
            traceback.print_exc()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

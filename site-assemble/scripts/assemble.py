#!/usr/bin/env python3
"""Assemble the versioned quality site from the baseline branches.

Every baseline branch ``<prefix>/<name>`` (e.g. ``coverage/devel``,
``coverage/v4.4.0``, ``coverage/release/v4.4.x``) is exported into the
sub-directory ``<name>/`` of the output directory.  The root gets an index
linking each version, a 404 page that sends pre-versioning deep links to the
default version, and one redirect per alias (``latest`` -> ``devel``).

Links a version makes to the site root (``https://<owner>.github.io/<repo>/...``
or a root-absolute ``href="/<repo>/..."``) are rewritten to stay inside that
version's sub-directory.

No external dependencies.
"""

from __future__ import annotations

import argparse
import fnmatch
import html
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote, unquote, urlparse

TEXT_SUFFIXES = {".html", ".htm", ".md", ".json", ".txt", ".css", ".js", ".svg", ".xml"}
RESERVED_NAMES = {"index.html", "404.html", "versions.json", ".nojekyll"}
# the default version's image of this name is copied to the root for the 404 page
NOT_FOUND_IMAGE = "*_404.png"
VERSION_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")
RELEASE_TAG = re.compile(r"^v?(\d+(?:\.\d+)*)(.*)$")
# GitHub Pages rejects a site above 1 GB
SIZE_LIMIT_BYTES = 1024 * 1024 * 1024
SIZE_WARNING_BYTES = 900 * 1024 * 1024
URL_PATH_END = r"""[^\s"'<>)\]]*"""


@dataclass
class Version:
    name: str
    branch: str
    commit: str
    updated: str = ""
    source_commit: str = ""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def list_versions(repo: Path, remote: str, prefix: str) -> List[Version]:
    """The baseline branches of the remote, as versions named without the prefix."""
    head = f"refs/heads/{prefix}/"
    versions = []
    for line in git(repo, "ls-remote", "--heads", remote, f"{head}*").splitlines():
        commit, _, ref = line.partition("\t")
        if ref.startswith(head):
            versions.append(Version(name=ref[len(head):], branch=ref, commit=commit))
    return versions


def warn(message: str) -> None:
    prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") else "warning: "
    print(f"{prefix}{message}")


def reserved(name: str) -> bool:
    top = name.split("/")[0]
    return top in RESERVED_NAMES or fnmatch.fnmatchcase(top, NOT_FOUND_IMAGE)


def usable_versions(
    versions: Iterable[Version], aliases: Dict[str, str], exclude: Iterable[str] = ()
) -> List[Version]:
    """The versions that can be published; any other is skipped with a warning.

    A branch is skipped when its name is not usable as a site directory or
    collides with an alias, so that one stray branch does not stop the site.
    """
    for alias in aliases:
        if not VERSION_NAME.match(alias) or reserved(alias):
            raise ValueError(f"alias not usable as a site directory: {alias!r}")
    usable = []
    for version in versions:
        name = version.name
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in exclude):
            print(f"{name}: excluded")
            continue
        if not VERSION_NAME.match(name) or reserved(name):
            warn(f"skipped {version.branch}: its name is not usable as a site directory")
            continue
        collision = [
            alias
            for alias in aliases
            if name == alias or name.startswith(alias + "/") or alias.startswith(name + "/")
        ]
        if collision:
            warn(f"skipped {version.branch}: its name collides with the alias {collision[0]!r}")
            continue
        usable.append(version)
    names = [version.name for version in usable]
    for alias, target in aliases.items():
        if target not in names:
            raise ValueError(f"alias {alias!r} names a version that is not published: {target!r}")
    return usable


def export_version(repo: Path, remote: str, version: Version, dest: Path) -> None:
    """Extract the tip of the version's baseline branch into ``dest``."""
    git(repo, "fetch", "--quiet", "--depth", "1", remote, version.branch)
    commit = git(repo, "rev-parse", "FETCH_HEAD").strip()
    version.commit = commit
    version.updated = git(repo, "log", "-1", "--format=%cI", commit).strip()
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.Popen(
        ["git", "-C", str(repo), "archive", "--format=tar", commit], stdout=subprocess.PIPE
    )
    subprocess.run(["tar", "-x", "-C", str(dest)], stdin=archive.stdout, check=True)
    if archive.wait() != 0:
        raise RuntimeError(f"git archive failed for {version.branch}")
    catalog = dest / "catalog.json"
    if catalog.is_file():
        try:
            version.source_commit = str(json.loads(catalog.read_text()).get("commit", ""))
        except (ValueError, AttributeError):
            pass


def link_rewriter(
    site_url: str, version: str, kept_prefixes: Iterable[str], tree: Optional[Path] = None
):
    """Return a function rewriting site-root links in a text to ``<root>/<version>/``.

    A link that already names a published version or an alias (one of
    ``kept_prefixes``) is a deliberate cross-version link and is left alone,
    unless ``tree`` (the version's own files) holds that path: then it is a
    link to the version's own content.
    """
    parsed = urlparse(site_url)
    root_path = parsed.path.rstrip("/")
    absolute = re.escape(parsed.netloc + root_path)
    kept = sorted(kept_prefixes, key=len, reverse=True)

    def own(location: str) -> bool:
        if tree is None or not location:
            return False
        try:
            return (tree / unquote(location)).exists()
        except (OSError, ValueError):
            return False

    def scoped(path: str) -> str:
        rest = path.lstrip("/")
        location = re.split(r"[?#]", rest, maxsplit=1)[0].rstrip("/")
        if not own(location):
            for prefix in kept:
                if location == prefix or location.startswith(prefix + "/"):
                    return path
        return f"/{version}/{rest}"

    def replace_absolute(match: "re.Match[str]") -> str:
        return match.group("base") + scoped(match.group("path") or "")

    def replace_rooted(match: "re.Match[str]") -> str:
        return match.group("attr") + root_path + scoped(match.group("path") or "")

    patterns = [
        (
            re.compile(
                # the root itself may end a sentence ("... github.io/repo.")
                rf"(?P<base>(?:https?:)?//{absolute})"
                rf"(?:(?P<path>/{URL_PATH_END})|(?![\w-])(?!\.[\w-]))",
                re.IGNORECASE,
            ),
            replace_absolute,
        )
    ]
    if root_path:
        rooted = re.escape(root_path)
        patterns.append(
            (
                re.compile(
                    rf"""(?P<attr>\b(?:href|src|action)\s*=\s*["']){rooted}"""
                    rf"""(?:(?P<path>/[^"']*)|(?=["'#?]))""",
                    re.IGNORECASE,
                ),
                replace_rooted,
            )
        )
        patterns.append(
            (
                # Markdown link or image target
                re.compile(rf"""(?P<attr>\]\(<?){rooted}(?:(?P<path>/[^\s)>]*)|(?=[\s)>#?]))"""),
                replace_rooted,
            )
        )

    def rewrite(text: str) -> str:
        for pattern, replacement in patterns:
            text = pattern.sub(replacement, text)
        return text

    return rewrite


def rewrite_tree(root: Path, rewrite) -> int:
    """Apply ``rewrite`` to every text file under ``root``; return the files changed."""
    changed = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        updated = rewrite(text)
        if updated != text:
            path.write_text(updated, encoding="utf-8")
            changed += 1
    return changed


def remove_links(root: Path) -> int:
    """Delete symbolic links: a Pages artifact may not contain any."""
    removed = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            path.unlink()
            removed += 1
    return removed


def release_key(name: str) -> Optional[Tuple[Tuple[int, ...], int, str]]:
    """Sort key of a release tag name; a final release sorts above its pre-releases."""
    match = RELEASE_TAG.match(name)
    if "/" in name or not match:
        return None
    numbers = tuple(int(part) for part in match.group(1).split("."))
    return (numbers, 0 if match.group(2) else 1, match.group(2))


def group_versions(versions: List[Version], default: str) -> List[Tuple[str, List[Version]]]:
    development = [v for v in versions if v.name == default]
    releases = sorted(
        (v for v in versions if v.name != default and release_key(v.name)),
        key=lambda v: release_key(v.name),
        reverse=True,
    )
    branches = sorted(
        (v for v in versions if v.name != default and not release_key(v.name)),
        key=lambda v: v.name,
    )
    groups = [("Development", development), ("Releases", releases), ("Branches", branches)]
    return [(title, members) for title, members in groups if members]


INDEX_STYLE = """
* { box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  margin: 0; padding: 1.5rem; color: #1f2328; background: #ffffff;
}
h1 { margin: 0 0 0.25rem 0; font-size: 1.4rem; }
h2 { margin: 1.5rem 0 0.5rem 0; font-size: 1.1rem; }
.meta { color: #57606a; font-size: 0.9rem; margin-bottom: 1rem; }
table { border-collapse: collapse; min-width: 32rem; }
th, td { padding: 0.35rem 0.75rem; text-align: left; border-bottom: 1px solid #eaeef2; }
th { font-weight: 500; color: #57606a; font-size: 0.85rem; }
a { color: #0969da; text-decoration: none; }
a:hover { text-decoration: underline; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; }
"""


def render_index(
    versions: List[Version], aliases: Dict[str, str], default: str, title: str, repo_url: str
) -> str:
    alias_of: Dict[str, List[str]] = {}
    for alias, target in sorted(aliases.items()):
        alias_of.setdefault(target, []).append(alias)
    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        f"<title>{html.escape(title)}</title>",
        f"<style>{INDEX_STYLE}</style>",
        "</head>",
        "<body>",
        f"<h1>{html.escape(title)}</h1>",
        '<div class="meta">Coverage, static analysis, and component checklists, '
        "one site per published version.</div>",
    ]
    for group, members in group_versions(versions, default):
        out.append(f"<h2>{html.escape(group)}</h2>")
        out.append("<table>")
        out.append("<tr><th>Version</th><th>Also at</th><th>Commit</th><th>Updated</th></tr>")
        for version in members:
            name = html.escape(version.name)
            also = ", ".join(
                f'<a href="{html.escape(alias)}/">{html.escape(alias)}/</a>'
                for alias in alias_of.get(version.name, [])
            )
            commit = ""
            if version.source_commit:
                short = html.escape(version.source_commit[:10])
                commit = f"<code>{short}</code>"
                if repo_url:
                    link = html.escape(f"{repo_url}/commit/{version.source_commit}")
                    commit = f'<a href="{link}">{commit}</a>'
            out.append(
                f'<tr><td><a href="{name}/">{name}</a></td><td>{also}</td>'
                f"<td>{commit}</td><td>{html.escape(version.updated[:10])}</td></tr>"
            )
        out.append("</table>")
    out += ["</body>", "</html>", ""]
    return "\n".join(out)


def render_alias(target: str, relative: str) -> str:
    """Page of an alias directory: go to the same page of the target version."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Redirecting to {html.escape(target)}</title>
<link rel="canonical" href="{html.escape(relative)}">
<script>location.replace({json.dumps(relative).replace("</", "<\\/")} + location.search + location.hash);</script>
<meta http-equiv="refresh" content="0; url={html.escape(relative)}">
</head>
<body><a href="{html.escape(relative)}">{html.escape(target)}</a></body>
</html>
"""


def write_alias(dest: Path, alias: str, target: str) -> int:
    """Write one redirect page per HTML page of the target; return their number.

    Only a page can redirect: any other file of the alias is reached through
    the 404 page's script.
    """
    alias_dir = dest / alias
    target_dir = dest / target
    pages = {Path("index.html")}
    pages.update(
        path.relative_to(target_dir)
        for path in target_dir.rglob("*")
        if path.suffix.lower() in {".html", ".htm"} and path.is_file()
    )
    for page in sorted(pages):
        stub = alias_dir / page
        up = "../" * (alias.count("/") + len(page.parts))
        name = "" if page.name == "index.html" else quote(page.name)
        folder = "".join(quote(part) + "/" for part in page.parts[:-1])
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text(render_alias(target, f"{up}{target}/{folder}{name}"), encoding="utf-8")
    return len(pages)


NOT_FOUND_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>404 - Page Not Found</title>
<script>
// A path under an alias goes to the version it names; a path under no
// published version predates the versioned layout and goes to the default one.
(function () {
  var root = __ROOT__, versions = __VERSIONS__, aliases = __ALIASES__, fallback = __DEFAULT__;
  var path = location.pathname;
  if (path.indexOf(root + "/") !== 0) { return; }
  var rest = path.slice(root.length + 1);
  function under(name) { return rest === name || rest.indexOf(name + "/") === 0; }
  var target = null;
  for (var alias in aliases) {
    if (under(alias)) { target = aliases[alias] + rest.slice(alias.length); }
  }
  if (target === null && !versions.some(under)) { target = fallback + "/" + rest; }
  if (target !== null) {
    document.documentElement.style.visibility = "hidden";
    location.replace(root + "/" + target + location.search + location.hash);
  }
})();
</script>
<style>
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  margin: 0; padding: 3rem 1.5rem; color: #1f2328; background: #ffffff; text-align: center;
}
h1 { color: #bb4c28; }
img { max-width: 100%; height: auto; }
a { color: #0969da; }
</style>
</head>
<body>
<h1>404 - Page Not Found</h1>
__IMAGE__<p>This page is not part of the published <a href="__ROOT_HREF__">__TITLE__</a>.</p>
<p>The F Prime documentation website is at
<a href="https://fprime.jpl.nasa.gov/">fprime.jpl.nasa.gov</a>.</p>
</body>
</html>
"""


def render_not_found(
    versions: List[Version],
    aliases: Dict[str, str],
    default: str,
    root_path: str,
    title: str,
    image: str,
) -> str:
    def script(value) -> str:
        return json.dumps(value).replace("</", "<\\/")

    image_tag = ""
    if image:
        source = html.escape(f"{root_path}/{image}")
        image_tag = f'<p><img src="{source}" alt="" width="550"></p>\n'
    replacements = {
        "__ROOT__": script(root_path),
        "__VERSIONS__": script([version.name for version in versions]),
        "__ALIASES__": script(aliases),
        "__DEFAULT__": script(default),
        "__IMAGE__": image_tag,
        "__ROOT_HREF__": html.escape(root_path + "/"),
        "__TITLE__": html.escape(title),
    }
    return re.sub(
        "|".join(replacements), lambda match: replacements[match.group(0)], NOT_FOUND_PAGE
    )


def tree_size(root: Path) -> int:
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


def assemble(
    repo: Path,
    remote: str,
    prefix: str,
    dest: Path,
    site_url: str,
    default: str,
    aliases: Dict[str, str],
    title: str,
    repo_url: str = "",
    exclude: Iterable[str] = (),
) -> List[Version]:
    candidates = list_versions(repo, remote, prefix)
    if default not in [version.name for version in candidates]:
        raise ValueError(f"default version {default!r} has no baseline branch {prefix}/{default}")
    versions = usable_versions(candidates, aliases, exclude)
    if default not in [version.name for version in versions]:
        raise ValueError(f"default version {default!r} is excluded or not usable")
    # the default version first: its top-level names are the old deep links
    versions.sort(key=lambda version: version.name != default)

    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    kept = [version.name for version in versions] + list(aliases)
    published = []
    old_links = set()
    for version in versions:
        if version.name.split("/")[0] in old_links:
            warn(
                f"skipped {version.branch}: its name is a top-level entry of {default!r}, "
                "which links from before the versioned layout still address"
            )
            continue
        target = dest / version.name
        export_version(repo, remote, version, target)
        removed = remove_links(target)
        changed = rewrite_tree(target, link_rewriter(site_url, version.name, kept, target))
        if version.name == default:
            old_links = {entry.name for entry in target.iterdir()}
        published.append(version)
        print(
            f"{version.name}: {version.branch} @ {version.commit[:10]}, "
            f"{changed} file(s) relinked, {removed} symbolic link(s) dropped"
        )
    versions = published
    names = [version.name for version in versions]
    for alias, target in aliases.items():
        if target not in names:
            raise ValueError(f"alias {alias!r} names a version that is not published: {target!r}")

    root_path = urlparse(site_url).path.rstrip("/")
    image = ""
    for candidate in sorted((dest / default).glob(NOT_FOUND_IMAGE)):
        if candidate.is_file():
            shutil.copyfile(candidate, dest / candidate.name)
            image = candidate.name
            break
    for alias, target in aliases.items():
        pages = write_alias(dest, alias, target)
        print(f"{alias}: alias of {target}, {pages} redirect page(s)")
    (dest / "index.html").write_text(
        render_index(versions, aliases, default, title, repo_url), encoding="utf-8"
    )
    (dest / "404.html").write_text(
        render_not_found(versions, aliases, default, root_path, title, image), encoding="utf-8"
    )
    listing = {
        "default": default,
        "aliases": aliases,
        "versions": [
            {
                "name": version.name,
                "branch": version.branch[len("refs/heads/"):],
                "commit": version.source_commit,
                "updated": version.updated,
            }
            for group in group_versions(versions, default)
            for version in group[1]
        ],
    }
    (dest / "versions.json").write_text(json.dumps(listing, indent=2) + "\n", encoding="utf-8")
    (dest / ".nojekyll").write_text("", encoding="utf-8")
    return versions


def parse_list(text: str) -> List[str]:
    return [item for item in re.split(r"[,\s]+", text.strip()) if item]


def parse_aliases(text: str) -> Dict[str, str]:
    aliases = {}
    for item in re.split(r"[,\s]+", text.strip()):
        if not item:
            continue
        alias, separator, target = item.partition("=")
        if not separator or not alias or not target:
            raise ValueError(f"alias must read <alias>=<version>: {item!r}")
        aliases[alias] = target
    return aliases


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".", help="git checkout whose remote holds the branches")
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--prefix", default="coverage", help="baseline branch prefix")
    parser.add_argument("--dest", required=True, help="output directory (replaced)")
    parser.add_argument("--site-url", required=True, help="URL the site root is served at")
    parser.add_argument("--default", default="devel", help="version old deep links go to")
    parser.add_argument("--aliases", default="latest=devel", help="<alias>=<version>, ...")
    parser.add_argument("--exclude", default="", help="version name patterns not published, ...")
    parser.add_argument("--title", default="F´ Component Quality")
    parser.add_argument("--repo-url", default="", help="repository URL, for commit links")
    args = parser.parse_args(argv)

    dest = Path(args.dest).resolve()
    try:
        versions = assemble(
            Path(args.repo),
            args.remote,
            args.prefix.strip("/"),
            dest,
            args.site_url,
            args.default,
            parse_aliases(args.aliases),
            args.title,
            args.repo_url.rstrip("/"),
            parse_list(args.exclude),
        )
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as error:
        detail = getattr(error, "stderr", "") or ""
        print(f"site-assemble: {error} {detail}".rstrip(), file=sys.stderr)
        return 1
    size = tree_size(dest)
    print(f"site-assemble: {len(versions)} version(s), {size / 1048576:.0f} MiB in {dest}")
    if size > SIZE_LIMIT_BYTES:
        print(
            f"site-assemble: the site is {size / 1048576:.0f} MiB and GitHub Pages rejects a "
            "site above 1 GB; publish fewer versions with the 'exclude' input",
            file=sys.stderr,
        )
        return 1
    if size > SIZE_WARNING_BYTES:
        warn(f"The site is {size / 1048576:.0f} MiB; GitHub Pages rejects a site above 1 GB.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

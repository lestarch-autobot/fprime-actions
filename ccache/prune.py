"""Delete the ccache copies saved by earlier runs of this job on this ref.

Runs after the restore: this run saves the only copy that is needed afterwards. A copy
saved by this same run (a re-run attempt) is kept, because the cache action does not save
again on an exact key hit.

Never fails the job: a missing "actions: write" permission or an API error is a warning.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
REPO = os.environ["GITHUB_REPOSITORY"]
REF = os.environ["GITHUB_REF"]
PREFIX = os.environ["CACHE_PREFIX"]
RUN_ID = os.environ["GITHUB_RUN_ID"]


def call(method, path):
    request = urllib.request.Request(
        f"{API}/repos/{REPO}/actions/caches{path}",
        method=method,
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    return json.loads(body) if body else {}


def main():
    query = urllib.parse.urlencode(
        {"key": PREFIX, "ref": REF, "sort": "created_at", "direction": "desc", "per_page": 100}
    )
    caches = call("GET", f"?{query}").get("actions_caches", [])
    # The API matches by prefix: keep only keys that are this prefix plus a run id
    own = [c for c in caches if re.fullmatch(re.escape(PREFIX) + r"\d+", c["key"])]
    for cache in own:
        if cache["key"] == PREFIX + RUN_ID:
            continue
        call("DELETE", f"/{cache['id']}")
        print(f"Deleted superseded cache {cache['key']}")


if __name__ == "__main__":
    try:
        main()
    except (urllib.error.URLError, OSError, KeyError, ValueError) as error:
        print(f"::warning::Could not prune superseded ccache copies: {error}")

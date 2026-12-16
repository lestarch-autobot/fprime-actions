#!/usr/bin/env bash
# Download the checklist artifacts of every workflow run of one commit.
#
#   collect.sh <repository> <commit> <dest> <events> [<head-repository> [<feed-prefix>]]
#
# <events> is a space-separated list of the workflow events whose runs are
# read (e.g. "pull_request", or "schedule push workflow_dispatch").  Runs of
# another head repository than <head-repository> (default: <repository>) are
# not read, so a fork cannot contribute to another repository's record.
#
# Writes  <dest>/evidence/<run-id>/...   every checklist-evidence-* artifact
#         <dest>/results/...             the newest checklist-results artifact
#         <dest>/scan/...                the newest checklist-scan artifact
#         <dest>/feed/<name>/...         artifacts named <feed-prefix>* (another
#                                        engine's SARIF), newest run that has any
# Needs GH_TOKEN with actions: read.  Artifacts are data: nothing is executed.
set -euo pipefail

REPOSITORY="$1"; COMMIT="$2"; DEST="$3"; EVENTS="$4"; HEAD_REPOSITORY="${5:-$1}"; FEED_PREFIX="${6:-}"

if ! printf '%s' "$COMMIT" | grep -Eqx '[0-9a-f]{40}|[0-9a-f]{64}'; then
    echo "collect: '$COMMIT' is not a full commit id" >&2; exit 2
fi
mkdir -p "$DEST/evidence" "$DEST/results" "$DEST/scan" "$DEST/feed"

# Newest first, so the first results/scan artifact found is the newest.
RUNS="$(gh api --paginate "repos/${REPOSITORY}/actions/runs?head_sha=${COMMIT}&per_page=100" \
    --jq '.workflow_runs[] | [.id, .event, (.head_repository.full_name // "")] | @tsv' \
    | sort -t "$(printf '\t')" -k1,1nr)"

have_results=0; have_scan=0; count=0; feed_run=""
while IFS="$(printf '\t')" read -r run event head; do
    [ -n "$run" ] || continue
    case " $EVENTS " in *" $event "*) ;; *) continue ;; esac
    [ "$head" = "$HEAD_REPOSITORY" ] || continue
    names="$(gh api --paginate "repos/${REPOSITORY}/actions/runs/${run}/artifacts?per_page=100" \
        --jq '.artifacts[] | select(.expired == false) | .name')"
    while IFS= read -r name; do
        # Names come from the run (a fork's, on a pull request) and become directory names here.
        if ! printf '%s' "$name" | grep -Eqx '[A-Za-z0-9._-]{1,200}' || [ "$name" = "." ] || [ "$name" = ".." ]; then
            [ -z "$name" ] || echo "collect: skipping artifact with an unsafe name in run $run" >&2
            continue
        fi
        case "$name" in
            checklist-evidence-*)
                gh run download "$run" --repo "$REPOSITORY" --name "$name" --dir "$DEST/evidence/${run}/${name}" \
                    && count=$((count + 1)) || echo "collect: could not download $name of run $run" >&2 ;;
            checklist-results)
                if [ "$have_results" = 0 ]; then
                    gh run download "$run" --repo "$REPOSITORY" --name "$name" --dir "$DEST/results" && have_results=1
                fi ;;
            checklist-scan)
                if [ "$have_scan" = 0 ]; then
                    gh run download "$run" --repo "$REPOSITORY" --name "$name" --dir "$DEST/scan" && have_scan=1
                fi ;;
        esac
        if [ -n "$FEED_PREFIX" ] && [ "${name#"$FEED_PREFIX"}" != "$name" ] \
            && { [ -z "$feed_run" ] || [ "$feed_run" = "$run" ]; }; then
            gh run download "$run" --repo "$REPOSITORY" --name "$name" --dir "$DEST/feed/${name}" && feed_run="$run"
        fi
    done <<< "$names"
done <<< "$RUNS"

echo "collect: ${count} evidence artifact(s); results: ${have_results}; scan: ${have_scan}; feed run: ${feed_run:-none}"

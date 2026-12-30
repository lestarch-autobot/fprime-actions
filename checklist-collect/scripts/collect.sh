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
#         <dest>/evidence/relay/...      records of checklist-evidence-relay-<commit>
#                                        artifacts (see below)
#         <dest>/results/...             the newest checklist-results artifact
#         <dest>/scan/<name>/...         the checklist-scan and checklist-scan-* artifacts
#                                        (one per platform scanned) of the newest run
#                                        that has any
#         <dest>/feed/<name>/...         artifacts named <feed-prefix>* (another
#                                        engine's SARIF), newest run that has any
# Needs GH_TOKEN with actions: read.  Artifacts are data: nothing is executed.
set -euo pipefail

REPOSITORY="$1"; COMMIT="$2"; DEST="$3"; EVENTS="$4"; HEAD_REPOSITORY="${5:-$1}"; FEED_PREFIX="${6:-}"

if ! printf '%s' "$COMMIT" | grep -Eqx '[0-9a-f]{40}|[0-9a-f]{64}'; then
    echo "collect: '$COMMIT' is not a full commit id" >&2; exit 2
fi
mkdir -p "$DEST/evidence" "$DEST/results" "$DEST/scan" "$DEST/feed"

# Newest first, so the first results artifact and the first run with a scan are the newest.
RUNS="$(gh api --paginate "repos/${REPOSITORY}/actions/runs?head_sha=${COMMIT}&per_page=100" \
    --jq '.workflow_runs[] | [.id, .event, (.head_repository.full_name // "")] | @tsv' \
    | sort -t "$(printf '\t')" -k1,1nr)"

have_results=0; have_scan=0; scan_run=""; scan_failed=0; count=0; feed_run=""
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
            checklist-scan|checklist-scan-*)
                if [ -z "$scan_run" ] || [ "$scan_run" = "$run" ]; then
                    if gh run download "$run" --repo "$REPOSITORY" --name "$name" --dir "$DEST/scan/${name}"; then
                        scan_run="$run"; have_scan=$((have_scan + 1))
                    else
                        # A scan left out would read as a platform with nothing to report.
                        echo "collect: could not download $name of run $run" >&2; scan_failed=1
                    fi
                fi ;;
        esac
        if [ -n "$FEED_PREFIX" ] && [ "${name#"$FEED_PREFIX"}" != "$name" ] \
            && { [ -z "$feed_run" ] || [ "$feed_run" = "$run" ]; }; then
            gh run download "$run" --repo "$REPOSITORY" --name "$name" --dir "$DEST/feed/${name}" && feed_run="$run"
        fi
    done <<< "$names"
done <<< "$RUNS"

# Records relayed for this commit by a run that belongs to another one: an orchestrator started
# by workflow_run or workflow_dispatch (e.g. one that dispatches other repositories' CI) uploads
# them as checklist-evidence-relay-<commit>.  A pull request's own run could upload that name
# too, so the run is checked: only those two events, which a fork cannot start, are read.
relay=0
RELAYS="$(gh api --paginate "repos/${REPOSITORY}/actions/artifacts?name=checklist-evidence-relay-${COMMIT}&per_page=100" \
    --jq '.artifacts[] | select(.expired == false) | [.id, (.workflow_run.id // "")] | @tsv' \
    | sort -t "$(printf '\t')" -k1,1nr)" || RELAYS=""
while IFS="$(printf '\t')" read -r artifact run; do
    [ -n "$artifact" ] && [ -n "$run" ] || continue
    info="$(gh api "repos/${REPOSITORY}/actions/runs/${run}" \
        --jq '[.event, (.head_repository.full_name // "")] | @tsv')" || continue
    IFS="$(printf '\t')" read -r event head <<< "$info"
    case "$event" in workflow_run|workflow_dispatch) ;; *) continue ;; esac
    [ "$head" = "$REPOSITORY" ] || continue
    dir="$DEST/relay-tmp/${artifact}"
    mkdir -p "$dir"
    if gh api "repos/${REPOSITORY}/actions/artifacts/${artifact}/zip" > "$dir.zip" \
        && unzip -q -o "$dir.zip" '*.jsonl' -d "$dir"; then
        # Newest first: a file of an earlier run (same reporter, re-run) is not read again.
        for file in "$dir"/*.jsonl; do
            [ -f "$file" ] || continue
            name="$(basename "$file")"
            if printf '%s' "$name" | grep -Eqx '[A-Za-z0-9._-]{1,200}' && [ ! -e "$DEST/evidence/relay/$name" ]; then
                mkdir -p "$DEST/evidence/relay"
                cp "$file" "$DEST/evidence/relay/$name" && relay=$((relay + 1))
            fi
        done
    else
        echo "collect: could not download relayed artifact $artifact" >&2
    fi
done <<< "$RELAYS"
rm -rf "$DEST/relay-tmp"

if [ "$scan_failed" = 1 ]; then
    rm -rf "$DEST/scan"; mkdir -p "$DEST/scan"; have_scan=0
fi

echo "collect: ${count} evidence artifact(s); ${relay} relayed file(s); results: ${have_results}; scan: ${have_scan}; feed run: ${feed_run:-none}"

set -euo pipefail

if [[ -n ${POSTHOG_PROJECT_TOKEN:-} ]]; then
  export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=https://eu.i.posthog.com/i/v1/traces
  export OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=https://eu.i.posthog.com/i/v1/logs
  export OTEL_EXPORTER_OTLP_TRACES_HEADERS="Authorization=Bearer $POSTHOG_PROJECT_TOKEN"
  export OTEL_EXPORTER_OTLP_LOGS_HEADERS="$OTEL_EXPORTER_OTLP_TRACES_HEADERS"
fi

report() {
  [[ -n ${GITHUB_ISSUES_TOKEN:-} ]] || return 0
  export GH_TOKEN="$GITHUB_ISSUES_TOKEN" GH_REPO=ngalaiko/allabiografer.se
  title='Programme update problems'
  run="Spindle pipeline $TANGLED_PIPELINE_ID"
  issue=$(gh issue list --state open --search "in:title \"$title\"" --json number,title \
    --jq '[.[] | select(.title == "Programme update problems")][0].number // empty')
  if [[ $1 == success ]]; then
    if [[ -n $issue ]]; then gh issue close "$issue" --comment "Resolved by $run"; fi
  elif [[ -n $issue ]]; then
    gh issue comment "$issue" --body "$run: see the update log."
  else
    gh issue create --title "$title" --body "$run: see the update log."
  fi
}

if [[ $1 == updates ]]; then
  problems=$(mktemp)
  trap 'rm -f "$problems"' EXIT
  if PROBLEMS="$problems" nix run .#run -- --production --no-render; then
    report success
  else
    report failure
    # The updater only writes the report after building a usable programme.
    [[ -s $problems ]] || exit 1
    cat "$problems"
  fi
  unset GH_TOKEN GITHUB_ISSUES_TOKEN TMDB_ACCESS_TOKEN
fi
nix run .#run -- --production --render-only
nix run .#check-site -- --production
nix run .#deploy

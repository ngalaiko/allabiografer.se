#!/usr/bin/env bash
set -euo pipefail

if [[ -n ${POSTHOG_PROJECT_TOKEN:-} ]]; then
  export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=https://eu.i.posthog.com/i/v1/traces
  export OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=https://eu.i.posthog.com/i/v1/logs
  export OTEL_EXPORTER_OTLP_TRACES_HEADERS="Authorization=Bearer $POSTHOG_PROJECT_TOKEN"
  export OTEL_EXPORTER_OTLP_LOGS_HEADERS="$OTEL_EXPORTER_OTLP_TRACES_HEADERS"
fi

case "$1" in
  deploy)
    nix run .#run -- --production --render-only
    nix run .#check-site -- --production
    nix run .#deploy
    ;;
  update)
    nix run .#run -- --production --no-render --no-prune --source-budget 480
    ;;
  prune)
    nix run .#prune -- --production
    ;;
  newsletter)
    args=(--production --send)
    if [[ $TANGLED_PIPELINE_KIND == schedule ]]; then
      [[ $(TZ=Europe/Stockholm date +%u) == 4 ]] || exit 1
      args+=(--date "$(TZ=Europe/Stockholm date +%F)")
    elif [[ -n ${TANGLED_INPUT_EMAIL:-} ]]; then
      args+=(--email "$TANGLED_INPUT_EMAIL")
    elif [[ ${TANGLED_INPUT_CONFIRM:-} != all ]]; then
      echo 'Set email for one subscriber or confirm=all for all subscribers.' >&2
      exit 1
    fi
    nix run .#newsletter -- "${args[@]}"
    ;;
  *) exit 1 ;;
esac

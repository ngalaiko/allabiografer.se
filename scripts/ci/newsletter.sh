set -euo pipefail
[[ $TANGLED_PIPELINE_KIND == manual ]]
args=(--production --send)
if [[ -n ${TANGLED_INPUT_EMAIL:-} ]]; then
  args+=(--email "$TANGLED_INPUT_EMAIL")
elif [[ ${TANGLED_INPUT_CONFIRM:-} != all ]]; then
  echo 'Set email for one subscriber or confirm=all for all subscribers.' >&2
  exit 1
fi
nix run .#newsletter -- "${args[@]}"

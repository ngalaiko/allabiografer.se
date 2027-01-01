set -euo pipefail

nix run .#lint
nix run .#format -- --check
nix run .#test
nix build .#image --no-link

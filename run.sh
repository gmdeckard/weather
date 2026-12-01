#!/usr/bin/env bash
# Run the app straight from the source tree.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m weather "$@"

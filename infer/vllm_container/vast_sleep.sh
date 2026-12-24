#!/usr/bin/env bash
# Stop the vLLM box now (keeps the disk and the model; wake it with vast_wake.sh).
set -euo pipefail
V="${VASTAI:-$HOME/ipersona-data/venv/bin/vastai}"
ID="${VAST_INSTANCE_ID:-$(python3 -c "import json;print(json.load(open('$HOME/ipersona-data/vast_serve.json'))['new_contract'])")}"
$V stop instance "$ID" && echo "stopped instance $ID"

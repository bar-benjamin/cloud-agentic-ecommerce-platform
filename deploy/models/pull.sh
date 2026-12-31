#!/bin/sh
# Downloads the models this computer doesn't have yet. After that it needs no network.
set -eu

runner=http://models:12434
until curl -sf "$runner/models" > /dev/null; do sleep 1; done

for model in "$@"; do
  if curl -sf "$runner/models/$model" > /dev/null; then
    echo "$model is already here"
  else
    echo "Downloading $model"
    curl -sSf -o /dev/null -X POST "$runner/models/create" -d "{\"from\": \"$model\"}"
  fi
done

# One conversation at a time. The runner then remembers the prompt and the tools between
# requests, and reads only what is new. On a laptop that halves the waiting time.
curl -sSf -X POST "$runner/engines/_configure" \
  -d "{\"model\": \"$1\", \"context-size\": 16384, \"runtime-flags\": [\"--parallel\", \"1\"]}" ||
  echo "The model is already running, so its settings stay as they are"

#!/bin/sh
# Usage: sh run.sh <B clone>/remura2 <new scratch directory>
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src=$(realpath "$1")
mkdir "$2"
scratch=$(realpath "$2")
python3 "$here/build.py" "$src" "$scratch/build"
cmp "$here/BUILD-MANIFEST.json" "$scratch/build/BUILD-MANIFEST.json"
mkdir "$scratch/run"
export PYTHONPATH="$scratch/build/python:$scratch/build/test-deps"
python3 "$here/fixtures.py" "$scratch/run/fixtures.json"
node --disable-warning=ExperimentalWarning "$here/test_edge.mjs" "$src" "$scratch/build" "$scratch/run" ingest
python3 "$here/test_consumer.py" "$scratch/run"
node --disable-warning=ExperimentalWarning "$here/test_edge.mjs" "$src" "$scratch/build" "$scratch/run" ack

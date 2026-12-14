#!/bin/sh
# Load a database file into the replica's volume, replacing what is there.
#   sh deploy/bench/seed.sh path/to/neural_log.db
set -e
src=$(cd "$(dirname "$1")" && (pwd -W 2>/dev/null || pwd))
cd "$(dirname "$0")"
docker compose stop app >/dev/null 2>&1 || true
docker volume create neurallog-bench_benchdata >/dev/null
MSYS_NO_PATHCONV=1 docker run --rm -v neurallog-bench_benchdata:/data -v "$src:/src:ro" alpine \
  sh -c "rm -f /data/*; cp /src/$(basename "$1") /data/neural_log.db && chown -R 10001:10001 /data"
docker compose up -d --wait

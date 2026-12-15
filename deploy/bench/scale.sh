#!/bin/sh
# Grow the replica's database to $1 registered accounts, with the app stopped.
#   sh deploy/bench/scale.sh 1000 [template-prefix]
set -e
cd "$(dirname "$0")"
docker compose stop app >/dev/null 2>&1
MSYS_NO_PATHCONV=1 docker run --rm -v neurallog-bench_benchdata:/bench \
  -v "$(cd ../.. && (pwd -W 2>/dev/null || pwd)):/w" -w /w python:3.13-slim \
  sh -c "python scripts/benchmark.py scale --database /bench/neural_log.db \
         --template-prefix ${2:-test_user_} --total $1 --on-leaderboard && chown -R 10001:10001 /bench"
docker compose up -d --wait

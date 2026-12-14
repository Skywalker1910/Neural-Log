#!/bin/sh
# Run scripts/benchmark.py inside the replica's Docker network.
#
# Two reasons not to run it from the host: Windows-to-Docker port forwarding
# added ~75 ms to every request on the reference machine, and a client in its own
# container does not compete with the app for its 2-CPU allowance.
#
#   sh deploy/bench/run.sh load --base-url https://caddy --insecure \
#       --i-understand-this-is-live --manifest .ops/bench/accounts.json ...
cd "$(dirname "$0")/../.."
MSYS_NO_PATHCONV=1 exec docker run --rm --network neurallog-bench_default \
  -v "$(pwd -W 2>/dev/null || pwd):/w" -w /w python:3.13-slim \
  python -u scripts/benchmark.py "$@"

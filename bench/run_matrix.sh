#!/usr/bin/env bash
# Full benchmark sweep (spec §6). Fixed environment first: record it in the README.
#   DATABASE_URL=postgresql://slotguard:slotguard@localhost:5432/slotguard ./bench/run_matrix.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${SLOTGUARD_DATABASE_URL:=postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard}"
export SLOTGUARD_DATABASE_URL
PSQL_URL="${SLOTGUARD_DATABASE_URL/+asyncpg/}"
BASE_URL="${BASE_URL:-http://localhost:8000}"

echo "== 1. in-process spike (6.1): 1000 clients, 50 slots, 3 runs"
python -m bench.race_bench spike --clients 1000 --slots 50 --runs 3 --out bench/results/spike.json

echo "== 2. in-process strategy x contention matrix (6.2)"
python -m bench.race_bench matrix --hot 1 10 100 1000 --requests 4000 --clients 200 --runs 3 --out bench/results/matrix.json

echo "== 3. EXPLAIN evidence + write amplification (6.3)"
python -m bench.explain
python -m bench.write_amplification --rows 200000 --runs 3

if command -v k6 >/dev/null && curl -fs "$BASE_URL/healthz" >/dev/null; then
  echo "== 4. HTTP-level k6 runs against $BASE_URL (3 runs each)"
  for s in naive pessimistic optimistic constraint; do
    for i in 1 2 3; do STRATEGY=$s BASE_URL=$BASE_URL k6 run -q bench/k6/spike.js; done
  done
  for hot in 1 10 100 1000; do
    for s in pessimistic optimistic constraint; do
      for i in 1 2 3; do HOT=$hot STRATEGY=$s BASE_URL=$BASE_URL k6 run -q bench/k6/matrix.js; done
    done
  done
  psql "$PSQL_URL" -f bench/audit.sql
else
  echo "(skipping k6: install k6 and start the API at $BASE_URL to include HTTP-level numbers)"
fi

python -m bench.summarize bench/results/spike.json bench/results/matrix.json | tee bench/results/SUMMARY.md

# SlotGuard developer commands. Run `make help`.
PY ?= .venv/bin/python
STRATEGY ?= constraint
export SLOTGUARD_DATABASE_URL ?= postgresql+asyncpg://slotguard:slotguard@localhost:5432/slotguard

.PHONY: help venv up down migrate run worker test test-unit test-int test-conc test-prop cov lint fmt seed bench bench-spike bench-matrix explain k6-spike k6-matrix audit web web-dev web-test demo-reset smoke

help:          ## show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

venv:          ## create .venv with dev deps
	python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"

up:            ## full stack via docker compose (api x2, worker, pg18, redis, nginx, prometheus, grafana)
	docker compose up --build -d

down:          ## stop the stack
	docker compose down

migrate:       ## alembic upgrade head
	$(PY) -m alembic upgrade head

run:           ## API with autoreload on :8000
	$(PY) -m uvicorn app.main:app --reload --port 8000

web:           ## build the React frontend into app/static/dist
	cd web && npm ci && npm run build

web-dev:       ## Vite dev server on :5173 (proxies /api to :8000)
	cd web && npm run dev

web-test:      ## frontend typecheck + unit tests
	cd web && npx tsc --noEmit && npm test

smoke:         ## end-to-end check of a running app: make smoke BASE=http://localhost
	$(PY) scripts/smoke_e2e.py --base $(or $(BASE),http://localhost:8000)

demo-reset:    ## regenerate demo bookings around today
	$(PY) -m app.demo --reset

worker:        ## background workers (sweeper, outbox relay, consumer, lock sampler)
	$(PY) -m app.workers.runner

test:          ## all tests
	$(PY) -m pytest -q

test-unit:     ## unit tests (no DB)
	$(PY) -m pytest tests/unit -q

test-int:      ## integration tests (needs PG + Redis)
	$(PY) -m pytest tests/integration -q

test-conc:     ## concurrency race harness
	$(PY) -m pytest tests/concurrency -q

test-prop:     ## Hypothesis property tests
	$(PY) -m pytest tests/property -q

cov:           ## coverage report
	$(PY) -m pytest -q --cov=app --cov-report=term-missing

lint:          ## ruff lint + format check
	$(PY) -m ruff check app tests migrations bench && $(PY) -m ruff format --check app tests migrations bench

fmt:           ## auto-format
	$(PY) -m ruff check --fix app tests migrations bench && $(PY) -m ruff format app tests migrations bench

seed:          ## 10k resources x 500 = 5M bookings
	$(PY) -m bench.seed --resources 10000 --per-resource 500

bench-spike:   ## 6.1 spike (in-process): 1000 clients, 50 slots, 3 runs
	$(PY) -m bench.race_bench spike --clients 1000 --slots 50 --out bench/results/spike.json

bench-matrix:  ## 6.2 strategy x contention matrix, 3 runs per cell
	$(PY) -m bench.race_bench matrix --out bench/results/matrix.json

explain:       ## 6.3 EXPLAIN (ANALYZE, BUFFERS) evidence + write amplification
	$(PY) -m bench.explain && $(PY) -m bench.write_amplification

bench:         ## everything in bench/run_matrix.sh
	./bench/run_matrix.sh

k6-spike:      ## HTTP spike via k6 (make k6-spike STRATEGY=naive)
	STRATEGY=$(STRATEGY) k6 run bench/k6/spike.js

k6-matrix:     ## HTTP matrix via k6 (make k6-matrix STRATEGY=optimistic HOT=10)
	HOT=$(HOT) STRATEGY=$(STRATEGY) k6 run bench/k6/matrix.js

audit:         ## double-booking audit query
	psql "$(subst +asyncpg,,$(SLOTGUARD_DATABASE_URL))" -f bench/audit.sql

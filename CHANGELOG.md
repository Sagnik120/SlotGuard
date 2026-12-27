# Changelog

## v2.0.0: full-stack app
- React 18 + TypeScript SPA (Vite) served by FastAPI: landing page with live race and benchmark matrix, member booking app, admin console.
- Accounts: register/login, scrypt password hashing, HS256 JWT, member/admin roles, one-click demo accounts and seeded demo data.
- Production strategy selectable at runtime (`runtime_config`, audited); every app-level strategy is backstopped by the exclusion constraint, with backstop catches measured.
- Booking policy (opening hours, max duration, no past bookings), slot grids, atomic reschedule, titles, `.ics` export, notification inbox.
- Admin: live telemetry from Prometheus, conflict audit and first-come-first-served repair, contention hotspots, holds/outbox/dead-letter tools, spaces editor, users, audit log, booking freeze, waiting-room toggle.
- Migration 0002 (product schema); vitest frontend tests; CI frontend job; Docker image builds the SPA.
- Fix: the in-API stream consumer blocked longer than the Redis socket timeout.
- Interactive overlap audits (landing page, admin overview, conflict center) scan member spaces plus the 200 most recent race resources, so they answer in milliseconds after a 5M-row seed; `make audit` remains the full-table proof. Covered by a regression test.
- `POST /resources` (engine/benchmark API) creates internal resources; migration 0002 marks pre-existing benchmark resources internal so they never appear in the catalog.
- `scripts/smoke_e2e.py` / `make smoke`: 51 end-to-end checks against any running deployment.
- Free-tier deployment (Render + Neon + Upstash) with Redis degraded mode.
- Docs: architecture, strategy, hold-lifecycle, outbox and product-flow diagrams; ADR 0005; app screenshots; `docs/VERIFICATION.md`.
- Member screens kept non-technical (engine details live in the admin console).
- 178 backend tests.

## v1.0.0
- Six booking strategies behind one interface: naive (control), pessimistic (row / advisory), optimistic CAS, GiST exclusion constraint, SERIALIZABLE, PG18 temporal PK.
- Deterministic race-reproduction harness and hand-interleaved isolation-level proofs.
- Idempotent API with a request fingerprint; one error envelope with `request_id`.
- Hold → confirm with lazy and background expiry; transactional outbox with backoff, dead letters and an idempotent consumer.
- Availability search with multirange algebra and generation-stamped cache-aside.
- Admission control: Redis-Lua token bucket, FIFO waiting room, HMAC admission tokens; bounded-pool backpressure.
- Benchmarks: 5M-row seed, EXPLAIN evidence, write amplification, strategy × contention matrix, k6 scripts.
- Docker Compose stack with Nginx, Prometheus and a provisioned Grafana dashboard; GitHub Actions CI.

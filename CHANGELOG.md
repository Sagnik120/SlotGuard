# Changelog

## v1.0.0
- Six booking strategies behind one interface: naive (control), pessimistic (row / advisory), optimistic CAS, GiST exclusion constraint, SERIALIZABLE, PG18 temporal PK.
- Deterministic race-reproduction harness and hand-interleaved isolation-level proofs.
- Idempotent API with a request fingerprint; one error envelope with `request_id`.
- Hold → confirm with lazy and background expiry; transactional outbox with backoff, dead letters and an idempotent consumer.
- Availability search with multirange algebra and generation-stamped cache-aside.
- Admission control: Redis-Lua token bucket, FIFO waiting room, HMAC admission tokens; bounded-pool backpressure.
- Benchmarks: 5M-row seed, EXPLAIN evidence, write amplification, strategy × contention matrix, k6 scripts.
- Docker Compose stack with Nginx, Prometheus and a provisioned Grafana dashboard; GitHub Actions CI.

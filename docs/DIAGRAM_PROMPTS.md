# Diagram prompts (for Gemini or any image model)

Each prompt below is self-contained: paste it as-is. Save outputs in `docs/images/` with the filename given, then reference them from README.md / DESIGN.md (`![alt](docs/images/<file>)`).

**Tips**
- Ask for **"16:9, white background, flat vector style, no 3D, no shadows, legible 14pt+ labels"**. It's already in every prompt below.
- If the model garbles text (common with image models), ask it instead for **"the diagram as Mermaid / draw.io XML / SVG code"**, then render it on <https://mermaid.live> or <https://app.diagrams.net> and export PNG. The facts in each prompt are exact, so the code version will be accurate.
- Check every label against the prompt before committing. A misspelled SQLSTATE in an architecture diagram is worse than no diagram.

---

## 1. System architecture → `architecture.png`

```
Create a clean system architecture diagram, 16:9, white background, flat vector style, no 3D, no shadows, legible 14pt+ labels, colour-blind-safe palette (blue, orange, green, grey).

Title at top: "SlotGuard: contention-safe reservation engine".

Left to right flow:
1. "Clients / k6 load generator" (icon: several laptops) → arrow to
2. "Nginx" box with subtitle "per-IP rate limit · X-Request-ID · round-robin" → arrows to
3. Two stacked boxes "FastAPI replica 1" and "FastAPI replica 2" (subtitle "async · bounded DB pool (20, timeout 2 s)").
   Inside/next to the API show three small labelled modules stacked vertically:
   a. "Admission gate: waiting-room token + Redis token bucket → 429 Retry-After"
   b. "Booking service: Idempotency-Key + strategy dispatch"
   c. "Availability service: multirange algebra + cache-aside"
4. On the right, two datastores (cylinders):
   - "PostgreSQL 18" (blue) with bullet text: "tstzrange + EXCLUDE USING gist", "bookings / bookings_lab / bookings_temporal", "transactional outbox"
   - "Redis" (red-orange) with bullet text: "token bucket (Lua)", "waiting-room tickets", "hold TTL hints", "availability cache", "notification stream"
   Arrows: Booking service → PostgreSQL ("single INSERT, 23P01 → 409"); Availability service → PostgreSQL and → Redis; Admission gate → Redis.
5. Bottom row: a box "Worker process" with four chips: "hold sweeper (SKIP LOCKED)", "outbox relay (backoff + dead letter)", "idempotent consumer", "lock sampler"; arrows to PostgreSQL and Redis.
6. Bottom-right: "Prometheus" → "Grafana" with a dashed arrow from the FastAPI replicas labelled "/metrics".

Add a small legend: solid arrow = request path, dashed arrow = telemetry.
```

## 2. The race condition, before and after → `race-before-after.png`

```
Create a two-panel comparison diagram, 16:9, white background, flat vector style, legible 14pt+ labels.

Left panel title: "naive: check-then-insert (READ COMMITTED)", with a red header bar.
Show two vertical timelines labelled "Transaction 1" and "Transaction 2" next to a central "PostgreSQL" lane. Steps top to bottom:
 1. T1: SELECT overlap → "0 rows"
 2. T2: SELECT overlap → "0 rows (T1 not committed yet)"
 3. T1: INSERT [10:00, 11:00)
 4. T2: INSERT [10:00, 11:00)
 5. T1: COMMIT ✓
 6. T2: COMMIT ✓
Bottom of the panel: a red callout "DOUBLE-BOOKED: 1,000 clients → 20 bookings of a 1-seat slot (190 overlapping pairs)".

Right panel title: "constraint: EXCLUDE USING gist", with a green header bar.
Same two timelines:
 1. T1: INSERT [10:00, 11:00) → "GiST probe: no conflict"
 2. T2: INSERT [10:00, 11:00) → "GiST probe finds T1's in-progress row → WAITS on T1"
 3. T1: COMMIT ✓
 4. T2: wakes up → "ERROR 23P01 exclusion_violation" → API returns "409 SLOT_TAKEN"
Bottom: a green callout "0 double-bookings in every run".

Between the panels, a small grey note: "Only truly overlapping requests wait. Non-overlapping bookings on the same resource never block each other."
```

## 3. Strategy comparison cheat-sheet → `strategies.png`

```
Create a 6-row comparison infographic table, 16:9, white background, flat vector style, legible 13pt+ text, colour-blind-safe colours.

Columns: "Strategy" | "Mechanism" | "Who waits" | "Failure mode under contention" | "Correct?"
Rows:
1. naive | SELECT overlap, then INSERT (READ COMMITTED) | nobody | double-books | ❌ (red)
2. pessimistic | SELECT … FOR UPDATE on the resource row | every writer of that resource | lock convoy; bounded by lock_timeout | ✅
3. optimistic | version compare-and-swap + jittered retry | nobody, then retries | retry storm: 6.2× lower throughput at 1 hot resource | ✅
4. constraint | one INSERT; EXCLUDE USING gist; 23P01 → 409 | only overlapping inserters | flat; rare 40P01 retried | ✅ (highlight this row with a soft green background and a small "default" badge)
5. serializable | SERIALIZABLE + retry on 40001 | nobody, then aborts | flat ~2.1k/s tax from predicate-lock aborts | ✅
6. temporal_pk | PG18 PRIMARY KEY (resource_id, during WITHOUT OVERLAPS) | only overlapping inserters | no soft-cancel; lock_timeout + retry | ✅
Footer: "Measured: 4,000 requests · 200 clients · pool 20 · median of 3 runs · PostgreSQL 18".
```

## 4. Hold → confirm vs sweeper race → `hold-lifecycle.png`

```
Create a state-machine diagram plus a small race sequence, 16:9, white background, flat vector style, legible 14pt+ labels.

Top half: a state machine with four rounded states: "held" (amber), "confirmed" (green), "expired" (grey), "cancelled" (grey).
Transitions:
- start → held: "POST /holds (INSERT status='held', expires_at = now() + 5 min)"
- held → confirmed: "POST /holds/{id}/confirm: UPDATE … WHERE status='held' AND expires_at > now()  (+ outbox event, same transaction)"
- held → expired: "sweeper: FOR UPDATE SKIP LOCKED batch" and "lazy: next overlapping booking expires it in its own transaction"
- held → cancelled: "DELETE /holds/{id}"
- confirmed → cancelled: "POST /bookings/{id}/cancel"
Annotate held and confirmed with a padlock icon and the text "blocks the slot (exclusion constraint)"; annotate expired and cancelled with "slot free".

Bottom half: a small sequence titled "Confirm racing the sweeper on the same row":
lanes "User confirm", "Row #42 lock", "Sweeper".
Both arrive at the same time → "row lock serializes them" →
Branch A: "sweeper first → confirm re-checks status, 0 rows → 410 HOLD_EXPIRED"
Branch B: "confirm first → sweeper skips the locked row → 200 confirmed".
Caption: "Postgres decides. Redis TTL is only a countdown hint."
```

## 5. Transactional outbox → `outbox.png`

```
Create a left-to-right flow diagram, 16:9, white background, flat vector style, legible 14pt+ labels.

1. Box "API: confirm booking" → arrow into a dashed rectangle labelled "ONE PostgreSQL transaction" containing two cylinders side by side: "bookings (status = confirmed)" and "outbox (topic = booking.confirmed)".
2. Arrow from the outbox cylinder to "Relay worker" with chips "SELECT … FOR UPDATE SKIP LOCKED", "publish", "mark published_at".
   A red side branch from the relay: "publish failed → attempts+1, next_attempt_at = now() + 2^attempts s" looping back; after 5 attempts → a grey box "dead letter (dead_at set)".
3. Arrow from relay to "Redis Stream: slotguard:notifications".
4. Arrow to "Consumer" → "INSERT INTO notifications(booking_id) ON CONFLICT DO NOTHING" → if inserted: "send email (once)", if conflict: "duplicate, skip".
Bottom banner: "At-least-once delivery + idempotent consumer = effectively-once effect (never claim exactly-once)".
```

## 6. Benchmark headline chart (only if you want a styled version) → `matrix-styled.png`

The repo already generates `docs/images/matrix_p95.svg` from real data. To get a styled version, give Gemini the exact numbers, and never let it invent any:

```
Create a clean line chart, 16:9, white background, flat style, legible labels, colour-blind-safe colours.
Title: "p95 booking latency vs contention (lower is better)". X axis: "hot resources (fewer = more contention)", categorical values 1, 10, 100, 1000. Y axis: "p95 latency (ms)", logarithmic, 10 to 1000.
Series (use EXACTLY these values):
- optimistic (light blue): 656, 286, 173, 121
- serializable (pink): 185, 255, 302, 319
- constraint (green, thicker line, labelled "default"): 188, 140, 105, 103
- pessimistic (orange): 64, 142, 149, 103
- temporal_pk (dark blue): 113, 80, 76, 76
Footnote: "4,000 requests · 200 clients · pool 20 · median of 3 runs · PostgreSQL 18.7 · Apple M5".
```
If you rerun the benchmarks on a VM (SETUP_GUIDE Part F), regenerate the SVG with `python -m bench.summarize bench/results/matrix.json` and update the numbers in this prompt.

## 7. Product app: who does what → `product-flow.png`

```
Create a swimlane diagram, 16:9, white background, flat vector style, legible 14pt+ labels, colour-blind-safe palette.

Title: "SlotGuard web app: one booking, end to end".
Three horizontal lanes: "Member (React app)", "API (FastAPI)", "PostgreSQL / Redis / Worker".

Member lane, left to right: "Sign in (demo or email + password)" -> "Browse spaces" -> "Pick a 15-, 30- or 60-minute slot on the day grid" -> "Hold for 5 min (optional)" -> "Confirm booking" -> "Notifications: committed -> published -> delivered".
API lane: "JWT auth (bearer token, HS256)" -> "Admission gate: rate limit / waiting room (429 Retry-After)" -> "Policy checks: opening hours, max duration, no past bookings" -> "Idempotency-Key lookup" -> "Production strategy chosen by the admin at runtime (default: constraint, one INSERT)".
Data lane: "bookings: EXCLUDE USING gist (no overlap, enforced by the database)" -> "outbox row, same transaction" -> "Worker relays outbox -> Redis stream -> idempotent consumer writes notification".
Mark one decision diamond at the INSERT: "overlap?" -> yes: "409 SLOT_TAKEN, the grid refreshes and shows the slot as taken" (red); no: "201 Created" (green).
Footer: "Admins use the same API under /api/v1/admin: spaces, bookings, conflicts, holds, outbox, audit log, live telemetry, strategy switch, race lab".
```

## 8. Request path in the Docker stack → `deployment.png`

```
Create a deployment diagram, 16:9, white background, flat vector style, legible 14pt+ labels.

Title: "docker compose up: what runs".
Left: "Browser" -> "Nginx :80 (per-IP rate limit, X-Request-ID)". Nginx serves two things: "/ -> React single-page app (static files built into the API image, multi-stage Dockerfile: node:20 build stage -> python:3.12-slim runtime)" and "/api/* -> round-robin to API replica 1 and API replica 2".
Middle: "api x2 (FastAPI, 1 worker each, DB pool 20, runs `alembic upgrade head` under a Postgres advisory lock at boot)" and "worker (hold sweeper, outbox relay, consumer, lock sampler)".
Right: cylinders "PostgreSQL 18 :5432" and "Redis :6379".
Bottom: "Prometheus :9090 scrapes /metrics" -> "Grafana :3000 (dashboard 'SlotGuard')".
Side note box: "Free live demo: the same image on a Render free web service, Neon Postgres (free) and Upstash (free Redis, rediss:// TLS); workers run inside the API process (SLOTGUARD_RUN_WORKERS_IN_API=true)".
```

## 9. Contention fallback in the constraint strategy → `constraint-fallback.png`

```
Create a flowchart, 16:9, white background, flat vector style, legible 14pt+ labels.

Title: "constraint strategy: optimistic first, serialize if it keeps losing".
Start: "INSERT booking (single statement, EXCLUDE USING gist)". Box: "SET LOCAL lock_timeout = 500 ms".
Decision "result?":
 - "OK" -> green "201 Created".
 - "23P01 exclusion_violation" -> red "409 SLOT_TAKEN (someone else committed first)".
 - "40P01 deadlock detected  or  55P03 lock timeout (two inserters waited on each other)" -> "retry with jittered backoff (up to 3 times)". If still failing -> "FALLBACK: pg_advisory_xact_lock(resource_id), then INSERT again" -> loops to the decision, with caption "stragglers queue per resource, so they cannot form a wait cycle; up to 25 more retries".
Footer: "Correctness never depends on this path: the database constraint always has the final say. It only decides how patiently we wait."
```


## 10. Defence in depth: any strategy, one backstop → `defence-in-depth.png`

```
Create a layered diagram, 16:9, white background, flat vector style, no 3D, legible 14pt+ labels, colour-blind-safe palette.

Title: "The admin picks the strategy. The database keeps the promise."
Top: an "Admin console" card with a toggle row of six chips: "Exclusion constraint (default)", "Pessimistic row lock", "Advisory lock", "Optimistic CAS", "SERIALIZABLE", "Naive (demo only)". Caption: "PATCH /api/v1/admin/config -> runtime_config table (audited), picked up by every API replica within 2 s, no restart".
Middle: a wide box "Application strategy runs its protocol (lock / version check / SSI / nothing)". Arrow down labelled "INSERT into bookings".
Bottom: a thick base layer "PostgreSQL: EXCLUDE USING gist (resource_id WITH =, during WITH &&) WHERE status IN ('held','confirmed')". Two outcomes from it:
 - green arrow "no overlap -> 201 Created";
 - red arrow "overlap the app missed -> 23P01 -> 409 SLOT_TAKEN, counted as 'backstop catch' (metric booking_backstop_catches_total)".
Right side panel titled "Race lab, 25 contenders, naive strategy":
 - "Lab arena: bookings_lab (no constraint) -> 20 bookings for one slot, 190 overlapping pairs" in red;
 - "Production arena: bookings (constraint) -> 1 booking, 0 overlaps, 19 caught by the database" in green.
Footer: "Correctness never depends on the strategy. The strategy only decides latency, retries and fairness."
```

## 11. Full-stack architecture: browser to database → `fullstack.png`

```
Create a component diagram, 16:9, white background, flat vector style, legible 14pt+ labels.

Title: "SlotGuard: one deployable, three audiences".
Left column "Browser (React 18 + TypeScript, built by Vite)", three stacked boxes:
 - "Landing page (/): live counters, live race, benchmark matrix (public)";
 - "Member app (/app): spaces, day slot grid, book / hold / weekly series, reschedule, cancel, .ics, notifications";
 - "Admin console (/admin): strategy switch, maintenance / waiting room / rate limiter, race lab, live telemetry, conflict center, bookings & holds, spaces, outbox, people & audit log".
 A small badge on the column: "JWT in the browser; every request carries Authorization: Bearer; writes carry an Idempotency-Key".
Middle column "FastAPI (async)": boxes "Auth: scrypt passwords, HS256 JWT, member/admin roles", "Product API /api/v1 (spaces, me, bookings, holds)", "Admin API /api/v1/admin", "Engine: 6 strategies + policy checks", "Telemetry: Prometheus registry -> /admin/telemetry". Note: "Serves the built SPA from app/static/dist with a fallback route; unknown /api paths return a JSON 404".
Right column: cylinders "PostgreSQL 18: bookings (exclusion constraint), bookings_lab, users, runtime_config, audit_log, outbox, notifications" and "Redis: rate-limit buckets, waiting room, availability cache, event stream, contention hotspots".
Bottom box: "Worker: hold sweeper (SKIP LOCKED), outbox relay -> Redis stream, idempotent consumer -> notifications".
```

## 12. Conflict repair: first come, first served → `conflict-repair.png`

```
Create an explanatory diagram, 16:9, white background, flat vector style, legible 14pt+ labels.

Title: "Conflict center: repairing overlaps in the lab table".
Top: a timeline for one resource, 10:00 to 12:00, with four booking bars stacked: A (10:00-11:00, committed first), B (10:30-11:30, committed second), C (11:00-12:00, committed third), D (10:00-11:00, committed fourth).
Middle: "Walk live bookings in commit order (created_at, id). Keep a booking if it overlaps none already kept; otherwise cancel it."
Result row: A kept (green), B cancelled (overlaps A, red), C kept (green: touches A at 11:00 but half-open ranges [10:00, 11:00) and [11:00, 12:00) do not overlap), D cancelled (red).
Footer: "One transaction, rows locked with FOR UPDATE, written to the audit log. The production table never needs this: its constraint makes overlaps impossible."
```

**Spike:** 1000 clients released at t=0 on 50 identical slots · pool 20 · PostgreSQL 18.7 (Homebrew) · median of 3 runs

| Strategy | Created | 409 conflicts | Errors | **Double-bookings** | p50 | p95 | p99 |
|---|---|---|---|---|---|---|---|
| `naive` | 50 | 950 | 0 | ✅ 0 | 59.53 ms | 88.1 ms | 90.95 ms |
| `pessimistic` | 50 | 950 | 0 | ✅ 0 | 65.93 ms | 112.77 ms | 116.62 ms |
| `pessimistic_advisory` | 50 | 950 | 0 | ✅ 0 | 70.96 ms | 120.22 ms | 124.31 ms |
| `optimistic` | 50 | 950 | 0 | ✅ 0 | 75.92 ms | 130.81 ms | 135.29 ms |
| `constraint` | 50 | 950 | 0 | ✅ 0 | 125.7 ms | 213.64 ms | 222.48 ms |
| `serializable` | 50 | 950 | 0 | ✅ 0 | 92.75 ms | 145.27 ms | 147.9 ms |
| `temporal_pk` | 50 | 950 | 0 | ✅ 0 | 121.03 ms | 215.56 ms | 223.29 ms | 

**Naive bug surface:** 1000 clients, pool 20, median of 3 runs. `rtt` = simulated app<->DB round-trip between the SELECT and the INSERT.

| rtt | hot slots | bookings created | overlapping pairs (audit) |
|---|---|---|---|
| 0 ms | 1 | 20 | ❌ 190 |
| 0 ms | 5 | 20 | ❌ 30 |
| 0 ms | 50 | 50 | 0 |
| 1 ms | 1 | 20 | ❌ 190 |
| 1 ms | 5 | 20 | ❌ 30 |
| 1 ms | 50 | 50 | 0 |
| 5 ms | 1 | 20 | ❌ 190 |
| 5 ms | 5 | 20 | ❌ 30 |
| 5 ms | 50 | 60 | ❌ 10 | 

**Matrix:** 4000 requests from 200 concurrent clients · random 30-min slots from 2000 per resource · pool 20 · median of 3 runs

| Hot resources | `pessimistic` p95 · goodput/s · retries | `optimistic` p95 · goodput/s · retries | `constraint` p95 · goodput/s · retries | `serializable` p95 · goodput/s · retries | `temporal_pk` p95 · goodput/s · retries |
|---|---|---|---|---|---|
| 1 | 63.85 ms · 1593.4 · 0 | 656.12 ms · 293.6 · 13861 | 187.66 ms · 1825.7 · 0 | 185.41 ms · 1882.4 · 1252 | 112.87 ms · 2183.6 · 0 |
| 10 | 142.11 ms · 4631.8 · 0 | 286.41 ms · 1826.2 · 4083 | 140.33 ms · 4719.9 · 0 | 254.61 ms · 2463.8 · 2963 | 79.82 ms · 6057.8 · 0 |
| 100 | 148.75 ms · 5064.6 · 0 | 173.03 ms · 3958.7 · 405 | 104.89 ms · 5425.8 · 0 | 302.25 ms · 2172.9 · 4126 | 75.8 ms · 6947.5 · 0 |
| 1,000 | 102.73 ms · 5286.9 · 0 | 121.32 ms · 4553.4 · 44 | 103.39 ms · 5433.2 · 0 | 318.88 ms · 2113.9 · 4231 | 75.72 ms · 7107.9 · 0 | 

charts -> /Users/shrustijain/Documents/Off Campus Placement/SlotGuard/docs/images/matrix_p95.svg, matrix_goodput.svg


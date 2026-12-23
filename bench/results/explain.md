# EXPLAIN evidence

Table size: **5,000,001 bookings**. Median of 30 executions each (warm cache).

| Query | Baseline | Optimized | Baseline median | Optimized median | Speed-up |
|---|---|---|---|---|---|
| Availability, 1 resource, 1 week | seq scan | GiST (resource_id, during) | 99.70 ms | 0.20 ms | 497x |
| My bookings (heaviest user) | no index | B-tree (user_id, created_at DESC) | 57.62 ms | 0.11 ms | 507x |

## Availability (1 resource, 1-week window)

### Baseline: sequential scan
```
Nested Loop  (cost=134835.29..134837.80 rows=100 width=16) (actual time=97.869..98.473 rows=52.00 loops=1)
  Buffers: shared hit=4537 read=77264
  ->  Aggregate  (cost=134835.28..134835.29 rows=1 width=32) (actual time=97.853..98.453 rows=1.00 loops=1)
        Buffers: shared hit=4537 read=77264
        ->  Gather  (cost=1000.00..134835.04 rows=49 width=22) (actual time=2.143..98.435 rows=52.00 loops=1)
              Workers Planned: 2
              Workers Launched: 2
              Buffers: shared hit=4537 read=77264
              ->  Parallel Seq Scan on bookings b  (cost=0.00..133830.14 rows=20 width=22) (actual time=0.896..96.531 rows=17.33 loops=3)
                    Filter: ((during && '["2024-01-11 13:43:00+05:30","2024-01-18 13:43:00+05:30")'::tstzrange) AND (resource_id = '8'::bigint) AND ((status = 'confirmed'::text) OR ((status = 'held'::text) AND (expires_at > now()))))
                    Rows Removed by Filter: 1666650
                    Buffers: shared hit=4537 read=77264
  ->  Function Scan on unnest x  (cost=0.01..1.00 rows=100 width=32) (actual time=0.013..0.014 rows=52.00 loops=1)
Planning:
  Buffers: shared hit=68 read=1
Planning Time: 0.121 ms
Execution Time: 98.487 ms
```

### Optimized: GiST index from the exclusion constraint
```
Nested Loop  (cost=198.80..201.31 rows=100 width=16) (actual time=0.148..0.152 rows=52.00 loops=1)
  Buffers: shared hit=1 read=56
  ->  Aggregate  (cost=198.79..198.80 rows=1 width=32) (actual time=0.140..0.140 rows=1.00 loops=1)
        Buffers: shared hit=1 read=56
        ->  Bitmap Heap Scan on bookings b  (cost=4.92..198.54 rows=49 width=22) (actual time=0.048..0.129 rows=52.00 loops=1)
              Recheck Cond: ((resource_id = '8'::bigint) AND (during && '["2024-01-11 13:43:00+05:30","2024-01-18 13:43:00+05:30")'::tstzrange) AND (status = ANY ('{held,confirmed}'::text[])))
              Filter: ((status = 'confirmed'::text) OR ((status = 'held'::text) AND (expires_at > now())))
              Heap Blocks: exact=52
              Buffers: shared hit=1 read=56
              ->  Bitmap Index Scan on no_overlap  (cost=0.00..4.91 rows=49 width=0) (actual time=0.024..0.024 rows=52.00 loops=1)
                    Index Cond: ((resource_id = '8'::bigint) AND (during && '["2024-01-11 13:43:00+05:30","2024-01-18 13:43:00+05:30")'::tstzrange))
                    Index Searches: 1
                    Buffers: shared hit=1 read=4
  ->  Function Scan on unnest x  (cost=0.01..1.00 rows=100 width=32) (actual time=0.007..0.008 rows=52.00 loops=1)
Planning:
  Buffers: shared hit=1
Planning Time: 0.078 ms
Execution Time: 3.325 ms
```

## My bookings (keyset page of 20)

### Baseline: no index (dropped inside a rolled-back transaction)
```
Limit  (cost=90558.15..90560.48 rows=20 width=16) (actual time=67.236..68.789 rows=20.00 loops=1)
  Buffers: shared hit=136 read=53727 written=4944
  ->  Gather Merge  (cost=90558.15..100671.75 rows=86837 width=16) (actual time=67.236..68.788 rows=20.00 loops=1)
        Workers Planned: 2
        Workers Launched: 2
        Buffers: shared hit=136 read=53727 written=4944
        ->  Sort  (cost=89558.13..89648.58 rows=36182 width=16) (actual time=65.766..65.767 rows=17.67 loops=3)
              Sort Key: created_at DESC, id DESC
              Sort Method: top-N heapsort  Memory: 26kB
              Buffers: shared hit=136 read=53727 written=4944
              Worker 0:  Sort Method: top-N heapsort  Memory: 26kB
              Worker 1:  Sort Method: top-N heapsort  Memory: 26kB
              ->  Parallel Bitmap Heap Scan on bookings  (cost=3005.41..88595.34 rows=36182 width=16) (actual time=7.586..64.007 rows=28441.00 loops=3)
                    Recheck Cond: (user_id = '1'::bigint)
                    Heap Blocks: exact=19610
                    Buffers: shared hit=102 read=53727 written=4944
                    Worker 0:  Heap Blocks: exact=16610
                    Worker 1:  Heap Blocks: exact=17029
                    ->  Bitmap Index Scan on bookings_user_idem_key  (cost=0.00..2983.70 rows=86836 width=0) (actual time=4.773..4.773 rows=85323.00 loops=1)
                          Index Cond: (user_id = '1'::bigint)
                          Index Searches: 1
                          Buffers: shared hit=27 read=513
Planning:
  Buffers: shared hit=16
Planning Time: 0.049 ms
Execution Time: 68.797 ms
```

### Optimized: (user_id, created_at DESC)
```
Limit  (cost=318.99..372.66 rows=20 width=16) (actual time=0.052..0.053 rows=20.00 loops=1)
  Buffers: shared hit=7 read=22
  ->  Incremental Sort  (cost=318.99..233332.28 rows=86836 width=16) (actual time=0.051..0.052 rows=20.00 loops=1)
        Sort Key: created_at DESC, id DESC
        Presorted Key: created_at
        Full-sort Groups: 1  Sort Method: quicksort  Average Memory: 25kB  Peak Memory: 25kB
        Buffers: shared hit=7 read=22
        ->  Index Scan using bookings_user_recent on bookings  (cost=0.43..229921.58 rows=86836 width=16) (actual time=0.009..0.039 rows=23.00 loops=1)
              Index Cond: (user_id = '1'::bigint)
              Index Searches: 1
              Buffers: shared hit=7 read=19
Planning:
  Buffers: shared hit=14 read=6 dirtied=2
Planning Time: 0.139 ms
Execution Time: 0.057 ms
```

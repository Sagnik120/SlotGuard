-- Double-booking audit (run after every benchmark). MUST return 0 for every correct strategy.
-- bookings      = constraint strategy (production table)
-- bookings_lab  = naive / pessimistic / optimistic / serializable
SELECT 'bookings' AS tbl, count(*) AS overlapping_pairs
FROM bookings a JOIN bookings b
  ON a.resource_id = b.resource_id AND a.id < b.id AND a.during && b.during
 AND a.status IN ('held','confirmed') AND b.status IN ('held','confirmed')
UNION ALL
SELECT 'bookings_lab', count(*)
FROM bookings_lab a JOIN bookings_lab b
  ON a.resource_id = b.resource_id AND a.id < b.id AND a.during && b.during
 AND a.status IN ('held','confirmed') AND b.status IN ('held','confirmed');

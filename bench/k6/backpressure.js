// Spec 6.4: 2,000 VUs vs a pool of 20. Baseline: start the API with
//   SLOTGUARD_DB_POOL_TIMEOUT_S=30 SLOTGUARD_RATE_LIMIT_ENABLED=false   (unbounded waiting)
// Optimized (defaults): pool_timeout=2s -> fast 429, token bucket -> 429 + Retry-After.
import { Counter } from 'k6/metrics';
import { book, createResources, summaryTo } from './lib.js';

const booked = new Counter('booked');
const conflicts = new Counter('conflicts');
const throttled = new Counter('throttled');

export const options = {
  scenarios: {
    burst: { executor: 'ramping-vus', startVUs: 0, stages: [
      { duration: '5s', target: Number(__ENV.VUS || 2000) }, { duration: '20s', target: Number(__ENV.VUS || 2000) }, { duration: '5s', target: 0 }] },
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max'],
};

export function setup() { return { ids: createResources(50), run: Date.now() }; }

export default function (data) {
  const rid = data.ids[Math.floor(Math.random() * data.ids.length)];
  const slot = Math.floor(Math.random() * 5000);
  const start = new Date(Date.UTC(2033, 0, 1) + slot * 3600 * 1000);
  const end = new Date(start.getTime() + 3600 * 1000);
  const r = book(rid, start.toISOString(), end.toISOString(), __VU, `bp-${data.run}-${__VU}-${__ITER}`, {}, );
  if (r.status === 201) booked.add(1);
  else if (r.status === 409) conflicts.add(1);
  else if (r.status === 429) throttled.add(1);
}

export const handleSummary = summaryTo('backpressure');

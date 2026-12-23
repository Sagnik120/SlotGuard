// Spec 6.1 headline: 1,000 VUs all booking THE SAME 50 slots at t=0.
//   STRATEGY=naive k6 run bench/k6/spike.js   -> then run bench/audit.sql: > 0 double-bookings
//   STRATEGY=constraint k6 run bench/k6/spike.js -> audit returns 0
import { Counter } from 'k6/metrics';
import { book, createResources, summaryTo } from './lib.js';

const booked = new Counter('booked');
const conflicts = new Counter('conflicts');
const throttled = new Counter('throttled');

const VUS = Number(__ENV.VUS || 1000);
const SLOTS = Number(__ENV.SLOTS || 50);

export const options = {
  scenarios: { spike: { executor: 'per-vu-iterations', vus: VUS, iterations: 1, maxDuration: '2m' } },
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max'],
};

export function setup() {
  return { ids: createResources(SLOTS), start: '2031-09-01T10:00:00Z', end: '2031-09-01T11:00:00Z', run: Date.now() };
}

export default function (data) {
  const rid = data.ids[(__VU - 1) % data.ids.length];
  const r = book(rid, data.start, data.end, __VU, `spike-${data.run}-${__VU}`);
  if (r.status === 201) booked.add(1);
  else if (r.status === 409) conflicts.add(1);
  else if (r.status === 429) throttled.add(1);
}

export const handleSummary = summaryTo('spike');

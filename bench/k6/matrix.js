// Spec 6.2: strategy x contention. HOT resources share VUS clients; each request books a
// random 30-min slot on one hot resource (mostly non-overlapping, but contending per resource).
//   HOT=10 STRATEGY=optimistic k6 run bench/k6/matrix.js
import { Counter } from 'k6/metrics';
import { book, createResources, summaryTo } from './lib.js';

const booked = new Counter('booked');
const conflicts = new Counter('conflicts');
const throttled = new Counter('throttled');

const HOT = Number(__ENV.HOT || 10);
const SLOTS = Number(__ENV.SLOTS_PER_RESOURCE || 2000);

export const options = {
  scenarios: {
    steady: { executor: 'constant-vus', vus: Number(__ENV.VUS || 200), duration: __ENV.DURATION || '30s' },
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max'],
  thresholds: { http_req_failed: ['rate<0.01'] },
};

export function setup() {
  return { ids: createResources(HOT), run: Date.now() };
}

export default function (data) {
  const rid = data.ids[Math.floor(Math.random() * data.ids.length)];
  const slot = Math.floor(Math.random() * SLOTS);
  const start = new Date(Date.UTC(2032, 0, 1) + slot * 30 * 60 * 1000);
  const end = new Date(start.getTime() + 30 * 60 * 1000);
  const r = book(rid, start.toISOString(), end.toISOString(), __VU, `m-${data.run}-${__VU}-${__ITER}`);
  if (r.status === 201) booked.add(1);
  else if (r.status === 409) conflicts.add(1);
  else if (r.status === 429) throttled.add(1);
}

export const handleSummary = summaryTo(`matrix_hot${HOT}`);

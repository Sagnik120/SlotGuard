// Spec 6.3: availability search at a fixed 300 RPS. Compare CACHE=true vs CACHE=false.
//   RESOURCES=1-10000 CACHE=false k6 run bench/k6/availability.js
import http from 'k6/http';
import { check } from 'k6';
import { BASE } from './lib.js';

const MAX_ID = Number(__ENV.MAX_RESOURCE_ID || 10000);
const CACHE = __ENV.CACHE || 'true';
const HOT = Number(__ENV.HOT_RESOURCES || 100); // repeat reads concentrate on popular resources

export const options = {
  scenarios: {
    read: { executor: 'constant-arrival-rate', rate: Number(__ENV.RPS || 300), timeUnit: '1s', duration: __ENV.DURATION || '30s',
            preAllocatedVUs: 100, maxVUs: 500 },
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max'],
};

export default function () {
  const rid = 1 + Math.floor(Math.random() * Math.min(HOT, MAX_ID));
  const day = 1 + Math.floor(Math.random() * 28);
  const from = `2024-02-${String(day).padStart(2, '0')}T00:00:00Z`;
  const to = `2024-02-${String(day).padStart(2, '0')}T23:59:00Z`;
  const r = http.get(`${BASE}/api/v1/resources/${rid}/availability?from=${from}&to=${to}&cache=${CACHE}`,
    { tags: { name: 'GET availability', cache: CACHE } });
  check(r, { '200': (x) => x.status === 200 });
}

export function handleSummary(data) {
  return { [`bench/results/k6_availability_cache-${CACHE}_${Date.now()}.json`]: JSON.stringify(data, null, 2) };
}

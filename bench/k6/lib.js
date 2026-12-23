// Shared helpers for SlotGuard k6 scripts.
import http from 'k6/http';

export const BASE = __ENV.BASE_URL || 'http://localhost:8000';
export const STRATEGY = __ENV.STRATEGY || 'constraint';

export function createResources(n, kind = 'gpu') {
  const ids = [];
  for (let i = 0; i < n; i++) {
    const r = http.post(`${BASE}/api/v1/resources`, JSON.stringify({ kind, name: `k6-${Date.now()}-${i}` }),
      { headers: { 'Content-Type': 'application/json' } });
    ids.push(r.json('id'));
  }
  return ids;
}

export function book(resourceId, start, end, user, key, extraHeaders = {}) {
  return http.post(`${BASE}/api/v1/bookings`,
    JSON.stringify({ resource_id: resourceId, start, end }),
    {
      headers: Object.assign({
        'Content-Type': 'application/json', 'X-User-Id': String(user), 'Idempotency-Key': key, 'X-Strategy': STRATEGY,
      }, extraHeaders),
      tags: { name: 'POST /bookings', strategy: STRATEGY },
      responseCallback: http.expectedStatuses(201, 200, 409, 429),
    });
}

export function summaryTo(name) {
  return function (data) {
    const out = `bench/results/k6_${name}_${STRATEGY}_${Date.now()}.json`;
    return { stdout: textSummary(data), [out]: JSON.stringify(data, null, 2) };
  };
}

function textSummary(data) {
  const m = data.metrics;
  const d = m.http_req_duration ? m.http_req_duration.values : {};
  const c = (k) => (m[k] ? m[k].values.count : 0);
  return `\n[${STRATEGY}] reqs=${c('http_reqs')} created=${c('booked')} conflicts=${c('conflicts')} throttled=${c('throttled')} ` +
    `p50=${(d.med || 0).toFixed(1)}ms p95=${(d['p(95)'] || 0).toFixed(1)}ms p99=${(d['p(99)'] || 0).toFixed(1)}ms\n`;
}

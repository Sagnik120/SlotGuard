import { Activity, BarChart3, Database, Gauge, Lock, Radio, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { GroupedBars, Legend, SERIES } from '../../components/charts';
import { Content } from '../../components/Shell';
import { ErrorState, Loading, Meter, PageHead, Segmented, Stat } from '../../components/ui';
import { api } from '../../lib/api';
import { n, pretty } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { Benchmarks } from '../../lib/types';

interface Lat { count: number; mean_ms: number | null; p50_ms: number | null; p95_ms: number | null; p99_ms: number | null }
interface Telemetry {
  production_strategy: string;
  strategies: Record<string, { outcomes: Record<string, number>; retries: number; backstop_catches: number; latency?: Lat }>;
  routes: Record<string, { requests: number; errors_5xx: number; status: Record<string, number>; p95_ms?: number | null }>;
  cache: { hits: number; misses: number; hit_ratio: number | null };
  admission: Record<string, Record<string, number>>;
  pool: { size: number; checked_out: number; timeouts: number };
  locks: { waiters: number; max_wait_s: number };
  conflicts: Record<string, number>;
  workers: Record<string, number>;
}

const MATRIX_STRATS = ['constraint', 'temporal_pk', 'pessimistic', 'optimistic', 'serializable'];
const HOT = ['1', '10', '100', '1000'];

export default function Performance() {
  useTitle('Performance');
  const t = useLoad(() => api<Telemetry>('/api/v1/admin/telemetry'), [], { pollMs: 3000 });
  const bench = useLoad(() => api<Benchmarks>('/api/v1/public/benchmarks'));
  const [metric, setMetric] = useState<'p95_ms' | 'goodput_rps' | 'retries'>('p95_ms');

  if (t.error && !t.data) return <Content><ErrorState error={t.error} onRetry={t.reload} /></Content>;
  if (!t.data) return <Loading />;
  const d = t.data;
  const strategies = Object.entries(d.strategies).sort((a, b) => (b[1].latency?.count ?? 0) - (a[1].latency?.count ?? 0));
  const totalAttempts = strategies.reduce((acc, [, s]) => acc + Object.values(s.outcomes).reduce((a, b) => a + b, 0), 0);
  const catches = strategies.reduce((acc, [, s]) => acc + s.backstop_catches, 0);
  const routes = Object.entries(d.routes).filter(([k]) => k.includes('/api/')).slice(0, 12);
  const cells = bench.data?.matrix?.cells ?? {};
  const unit = metric === 'p95_ms' ? ' ms' : metric === 'goodput_rps' ? '/s' : '';

  return (
    <Content wide>
      <PageHead
        title="Performance"
        sub="Live counters from this API replica's Prometheus registry (refreshes every 3 s), and the committed benchmark matrix. Grafana aggregates every replica."
        actions={<span className="badge ok dot"><Radio size={12} /> live</span>}
      />
      <div className="grid g4" style={{ marginBottom: 20 }}>
        <Stat icon={Activity} label="Booking attempts" value={n(totalAttempts)} sub="since this process started" />
        <Stat icon={ShieldCheck} label="Backstop catches" value={n(catches)} sub="races the app let through and the DB caught" tone={catches ? 'warn' : 'ok'} />
        <Stat icon={Database} label="Cache hit ratio" value={d.cache.hit_ratio === null ? '–' : `${n(d.cache.hit_ratio * 100, 0)}%`} sub={`${n(d.cache.hits)} hits · ${n(d.cache.misses)} misses`} tone="info" />
        <Stat icon={Lock} label="Lock waiters" value={n(d.locks.waiters)} sub={`max wait ${n(d.locks.max_wait_s, 2)} s · sampled by the worker`} tone={d.locks.waiters ? 'warn' : undefined} />
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="card-head"><h3><Gauge size={18} /> Strategies, live</h3><span className="badge brand">serving: {pretty(d.production_strategy)}</span></div>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr><th>Strategy</th><th className="right">Created</th><th className="right">Conflict</th><th className="right">Replayed</th><th className="right">Timeout</th><th className="right">Retries</th><th className="right">DB catches</th><th className="right">p50</th><th className="right">p95</th><th className="right">p99</th></tr>
            </thead>
            <tbody>
              {strategies.length === 0 && <tr><td colSpan={10} className="muted small">No bookings yet in this process. Book something, or run the race lab.</td></tr>}
              {strategies.map(([name, s]) => (
                <tr key={name}>
                  <td><b>{pretty(name)}</b> {name === d.production_strategy && <span className="badge brand">live</span>}</td>
                  <td className="right">{n(s.outcomes.created ?? 0)}</td>
                  <td className="right">{n(s.outcomes.conflict ?? 0)}</td>
                  <td className="right">{n(s.outcomes.replayed ?? 0)}</td>
                  <td className="right">{n(s.outcomes.timeout ?? 0)}</td>
                  <td className="right">{n(s.retries)}</td>
                  <td className="right">{s.backstop_catches ? <span className="badge warn">{s.backstop_catches}</span> : 0}</td>
                  <td className="right">{s.latency?.p50_ms != null ? `${n(s.latency.p50_ms, 1)} ms` : '–'}</td>
                  <td className="right"><b>{s.latency?.p95_ms != null ? `${n(s.latency.p95_ms, 1)} ms` : '–'}</b></td>
                  <td className="right">{s.latency?.p99_ms != null ? `${n(s.latency.p99_ms, 1)} ms` : '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="grid g3" style={{ alignItems: 'start', marginBottom: 20 }}>
        <div className="card span2">
          <div className="card-head"><h3>HTTP routes</h3><span className="tiny faint">p95 estimated from histogram buckets</span></div>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Route</th><th className="right">Requests</th><th className="right">4xx</th><th className="right">5xx</th><th className="right">p95</th></tr></thead>
              <tbody>
                {routes.map(([k, r]) => {
                  const c4 = Object.entries(r.status).filter(([c]) => c.startsWith('4')).reduce((a, [, v]) => a + v, 0);
                  return (
                    <tr key={k}>
                      <td className="mono small">{k}</td>
                      <td className="right">{n(r.requests)}</td>
                      <td className="right">{n(c4)}</td>
                      <td className="right">{r.errors_5xx ? <span className="badge bad">{r.errors_5xx}</span> : 0}</td>
                      <td className="right">{r.p95_ms != null ? `${n(r.p95_ms, 1)} ms` : '–'}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h3>Backpressure</h3></div>
          <div className="card-body stack">
            <div>
              <div className="row between small"><span>Pool checked out</span><b>{d.pool.checked_out} / {d.pool.size}</b></div>
              <Meter pct={(100 * d.pool.checked_out) / Math.max(1, d.pool.size)} />
            </div>
            <div className="row between small"><span className="muted">Pool timeouts → 429</span><b>{n(d.pool.timeouts)}</b></div>
            {Object.entries(d.admission).map(([gate, dec]) => (
              <div key={gate} className="row between small"><span className="muted">{pretty(gate)}</span><span className="mono tiny">{Object.entries(dec).map(([k, v]) => `${k}:${v}`).join('  ')}</span></div>
            ))}
            {Object.keys(d.admission).length === 0 && <div className="small muted">No admission decisions yet. Turn the rate limiter on under Strategy & switches.</div>}
            <div className="divider" />
            {Object.entries(d.workers).map(([k, v]) => (
              <div key={k} className="row between small"><span className="muted">{pretty(k)}</span><b className="num">{n(v)}</b></div>
            ))}
            <div className="tiny faint">Worker counters show only if workers run inside this process.</div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h3><BarChart3 size={18} /> Benchmark matrix: strategy × contention</h3>
          <Segmented value={metric} onChange={setMetric} options={[{ value: 'p95_ms', label: 'p95 latency' }, { value: 'goodput_rps', label: 'Goodput' }, { value: 'retries', label: 'Retries' }]} />
        </div>
        <div className="card-body stack">
          {bench.data?.matrix ? (
            <>
              <GroupedBars
                groups={HOT.map((h) => `${h} hot resource${h === '1' ? '' : 's'}`)}
                series={MATRIX_STRATS}
                values={HOT.map((h) => MATRIX_STRATS.map((s) => cells[`${h}:${s}`]?.[metric] ?? null))}
                log={metric !== 'goodput_rps'}
                unit={unit}
              />
              <Legend items={MATRIX_STRATS.map((s, i) => ({ name: pretty(s), color: SERIES[i] }))} />
              <p className="tiny faint">
                {n(bench.data.matrix.requests)} requests from {bench.data.matrix.clients} concurrent clients per cell, 3-run median. Fewer hot resources means more contention.
                {metric !== 'goodput_rps' && ' Log scale.'} Every cell recorded 0 double-bookings in the post-run audit.
              </p>
            </>
          ) : (
            <div className="skeleton" style={{ height: 260 }} />
          )}
          {bench.data?.bug_surface && (
            <div>
              <h3 style={{ margin: '10px 0' }}>Naive, measured: how often does it double-book?</h3>
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Network RTT</th><th className="right">Slots raced</th><th className="right">Bookings created</th><th className="right">Overlapping pairs</th></tr></thead>
                  <tbody>
                    {bench.data.bug_surface.rows.map((r, i) => (
                      <tr key={i}>
                        <td>{r.rtt_ms} ms</td>
                        <td className="right">{r.slots}</td>
                        <td className="right">{r.created}</td>
                        <td className="right">{r.double_bookings ? <span className="badge bad">{r.double_bookings}</span> : <span className="badge ok">0</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </Content>
  );
}

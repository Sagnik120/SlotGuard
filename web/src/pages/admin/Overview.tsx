import {
  Activity,
  AlertOctagon,
  ArrowRight,
  CalendarCheck,
  CalendarClock,
  Database,
  Flame,
  Mailbox,
  RefreshCw,
  Server,
  ShieldCheck,
  Timer,
  XCircle,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { Bars, Heatmap, HBars, Legend } from '../../components/charts';
import { Content } from '../../components/Shell';
import { ErrorState, Loading, Meter, PageHead, Stat } from '../../components/ui';
import { api } from '../../lib/api';
import { dayKey, keyLabel, n, pretty } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';

export interface OverviewData {
  kpis: Record<string, number>;
  outbox: { pending: number; dead: number; published_24h: number; oldest_pending_s: number; notifications_sent: number };
  integrity: Record<string, number | null>;
  conflicts_prevented: number;
  infra: { pool: { size: number; checked_out: number; overflow: number }; redis: boolean; redis_breaker: string };
  config: Record<string, unknown>;
  hotspots: { resource_id: number; name: string; kind: string | null; conflicts: number }[];
}
export interface Analytics {
  timezone: string;
  daily: { day: string; confirmed: number; cancelled: number; hours: number }[];
  heatmap: { dow: number; hour: number; n: number }[];
  utilization: { id: number; name: string; kind: string; bookings: number; booked_hours: number; utilization_pct: number }[];
  by_kind: { kind: string; confirmed: number; avg_minutes: number; lead_hours: number; cancel_rate: number }[];
}

export default function Overview() {
  useTitle('Admin overview');
  const ov = useLoad(() => api<OverviewData>('/api/v1/admin/overview'), [], { pollMs: 10000 });
  const an = useLoad(() => api<Analytics>('/api/v1/admin/analytics'), [], { pollMs: 60000 });
  if (ov.error && !ov.data) return <Content><ErrorState error={ov.error} onRetry={ov.reload} /></Content>;
  if (!ov.data) return <Loading />;
  const { kpis, outbox, integrity, infra, config } = ov.data;
  const today = dayKey();
  const todayIdx = an.data?.daily.findIndex((d) => d.day === today) ?? -1;
  const guardedOk = integrity.bookings === 0 && (integrity.bookings_temporal ?? 0) === 0;

  return (
    <Content wide>
      <PageHead
        title="Operations overview"
        sub="Live state of bookings, integrity and infrastructure. Refreshes every 10 seconds."
        actions={
          <>
            <span className="badge brand">strategy: {pretty(String(config.production_strategy))}</span>
            {config.bookings_frozen ? <span className="badge bad dot">writes paused</span> : <span className="badge ok dot">accepting bookings</span>}
            <button className="btn secondary sm" onClick={() => { ov.reload(); an.reload(); }}>
              <RefreshCw size={14} /> Refresh
            </button>
          </>
        }
      />

      <div className={`callout ${guardedOk ? 'ok' : 'bad'}`} style={{ marginBottom: 20, alignItems: 'center' }}>
        {guardedOk ? <ShieldCheck size={22} color="var(--ok)" /> : <XCircle size={22} color="var(--bad)" />}
        <div className="grow">
          <b>{guardedOk ? 'Invariant holds: no overlapping live bookings in production' : 'Overlap detected in a guarded table'}</b>
          <div className="small muted">
            SQL self-join audit · bookings: <b>{integrity.bookings ?? 'n/a'}</b> · bookings_temporal: <b>{integrity.bookings_temporal ?? 'n/a'}</b> · bookings_lab (no constraint, race-lab only):{' '}
            <b style={{ color: integrity.bookings_lab ? 'var(--bad)' : undefined }}>{integrity.bookings_lab ?? 'n/a'}</b>
          </div>
        </div>
        {!!integrity.bookings_lab && (
          <Link to="/admin/conflicts" className="btn secondary sm">Repair lab conflicts <ArrowRight size={14} /></Link>
        )}
      </div>

      <div className="grid g4" style={{ marginBottom: 20 }}>
        <Stat icon={CalendarCheck} label="Bookings today" value={n(kpis.bookings_today)} sub={`${n(kpis.created_24h)} created in the last 24 h`} />
        <Stat icon={CalendarClock} label="Next 7 days" value={n(kpis.upcoming_7d)} sub={`${n(kpis.confirmed_total)} confirmed overall`} tone="info" />
        <Stat icon={ShieldCheck} label="Conflicts prevented" value={n(ov.data.conflicts_prevented)} sub="409s returned instead of a double-booking" tone="ok" />
        <Stat icon={Timer} label="Active holds" value={n(kpis.active_holds)} sub={`${n(kpis.stale_holds)} past expiry, awaiting the sweeper`} tone="warn" />
      </div>

      <div className="grid g3" style={{ alignItems: 'start' }}>
        <div className="card span2">
          <div className="card-head">
            <h3><Activity size={18} /> Bookings per day</h3>
            <Legend items={[{ name: 'Confirmed', color: '#4f46e5' }, { name: 'Cancelled / expired', color: '#cbd5e1' }]} />
          </div>
          <div className="card-body">
            {an.data ? (
              <Bars
                data={an.data.daily.map((d) => ({ label: keyLabel(d.day, { day: 'numeric' }), sub: keyLabel(d.day, { weekday: 'short', day: 'numeric', month: 'short' }), values: [d.confirmed, d.cancelled] }))}
                series={[{ name: 'Confirmed', color: '#4f46e5' }, { name: 'Cancelled', color: '#cbd5e1' }]}
                highlightFrom={todayIdx >= 0 ? todayIdx + 1 : undefined}
              />
            ) : <div className="skeleton" style={{ height: 220 }} />}
            <div className="tiny faint">Past 14 days and next 14 days (lighter bars are future bookings), by start date in {an.data?.timezone}.</div>
          </div>
        </div>

        <div className="card">
          <div className="card-head"><h3><Server size={18} /> Infrastructure</h3></div>
          <div className="card-body stack">
            <div>
              <div className="row between small"><span>DB pool in use</span><b className="num">{infra.pool.checked_out} / {infra.pool.size}</b></div>
              <Meter pct={(100 * infra.pool.checked_out) / Math.max(1, infra.pool.size)} />
            </div>
            <Row label="Redis" value={infra.redis ? <span className="badge ok dot">up</span> : <span className="badge bad dot">down: degraded mode</span>} />
            <Row label="Redis circuit breaker" value={<span className={`badge ${infra.redis_breaker === 'closed' ? 'ok' : 'warn'}`}>{infra.redis_breaker}</span>} />
            <Row label="Outbox backlog" value={<b className="num">{n(outbox.pending)}</b>} />
            <Row label="Oldest pending event" value={<span className="num">{outbox.oldest_pending_s ? `${n(outbox.oldest_pending_s, 1)} s` : '–'}</span>} />
            <Row label="Dead letters" value={outbox.dead ? <Link to="/admin/events" className="badge bad">{outbox.dead} to replay</Link> : <span className="badge ok">0</span>} />
            <Row label="Notifications delivered" value={<b className="num">{n(outbox.notifications_sent)}</b>} />
          </div>
        </div>

        <div className="card span2">
          <div className="card-head"><h3><Flame size={18} /> When people book</h3><span className="tiny faint">weekday × hour · last 30 days and next 14</span></div>
          <div className="card-body">{an.data ? <Heatmap cells={an.data.heatmap} /> : <div className="skeleton" style={{ height: 200 }} />}</div>
        </div>

        <div className="card">
          <div className="card-head"><h3><AlertOctagon size={18} /> Contention hotspots</h3></div>
          <div className="card-body">
            {ov.data.hotspots.length === 0 ? (
              <p className="small muted">No 409s yet. Open two tabs and race for the same slot, or run the <Link to="/admin/lab">race lab</Link>.</p>
            ) : (
              <HBars rows={ov.data.hotspots.map((h) => ({ label: h.name, value: h.conflicts }))} format={(v) => `${v} × 409`} />
            )}
          </div>
        </div>

        <div className="card span2">
          <div className="card-head"><h3><Database size={18} /> Utilisation by space</h3><span className="tiny faint">booked share of opening hours, ±7 days</span></div>
          <div className="card-body">
            {an.data ? (
              <HBars rows={an.data.utilization.slice(0, 10).map((u) => ({ label: u.name, value: u.utilization_pct, sub: `${u.bookings} bookings · ${u.booked_hours} h` }))} format={(v) => `${v}%`} />
            ) : <div className="skeleton" style={{ height: 200 }} />}
          </div>
        </div>

        <div className="card">
          <div className="card-head"><h3><Mailbox size={18} /> Booking patterns</h3></div>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Type</th><th className="right">Avg</th><th className="right">Lead</th><th className="right">Cancel</th></tr></thead>
              <tbody>
                {(an.data?.by_kind ?? []).map((k) => (
                  <tr key={k.kind}>
                    <td>{pretty(k.kind)}</td>
                    <td className="right">{Math.round(k.avg_minutes)} m</td>
                    <td className="right">{n(k.lead_hours, 0)} h</td>
                    <td className="right">{n(100 * k.cancel_rate, 0)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </Content>
  );
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="row between small">
      <span className="muted">{label}</span>
      {value}
    </div>
  );
}

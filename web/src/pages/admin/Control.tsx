import { AlertTriangle, CheckCircle2, Gauge, RotateCcw, Settings2, Timer, Users, Wrench, Zap } from 'lucide-react';
import { useState } from 'react';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { ErrorState, Loading, Modal, PageHead, Spinner, Toggle } from '../../components/ui';
import { api } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { countdown, n } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { Benchmarks } from '../../lib/types';

interface StrategyInfo {
  name: string;
  label: string;
  how: string;
  pros: string;
  cons: string;
  description: string;
}
interface ConfigData {
  settings: { key: string; value: unknown; default: unknown; type: string; description: string }[];
  strategies: StrategyInfo[];
  ttl_s: number;
}

export default function Control() {
  useTitle('Strategy & switches');
  const toast = useToast();
  const { refreshMeta } = useAuth();
  const cfg = useLoad(() => api<ConfigData>('/api/v1/admin/config'));
  const bench = useLoad(() => api<Benchmarks>('/api/v1/public/benchmarks'));
  const [saving, setSaving] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  if (cfg.error && !cfg.data) return <Content><ErrorState error={cfg.error} onRetry={cfg.reload} /></Content>;
  if (!cfg.data) return <Loading />;
  const val = (k: string) => cfg.data!.settings.find((s) => s.key === k)?.value;
  const desc = (k: string) => cfg.data!.settings.find((s) => s.key === k)?.description;
  const active = String(val('production_strategy'));

  const patch = async (changes: Record<string, unknown>, label: string) => {
    setSaving(Object.keys(changes)[0]);
    try {
      await api('/api/v1/admin/config', { method: 'PATCH', body: changes });
      toast('ok', label, `Live on this replica now, and on every other replica within ${cfg.data!.ttl_s} s.`);
      await Promise.all([cfg.reload(), refreshMeta()]);
    } catch (e) {
      toast('bad', 'Change rejected', (e as Error).message);
    } finally {
      setSaving(null);
    }
  };

  const resetDemo = async () => {
    setSaving('reset');
    try {
      const out = await api<{ deleted: number; bookings_created: number }>('/api/v1/admin/demo/reset', { method: 'POST' });
      toast('ok', 'Demo data regenerated', `${out.deleted} bookings removed, ${out.bookings_created} created around today.`);
      setConfirmReset(false);
    } catch (e) {
      toast('bad', 'Reset failed', (e as Error).message);
    } finally {
      setSaving(null);
    }
  };

  const cells = bench.data?.matrix?.cells ?? {};
  return (
    <Content wide>
      <PageHead
        title="Strategy & switches"
        sub="Change how member bookings are protected, without a deploy. Every change is validated, written to runtime_config and recorded in the audit log."
      />

      <div className="callout" style={{ marginBottom: 18 }}>
        <Settings2 size={18} />
        <div className="small">
          <b>Defence in depth.</b> Whichever strategy you pick, member bookings are written to the <code>bookings</code> table, where the GiST exclusion constraint has the
          final say. App-level strategies (locks, CAS, SSI, even <i>naive</i>) run their protocol first. If one lets a race through, the database rejects it and the event is counted as a{' '}
          <b>backstop catch</b> on the Performance page.
        </div>
      </div>

      <div className="grid g3" style={{ marginBottom: 28 }}>
        {cfg.data.strategies.map((s) => {
          const hot = cells[`1:${s.name}`];
          const cool = cells[`1000:${s.name}`];
          const on = s.name === active;
          return (
            <div key={s.name} className={`strategy${on ? ' active' : ''}`}>
              <div className="row between">
                <h3>{s.label}</h3>
                {on ? <span className="badge brand"><CheckCircle2 size={12} /> active</span> : s.name === 'naive' ? <span className="badge warn">demo only</span> : null}
              </div>
              <p className="small muted">{s.how}</p>
              <div className="pc">
                <div className="pro"><b>Good at</b>{s.pros}</div>
                <div className="con"><b>Costs</b>{s.cons}</div>
              </div>
              {hot && (
                <div className="mini-metrics">
                  <div><b>{n(hot.p95_ms, 1)} ms</b>p95 · 1 hot</div>
                  <div><b>{n(hot.goodput_rps)}/s</b>goodput · hot</div>
                  {cool && <div><b>{n(cool.p95_ms, 1)} ms</b>p95 · spread</div>}
                </div>
              )}
              <button className={`btn ${on ? 'secondary' : 'primary'} sm`} style={{ marginTop: 'auto' }} disabled={on || !!saving} onClick={() => patch({ production_strategy: s.name }, `Production strategy → ${s.label}`)}>
                {saving === 'production_strategy' && !on ? <Spinner /> : on ? 'Currently serving bookings' : <><Zap size={14} /> Make active</>}
              </button>
            </div>
          );
        })}
      </div>

      <div className="grid g2" style={{ alignItems: 'start' }}>
        <div className="card">
          <div className="card-head"><h3><Gauge size={18} /> Traffic switches</h3></div>
          <div className="card-body">
            <Setting icon={Wrench} title="Maintenance mode" text={desc('bookings_frozen')}>
              <Toggle label="Maintenance mode" checked={!!val('bookings_frozen')} disabled={!!saving} onChange={(v) => patch({ bookings_frozen: v }, v ? 'Bookings paused' : 'Bookings reopened')} />
            </Setting>
            <Setting icon={Users} title="Waiting room" text={desc('waiting_room_enabled')}>
              <Toggle label="Waiting room" checked={!!val('waiting_room_enabled')} disabled={!!saving} onChange={(v) => patch({ waiting_room_enabled: v }, v ? 'Waiting room on' : 'Waiting room off')} />
            </Setting>
            <Setting icon={Gauge} title="Rate limiter" text={desc('rate_limit_enabled')}>
              <Toggle label="Rate limiter" checked={!!val('rate_limit_enabled')} disabled={!!saving} onChange={(v) => patch({ rate_limit_enabled: v }, v ? 'Rate limiter on' : 'Rate limiter off')} />
            </Setting>
            <Setting icon={Timer} title={`Hold duration · ${countdown(Number(val('hold_ttl_s')))}`} text={desc('hold_ttl_s')}>
              <select className="select input sm" style={{ width: 120 }} value={Number(val('hold_ttl_s'))} disabled={!!saving} onChange={(e) => patch({ hold_ttl_s: +e.target.value }, 'Hold duration updated')} aria-label="Hold duration">
                {[60, 120, 300, 600, 900].map((s) => <option key={s} value={s}>{s / 60} min</option>)}
              </select>
            </Setting>
          </div>
        </div>

        <div className="card">
          <div className="card-head"><h3><AlertTriangle size={18} /> Demo data</h3></div>
          <div className="card-body stack">
            <p className="small muted">
              Regenerate about three weeks of realistic bookings around today. Accounts, spaces and race-lab rows are kept. Generated bookings go through the exclusion
              constraint too (<code>ON CONFLICT DO NOTHING</code>), so the seed can never create an overlap.
            </p>
            <button className="btn soft-danger" style={{ alignSelf: 'flex-start' }} onClick={() => setConfirmReset(true)}>
              <RotateCcw size={15} /> Reset demo bookings
            </button>
            <div className="divider" />
            <div className="small muted">
              <b style={{ color: 'var(--text)' }}>Where do switches live?</b> A <code>runtime_config</code> row per key, read through a {cfg.data.ttl_s}-second per-process cache, so no query runs on
              the hot path and a change reaches every API replica within that window.
            </div>
          </div>
        </div>
      </div>

      {confirmReset && (
        <Modal
          title="Reset demo bookings?"
          sub="All member bookings on catalog spaces are deleted and regenerated."
          onClose={() => setConfirmReset(false)}
          footer={
            <>
              <button className="btn secondary" onClick={() => setConfirmReset(false)}>Cancel</button>
              <button className="btn danger" onClick={resetDemo} disabled={saving === 'reset'}>{saving === 'reset' ? <Spinner /> : 'Reset now'}</button>
            </>
          }
        >
          <p className="muted small">This is meant for the shared demo deployment. Availability caches are invalidated by bumping each space's cache generation.</p>
        </Modal>
      )}
    </Content>
  );
}

function Setting({ icon: I, title, text, children }: { icon: typeof Gauge; title: string; text?: string; children: React.ReactNode }) {
  return (
    <div className="setting">
      <div className="row top">
        <span className="stat-icon"><I size={16} /></span>
        <div>
          <b>{title}</b>
          <div className="small muted">{text}</div>
        </div>
      </div>
      {children}
    </div>
  );
}

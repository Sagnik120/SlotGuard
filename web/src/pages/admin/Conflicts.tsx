import { AlertOctagon, CheckCircle2, Flame, ShieldCheck, Wand2, XCircle } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { HBars } from '../../components/charts';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { Empty, ErrorState, Modal, PageHead, Segmented, Spinner } from '../../components/ui';
import { api } from '../../lib/api';
import { dateShort, n, range } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';

interface Pair {
  a_id: number;
  b_id: number;
  resource_id: number;
  space_name: string;
  a_start: string;
  a_end: string;
  a_user: number;
  a_created: string;
  b_start: string;
  b_end: string;
  b_user: number;
  b_created: string;
}
interface ConflictData {
  table: string;
  total_pairs: number | null;
  resources_affected: number;
  scope?: string;
  pairs: Pair[];
  hotspots: { resource_id: number; name: string; conflicts: number }[];
}
type Table = 'bookings_lab' | 'bookings' | 'bookings_temporal';

export default function Conflicts() {
  useTitle('Conflict center');
  const toast = useToast();
  const [table, setTable] = useState<Table>('bookings_lab');
  const data = useLoad(() => api<ConflictData>(`/api/v1/admin/conflicts?table=${table}`), [table]);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);

  const resolve = async (cancel_ids?: number[]) => {
    setBusy(cancel_ids ? String(cancel_ids[0]) : 'all');
    try {
      const out = await api<{ cancelled: number[]; remaining_pairs: number }>('/api/v1/admin/conflicts/resolve', { body: { table, cancel_ids } });
      toast('ok', `Cancelled ${out.cancelled.length} booking${out.cancelled.length === 1 ? '' : 's'}`, `${out.remaining_pairs} overlapping pairs remain in ${table}.`);
      setConfirmAll(false);
      data.reload();
    } catch (e) {
      toast('bad', 'Repair failed', (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const d = data.data;
  const clean = d && (d.total_pairs ?? 0) === 0;
  const guarded = table !== 'bookings_lab';
  return (
    <Content wide>
      <PageHead
        title="Conflict center"
        sub="Find overlapping live bookings with the same self-join the benchmarks use, and repair them. Production tables cannot hold overlaps because the constraint forbids it. The lab table holds whatever the race lab left behind."
        actions={
          <Segmented value={table} onChange={setTable} options={[{ value: 'bookings_lab', label: 'Lab table' }, { value: 'bookings', label: 'Production' }, { value: 'bookings_temporal', label: 'PG18 temporal' }]} />
        }
      />
      {data.error && <ErrorState error={data.error} onRetry={data.reload} />}

      <div className="grid g3" style={{ alignItems: 'start' }}>
        <div className="span2 stack lg">
          <div className={`callout ${clean ? 'ok' : 'bad'}`} style={{ alignItems: 'center' }}>
            {clean ? <ShieldCheck size={22} color="var(--ok)" /> : <AlertOctagon size={22} color="var(--bad)" />}
            <div className="grow">
              <b>{d ? (clean ? `No overlaps in ${table}` : `${n(d.total_pairs ?? 0)} overlapping pairs across ${d.resources_affected} resources`) : 'Auditing…'}</b>
              <div className="small muted">
                {guarded
                  ? 'This table is protected by an exclusion constraint / temporal primary key. The audit here is a proof, not a to-do list.'
                  : 'bookings_lab has no constraint on purpose: it is where app-level strategies are tested alone. Naive leaves overlaps here.'}
              </div>
            </div>
            {!clean && d && (
              <button className="btn primary" onClick={() => setConfirmAll(true)} disabled={!!busy}>
                <Wand2 size={16} /> Resolve all (first come, first served)
              </button>
            )}
          </div>

          <div className="card">
            <div className="card-head"><h3><XCircle size={18} /> Overlapping pairs</h3><span className="tiny faint">showing up to 200</span></div>
            {d && d.pairs.length === 0 && (
              <Empty icon={CheckCircle2} title="Nothing to repair">
                {guarded ? 'As expected.' : <>Run naive in the <Link to="/admin/lab">race lab</Link> to create some.</>}
              </Empty>
            )}
            {d && d.pairs.length > 0 && (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr><th>Resource</th><th>Booking A (earlier)</th><th>Booking B</th><th className="right">Action</th></tr>
                  </thead>
                  <tbody>
                    {d.pairs.map((p) => (
                      <tr key={`${p.a_id}-${p.b_id}`}>
                        <td><b>{p.space_name}</b><div className="tiny faint">#{p.resource_id}</div></td>
                        <td>
                          <span className="mono small">#{p.a_id}</span> · user {p.a_user}
                          <div className="tiny faint">{dateShort(p.a_start)}, {range(p.a_start, p.a_end)}</div>
                        </td>
                        <td>
                          <span className="mono small">#{p.b_id}</span> · user {p.b_user}
                          <div className="tiny faint">{dateShort(p.b_start)}, {range(p.b_start, p.b_end)}</div>
                        </td>
                        <td className="right">
                          <button className="btn soft-danger sm" onClick={() => resolve([p.b_id])} disabled={!!busy}>
                            {busy === String(p.b_id) ? <Spinner /> : `Cancel #${p.b_id}`}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>

        <div className="stack lg">
          <div className="card">
            <div className="card-head"><h3><Flame size={18} /> Most contested spaces</h3></div>
            <div className="card-body">
              {d?.hotspots.length ? <HBars rows={d.hotspots.map((h) => ({ label: h.name, value: h.conflicts }))} format={(v) => `${v}`} /> : <p className="small muted">Counts of 409 SLOT_TAKEN per space appear here (Redis sorted set).</p>}
            </div>
          </div>
          <div className="card pad small muted stack">
            <b style={{ color: 'var(--text)' }}>How "resolve all" decides</b>
            <span>For each resource, live bookings are walked in commit order (<code>created_at, id</code>). A booking is kept if it overlaps none already kept, otherwise it is cancelled. That is the fair rule: whoever committed first keeps the slot.</span>
            <span>Everything runs in one transaction with <code>FOR UPDATE</code> row locks, and the result is written to the audit log.</span>
            {d?.scope && <span>Scanned: {d.scope}, so the page stays fast after a 5M-row benchmark seed. The full-table audit is <code>make audit</code>.</span>}
          </div>
        </div>
      </div>

      {confirmAll && d && (
        <Modal
          title="Resolve every overlap?"
          sub={`${n(d.total_pairs ?? 0)} pairs in ${table}`}
          onClose={() => setConfirmAll(false)}
          footer={
            <>
              <button className="btn secondary" onClick={() => setConfirmAll(false)}>Cancel</button>
              <button className="btn primary" onClick={() => resolve()} disabled={busy === 'all'}>{busy === 'all' ? <Spinner /> : 'Resolve'}</button>
            </>
          }
        >
          <p className="muted small">The earliest-committed booking in each overlapping cluster survives, and later ones are marked cancelled. This cannot be undone from the UI.</p>
        </Modal>
      )}
    </Content>
  );
}

import { ArrowRight, Mailbox, RefreshCw, RotateCcw, Send } from 'lucide-react';
import { Fragment, useState } from 'react';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { Empty, ErrorState, PageHead, Segmented, Spinner, Stat } from '../../components/ui';
import { api } from '../../lib/api';
import { n, relative } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';

interface Event {
  id: number;
  topic: string;
  aggregate_id: number;
  payload: Record<string, unknown>;
  created_at: string;
  published_at: string | null;
  attempts: number;
  next_attempt_at: string;
  last_error: string | null;
  dead_at: string | null;
}
interface OutboxData {
  counts: { pending: number; published: number; dead: number; total: number };
  topics: Record<string, number>;
  events: Event[];
}
type Status = 'all' | 'pending' | 'published' | 'dead';

export default function Events() {
  useTitle('Event outbox');
  const toast = useToast();
  const [status, setStatus] = useState<Status>('all');
  const data = useLoad(() => api<OutboxData>(`/api/v1/admin/outbox?status=${status}`), [status], { pollMs: 4000 });
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);

  const act = async (what: 'relay' | 'retry', id?: number) => {
    setBusy(what + (id ?? ''));
    try {
      if (what === 'relay') {
        const s = await api<{ published: number; failed: number; dead: number }>('/api/v1/admin/outbox/relay', { method: 'POST' });
        toast('ok', `Relay pass: ${s.published} published`, `${s.failed} failed (will back off), ${s.dead} dead-lettered`);
      } else {
        const r = await api<{ requeued: number }>(`/api/v1/admin/outbox/retry${id ? `?outbox_id=${id}` : ''}`, { method: 'POST' });
        toast('ok', `Requeued ${r.requeued} dead letter${r.requeued === 1 ? '' : 's'}`, 'Attempts reset; the next relay pass picks them up.');
      }
      data.reload();
    } catch (e) {
      toast('bad', 'Action failed', (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const c = data.data?.counts;
  return (
    <Content wide>
      <PageHead
        title="Event outbox"
        sub="Booking events are written in the same transaction as the booking (no dual-write). A relay publishes them to a Redis Stream with exponential backoff, and an idempotent consumer delivers notifications."
        actions={
          <>
            <button className="btn secondary" onClick={() => act('retry')} disabled={!c?.dead || !!busy}><RotateCcw size={15} /> Requeue all dead</button>
            <button className="btn primary" onClick={() => act('relay')} disabled={!!busy}>{busy === 'relay' ? <Spinner /> : <Send size={15} />} Run relay now</button>
          </>
        }
      />
      <div className="row wrap" style={{ gap: 10, marginBottom: 18, fontSize: 13 }}>
        <span className="badge brand">booking committed</span><ArrowRight size={14} className="faint" />
        <span className="badge">outbox row (same txn)</span><ArrowRight size={14} className="faint" />
        <span className="badge info">relay · FOR UPDATE SKIP LOCKED</span><ArrowRight size={14} className="faint" />
        <span className="badge">Redis Stream</span><ArrowRight size={14} className="faint" />
        <span className="badge ok">consumer · dedupe on booking_id</span>
      </div>
      <div className="grid g4" style={{ marginBottom: 18 }}>
        <Stat icon={Mailbox} label="Total events" value={c ? n(c.total) : '–'} sub={Object.entries(data.data?.topics ?? {}).map(([t, v]) => `${t.replace('booking.', '')} ${v}`).join(' · ')} />
        <Stat icon={RefreshCw} label="Pending" value={c ? n(c.pending) : '–'} sub="waiting for the relay" tone="info" />
        <Stat icon={Send} label="Published" value={c ? n(c.published) : '–'} sub="at-least-once delivered" tone="ok" />
        <Stat icon={RotateCcw} label="Dead letters" value={c ? n(c.dead) : '–'} sub="parked after max attempts" tone={c?.dead ? 'bad' : undefined} />
      </div>
      <div className="row between" style={{ marginBottom: 12 }}>
        <Segmented value={status} onChange={setStatus} options={(['all', 'pending', 'published', 'dead'] as Status[]).map((s) => ({ value: s, label: s[0].toUpperCase() + s.slice(1) }))} />
        <span className="tiny faint">auto-refresh 4 s · newest first · 100 rows</span>
      </div>
      {data.error && <ErrorState error={data.error} onRetry={data.reload} />}
      <div className="card table-wrap">
        <table className="table">
          <thead><tr><th>#</th><th>Topic</th><th>Booking</th><th>Created</th><th>State</th><th className="right">Attempts</th><th>Last error</th><th className="right" /></tr></thead>
          <tbody>
            {(data.data?.events ?? []).map((e) => (
              <Fragment key={e.id}>
                <tr onClick={() => setOpen(open === e.id ? null : e.id)} style={{ cursor: 'pointer' }}>
                  <td className="mono small">{e.id}</td>
                  <td className="mono small">{e.topic}</td>
                  <td className="mono small">#{e.aggregate_id}</td>
                  <td className="small muted">{relative(e.created_at)}</td>
                  <td>
                    {e.dead_at ? <span className="badge bad dot">dead</span> : e.published_at ? <span className="badge ok dot">published {relative(e.published_at)}</span> : <span className="badge info dot">pending</span>}
                  </td>
                  <td className="right">{e.attempts}</td>
                  <td className="small" style={{ color: 'var(--bad)', maxWidth: 260 }}><span className="ellipsis" style={{ display: 'block' }}>{e.last_error ?? ''}</span></td>
                  <td className="right">
                    {e.dead_at && (
                      <button className="btn secondary sm" onClick={(ev) => { ev.stopPropagation(); act('retry', e.id); }} disabled={!!busy}>
                        <RotateCcw size={13} /> Requeue
                      </button>
                    )}
                  </td>
                </tr>
                {open === e.id && (
                  <tr>
                    <td colSpan={8} style={{ background: 'var(--surface-2)' }}>
                      <div className="code-block" style={{ fontSize: 12 }}>{JSON.stringify(e.payload, null, 2)}</div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
        {data.data && data.data.events.length === 0 && <Empty icon={Mailbox} title="No events in this state" />}
      </div>
    </Content>
  );
}

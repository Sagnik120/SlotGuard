import { Brush, Search, Timer, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { Empty, ErrorState, Modal, PageHead, Spinner, StatusBadge } from '../../components/ui';
import { api, qs } from '../../lib/api';
import { countdown, dateShort, range, relative } from '../../lib/format';
import { useLoad, useNow, useTitle } from '../../lib/hooks';

interface Row {
  id: number;
  resource_id: number;
  space_name: string;
  space_kind: string;
  user_id: number;
  email: string | null;
  user_name: string | null;
  start: string;
  end: string;
  status: string;
  created_at: string;
  expires_at: string | null;
  title: string | null;
}
interface Hold {
  id: number;
  space_name: string;
  user_id: number;
  email: string | null;
  start: string;
  end: string;
  expires_at: string;
  seconds_left: number;
}

export default function AdminBookings() {
  useTitle('Bookings & holds');
  const toast = useToast();
  const [tab, setTab] = useState<'bookings' | 'holds'>('bookings');
  const [status, setStatus] = useState('');
  const [when, setWhen] = useState('upcoming');
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const rows = useLoad(() => api<Row[]>(`/api/v1/admin/bookings${qs({ status, when, q: query })}`), [status, when, query]);
  const holds = useLoad(() => api<Hold[]>('/api/v1/admin/holds'), [], { pollMs: 5000 });
  const [victim, setVictim] = useState<Row | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const now = useNow(1000);

  const cancel = async () => {
    if (!victim) return;
    setBusy(true);
    try {
      await api(`/api/v1/admin/bookings/${victim.id}/cancel`, { body: { reason } });
      toast('ok', `Booking #${victim.id} cancelled`, 'A booking.cancelled event was queued for the member.');
      setVictim(null);
      setReason('');
      rows.reload();
      holds.reload();
    } catch (e) {
      toast('bad', 'Could not cancel', (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sweep = async () => {
    try {
      const out = await api<{ expired: number }>('/api/v1/admin/holds/sweep', { method: 'POST' });
      toast('ok', `Sweeper expired ${out.expired} hold${out.expired === 1 ? '' : 's'}`, 'UPDATE … FOR UPDATE SKIP LOCKED, in batches.');
      holds.reload();
    } catch (e) {
      toast('bad', 'Sweep failed', (e as Error).message);
    }
  };

  return (
    <Content wide>
      <PageHead title="Bookings & holds" sub="Search every member booking, cancel with a reason (audited and notified), and watch holds count down." />
      <div className="tabs" style={{ marginBottom: 16 }}>
        <button className={tab === 'bookings' ? 'on' : ''} onClick={() => setTab('bookings')}>Bookings</button>
        <button className={tab === 'holds' ? 'on' : ''} onClick={() => setTab('holds')}>
          Holds {holds.data && <span className="count">{holds.data.length}</span>}
        </button>
      </div>

      {tab === 'bookings' ? (
        <>
          <form className="row wrap" style={{ marginBottom: 14 }} onSubmit={(e) => { e.preventDefault(); setQuery(q); }}>
            <div className="search" style={{ width: 320 }}>
              <Search size={16} />
              <input className="input" placeholder="Member email, name, space or title" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search bookings" />
            </div>
            <select className="select input" style={{ width: 150 }} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
              <option value="">Any status</option>
              {['confirmed', 'held', 'cancelled', 'expired'].map((s) => <option key={s}>{s}</option>)}
            </select>
            <select className="select input" style={{ width: 140 }} value={when} onChange={(e) => setWhen(e.target.value)} aria-label="When">
              <option value="upcoming">Upcoming</option>
              <option value="past">Past</option>
              <option value="all">All time</option>
            </select>
            <button className="btn secondary">Search</button>
          </form>
          {rows.error && <ErrorState error={rows.error} onRetry={rows.reload} />}
          <div className="card table-wrap">
            <table className="table">
              <thead><tr><th>#</th><th>When</th><th>Space</th><th>Member</th><th>Title</th><th>Status</th><th>Created</th><th className="right" /></tr></thead>
              <tbody>
                {(rows.data ?? []).map((b) => (
                  <tr key={b.id}>
                    <td className="mono small">{b.id}</td>
                    <td><b>{dateShort(b.start)}</b><div className="tiny faint">{range(b.start, b.end)}</div></td>
                    <td>{b.space_name}</td>
                    <td>{b.user_name ?? <span className="faint">user {b.user_id}</span>}<div className="tiny faint">{b.email}</div></td>
                    <td className="small">{b.title ?? <span className="faint">–</span>}</td>
                    <td><StatusBadge status={b.status} /></td>
                    <td className="small muted">{relative(b.created_at)}</td>
                    <td className="right">
                      {(b.status === 'confirmed' || b.status === 'held') && (
                        <button className="btn soft-danger sm" onClick={() => setVictim(b)}><Trash2 size={14} /> Cancel</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.data && rows.data.length === 0 && <Empty title="No bookings match" />}
            {!rows.data && <div className="center-pad"><Spinner lg /></div>}
          </div>
        </>
      ) : (
        <>
          <div className="row between" style={{ marginBottom: 14 }}>
            <p className="small muted">A hold occupies its slot exactly like a booking (the constraint covers both). The worker sweeps expired holds every few seconds, and you can also run a sweep now.</p>
            <button className="btn secondary" onClick={sweep}><Brush size={15} /> Run sweeper now</button>
          </div>
          <div className="card table-wrap">
            <table className="table">
              <thead><tr><th>#</th><th>Space</th><th>When</th><th>Member</th><th>Time left</th></tr></thead>
              <tbody>
                {(holds.data ?? []).map((h) => {
                  const left = Math.max(0, (new Date(h.expires_at).getTime() - now) / 1000);
                  return (
                    <tr key={h.id}>
                      <td className="mono small">{h.id}</td>
                      <td>{h.space_name}</td>
                      <td>{dateShort(h.start)}, {range(h.start, h.end)}</td>
                      <td className="small">{h.email ?? `user ${h.user_id}`}</td>
                      <td>{h.seconds_left > 0 ? <span className="badge warn"><Timer size={12} /> {countdown(left)}</span> : <span className="badge bad">expired, awaiting sweep</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {holds.data && holds.data.length === 0 && <Empty icon={Timer} title="No holds right now">Members create holds from a space page.</Empty>}
          </div>
        </>
      )}

      {victim && (
        <Modal
          title={`Cancel booking #${victim.id}?`}
          sub={`${victim.space_name} · ${dateShort(victim.start)}, ${range(victim.start, victim.end)} · ${victim.email ?? `user ${victim.user_id}`}`}
          onClose={() => setVictim(null)}
          footer={
            <>
              <button className="btn secondary" onClick={() => setVictim(null)}>Keep</button>
              <button className="btn danger" onClick={cancel} disabled={busy}>{busy ? <Spinner /> : 'Cancel booking'}</button>
            </>
          }
        >
          <div className="field">
            <label htmlFor="reason">Reason (shown in the audit log)</label>
            <input id="reason" className="input" maxLength={200} placeholder="e.g. Room closed for maintenance" value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
        </Modal>
      )}
    </Content>
  );
}

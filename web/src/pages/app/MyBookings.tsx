import { CalendarClock, CalendarPlus, CalendarX2, MapPin, MoveRight, Search, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { SlotGrid, SlotLegend, nextSelection, type Selection } from '../../components/SlotPicker';
import { useToast } from '../../components/Toast';
import { Empty, ErrorState, KindIcon, Modal, PageHead, Spinner, StatusBadge } from '../../components/ui';
import { api, ApiError, download } from '../../lib/api';
import { addDays, dateShort, dayKey, dayNum, duration, keyLabel, minutes, monthShort, range, relative } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { MyBooking, Schedule } from '../../lib/types';

type Scope = 'upcoming' | 'past' | 'cancelled';

export default function MyBookings() {
  useTitle('My bookings');
  const toast = useToast();
  const [scope, setScope] = useState<Scope>('upcoming');
  const [q, setQ] = useState('');
  const list = useLoad(() => api<MyBooking[]>(`/api/v1/me/bookings?scope=${scope}`), [scope]);
  const [moving, setMoving] = useState<MyBooking | null>(null);
  const [cancelling, setCancelling] = useState<MyBooking | null>(null);
  const [busy, setBusy] = useState(false);

  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const rows = (list.data ?? []).filter((b) => !needle || `${b.title ?? ''} ${b.space_name} ${b.location}`.toLowerCase().includes(needle));
    const out = new Map<string, MyBooking[]>();
    for (const b of rows) {
      const k = dayKey(b.start);
      out.set(k, [...(out.get(k) ?? []), b]);
    }
    return [...out.entries()];
  }, [list.data, q]);

  const cancel = async () => {
    if (!cancelling) return;
    setBusy(true);
    try {
      const path = cancelling.status === 'held' ? `/api/v1/holds/${cancelling.id}` : `/api/v1/bookings/${cancelling.id}/cancel`;
      await api(path, { method: cancelling.status === 'held' ? 'DELETE' : 'POST' });
      toast('ok', 'Booking cancelled', `${cancelling.space_name} is free for others again.`);
      setCancelling(null);
      list.reload();
    } catch (e) {
      toast('bad', 'Could not cancel', (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Content>
      <PageHead
        title="My bookings"
        sub="Reschedule moves a booking in one atomic step: if the new time is taken, nothing changes."
        actions={<Link to="/app/spaces" className="btn primary"><CalendarClock size={16} /> New booking</Link>}
      />
      <div className="row between wrap" style={{ marginBottom: 16 }}>
        <div className="tabs" style={{ borderBottom: 0 }}>
          {(['upcoming', 'past', 'cancelled'] as Scope[]).map((s) => (
            <button key={s} className={scope === s ? 'on' : ''} onClick={() => setScope(s)}>
              {s[0].toUpperCase() + s.slice(1)}
              {scope === s && list.data && <span className="count">{list.data.length}</span>}
            </button>
          ))}
        </div>
        <div className="search" style={{ width: 280 }}>
          <Search size={16} />
          <input className="input" placeholder="Filter by title or space" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter bookings" />
        </div>
      </div>
      {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
      {!list.data && !list.error && <div className="skeleton" style={{ height: 260 }} />}
      {list.data && groups.length === 0 && (
        <div className="card">
          <Empty icon={scope === 'cancelled' ? CalendarX2 : CalendarClock} title={scope === 'upcoming' ? 'Nothing coming up' : scope === 'past' ? 'No past bookings yet' : 'Nothing cancelled'}>
            {scope === 'upcoming' && <Link to="/app/spaces">Find a space to book</Link>}
          </Empty>
        </div>
      )}
      <div className="stack lg">
        {groups.map(([day, rows]) => (
          <div key={day}>
            <div className="upper" style={{ margin: '0 0 8px 4px' }}>{keyLabel(day, { weekday: 'long', day: 'numeric', month: 'long' })}</div>
            <div className="card">
              {rows.map((b) => (
                <div className="booking-row" key={b.id}>
                  <div className={`date-tile${scope !== 'upcoming' ? ' mute' : ''}`}>
                    <small>{monthShort(b.start)}</small>
                    <b>{dayNum(b.start)}</b>
                  </div>
                  <KindIcon kind={b.space_kind} size={38} />
                  <div className="grow">
                    <div className="row wrap" style={{ gap: 8 }}>
                      <b>{b.title || b.space_name}</b>
                      <StatusBadge status={b.status} />
                      {b.status === 'held' && b.expires_at && <span className="badge warn">expires {relative(b.expires_at)}</span>}
                    </div>
                    <div className="small muted row wrap" style={{ gap: 10, marginTop: 2 }}>
                      <span>{range(b.start, b.end)} · {duration(minutes(b.start, b.end))}</span>
                      <span className="row" style={{ gap: 4 }}><MapPin size={12} /> {b.space_name}{b.location ? `, ${b.location}` : ''}</span>
                    </div>
                  </div>
                  <div className="row">
                    {b.status === 'confirmed' && (
                      <button className="btn ghost sm" title="Add to calendar" onClick={() => download(`/api/v1/bookings/${b.id}/calendar.ics`, `slotguard-${b.id}.ics`)}>
                        <CalendarPlus size={15} /> <span className="hide-sm">.ics</span>
                      </button>
                    )}
                    {scope === 'upcoming' && b.status === 'confirmed' && (
                      <button className="btn secondary sm" onClick={() => setMoving(b)}>
                        <MoveRight size={15} /> Reschedule
                      </button>
                    )}
                    {scope === 'upcoming' && (
                      <button className="btn soft-danger sm" onClick={() => setCancelling(b)} aria-label="Cancel booking">
                        <Trash2 size={15} />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {moving && (
        <RescheduleModal
          booking={moving}
          onClose={() => setMoving(null)}
          onDone={() => {
            setMoving(null);
            list.reload();
          }}
        />
      )}
      {cancelling && (
        <Modal
          title="Cancel this booking?"
          sub={`${cancelling.title || cancelling.space_name} · ${dateShort(cancelling.start)}, ${range(cancelling.start, cancelling.end)}`}
          onClose={() => setCancelling(null)}
          footer={
            <>
              <button className="btn secondary" onClick={() => setCancelling(null)}>Keep it</button>
              <button className="btn danger" onClick={cancel} disabled={busy}>{busy ? <Spinner /> : 'Cancel booking'}</button>
            </>
          }
        >
          <p className="muted">The slot is released immediately and a <code>booking.cancelled</code> event goes through the outbox. Cancelling twice is harmless.</p>
        </Modal>
      )}
    </Content>
  );
}

function RescheduleModal({ booking, onClose, onDone }: { booking: MyBooking; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [day, setDay] = useState(dayKey(booking.start));
  const [sel, setSel] = useState<Selection>(null);
  const [err, setErr] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const sched = useLoad(() => api<Schedule>(`/api/v1/spaces/${booking.resource_id}/schedule?date=${day}`), [day]);
  // your own current booking does not block its own move
  const slots = (sched.data?.slots ?? []).map((s) => (s.booking_id === booking.id ? { ...s, state: 'free' as const } : s));
  const space = sched.data?.space;
  const today = dayKey();

  const submit = async () => {
    if (!sel) return;
    setBusy(true);
    setErr(null);
    try {
      await api(`/api/v1/bookings/${booking.id}/reschedule`, { body: { start: slots[sel.from].start, end: slots[sel.to].end } });
      toast('ok', 'Booking moved', `${booking.space_name}: ${range(slots[sel.from].start, slots[sel.to].end)}`);
      onDone();
    } catch (e) {
      setErr(e as ApiError);
      sched.reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      wide
      title={`Reschedule · ${booking.title || booking.space_name}`}
      sub={`Currently ${dateShort(booking.start)}, ${range(booking.start, booking.end)}. Pick the new time below.`}
      onClose={onClose}
      footer={
        <>
          <span className="grow small muted">{sel ? `New time: ${range(slots[sel.from].start, slots[sel.to].end)}` : 'Select one or more consecutive slots'}</span>
          <button className="btn secondary" onClick={onClose}>Close</button>
          <button className="btn primary" onClick={submit} disabled={!sel || busy}>{busy ? <Spinner /> : 'Move booking'}</button>
        </>
      }
    >
      <div className="stack">
        <div className="day-strip">
          {Array.from({ length: 14 }, (_, i) => addDays(today, i)).map((k) => (
            <button key={k} className={`day${k === day ? ' on' : ''}`} onClick={() => { setDay(k); setSel(null); }}>
              <small>{keyLabel(k, { weekday: 'short' })}</small>
              <b>{keyLabel(k, { day: 'numeric' })}</b>
            </button>
          ))}
        </div>
        {err && (
          <div className="callout bad small">
            {err.status === 409 ? 'That time was taken in the meantime. Your booking was not changed.' : err.message}
          </div>
        )}
        {sched.loading && !sched.data ? <div className="center-pad"><Spinner lg /></div> : (
          <SlotGrid slots={slots} sel={sel} onPick={(i) => space && setSel(nextSelection(slots, sel, i, space.slot_minutes, space.max_minutes))} />
        )}
        <SlotLegend />
      </div>
    </Modal>
  );
}

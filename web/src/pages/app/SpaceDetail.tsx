import {
  ArrowLeft,
  CalendarCheck,
  CalendarPlus,
  CheckCircle2,
  Clock,
  Cpu,
  MapPin,
  Repeat,
  RotateCcw,
  ShieldCheck,
  Timer,
  Users,
  XCircle,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { SlotGrid, SlotLegend, nextSelection, type Selection } from '../../components/SlotPicker';
import { useToast } from '../../components/Toast';
import { ErrorState, KindIcon, KIND_STYLE, Loading, Spinner } from '../../components/ui';
import { Ring } from '../../components/charts';
import { api, ApiError, download, newIdemKey, request, type Meta } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { addDays, countdown, dateLong, dayKey, duration, hours, keyLabel, pretty, range } from '../../lib/format';
import { useLoad, useNow, useTitle } from '../../lib/hooks';
import type { Booking, HoldStatus, Schedule } from '../../lib/types';

type Hood = Meta & { action: string; bookingId?: number; retries?: number | null; body?: unknown };
type Phase =
  | { kind: 'idle' }
  | { kind: 'hold'; hold: Booking; deadline: number; ttl: number; hood: Hood }
  | { kind: 'done'; bookings: Booking[]; hood: Hood; title: string }
  | { kind: 'error'; err: ApiError };

export default function SpaceDetail() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const today = dayKey();
  const day = params.get('date') ?? today;
  const { meta } = useAuth();
  const toast = useToast();
  const sched = useLoad(() => api<Schedule>(`/api/v1/spaces/${id}/schedule?date=${day}`), [id, day], { pollMs: 15000 });
  const [sel, setSel] = useState<Selection>(null);
  const [title, setTitle] = useState('');
  const [weeks, setWeeks] = useState(1);
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' });
  const [busy, setBusy] = useState<string | null>(null);
  useTitle(sched.data?.space.name ?? 'Space');

  useEffect(() => setSel(null), [day, id]);

  const space = sched.data?.space;
  const slots = sched.data?.slots ?? [];
  const chosen = sel ? { start: slots[sel.from]?.start, end: slots[sel.to]?.end } : null;
  const mins = chosen?.start && chosen.end ? (new Date(chosen.end).getTime() - new Date(chosen.start).getTime()) / 60000 : 0;
  const days = useMemo(() => Array.from({ length: 14 }, (_, i) => addDays(today, i)), [today]);

  const pick = (i: number) => {
    if (!space) return;
    if (phase.kind === 'done' || phase.kind === 'error') setPhase({ kind: 'idle' });
    setSel(nextSelection(slots, sel, i, space.slot_minutes, space.max_minutes));
  };

  const fail = (e: unknown) => {
    const err = e instanceof ApiError ? e : new ApiError(0, 'NETWORK', (e as Error).message);
    setPhase({ kind: 'error', err });
    if (err.status === 409) sched.reload();
  };

  const book = async () => {
    if (!chosen?.start || !chosen.end || !space) return;
    setBusy('book');
    const key = newIdemKey('book');
    try {
      if (weeks > 1) {
        const items = Array.from({ length: weeks }, (_, w) => ({
          resource_id: space.id,
          start: new Date(new Date(chosen.start!).getTime() + w * 7 * 86400000).toISOString(),
          end: new Date(new Date(chosen.end!).getTime() + w * 7 * 86400000).toISOString(),
        }));
        const body = { items, title: title || undefined };
        const { data, meta: m } = await request<Booking[]>('/api/v1/bookings/batch', { body, idem: key });
        setPhase({ kind: 'done', bookings: data, title, hood: { ...m, action: `POST /bookings/batch · ${weeks} weeks, all-or-nothing`, body } });
      } else {
        const body = { resource_id: space.id, start: chosen.start, end: chosen.end, title: title || undefined };
        const { data, meta: m } = await request<Booking>('/api/v1/bookings', { body, idem: key });
        setPhase({ kind: 'done', bookings: [data], title, hood: { ...m, action: 'POST /bookings', bookingId: data.id, retries: data.retries, body } });
      }
      toast('ok', 'Booked', `${space.name}, ${range(chosen.start, chosen.end)}`);
      setSel(null);
      sched.reload();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  };

  const hold = async () => {
    if (!chosen?.start || !chosen.end || !space) return;
    setBusy('hold');
    try {
      const body = { resource_id: space.id, start: chosen.start, end: chosen.end, title: title || undefined };
      const { data, meta: m } = await request<Booking>('/api/v1/holds', { body, idem: newIdemKey('hold') });
      const st = await api<HoldStatus>(`/api/v1/holds/${data.id}`);
      setPhase({ kind: 'hold', hold: data, deadline: Date.now() + st.seconds_left * 1000, ttl: meta?.hold_ttl_s ?? st.seconds_left, hood: { ...m, action: `POST /holds · countdown from ${st.source}`, bookingId: data.id, body } });
      setSel(null);
      sched.reload();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  };

  const confirm = async () => {
    if (phase.kind !== 'hold') return;
    setBusy('confirm');
    try {
      const { data, meta: m } = await request<Booking>(`/api/v1/holds/${phase.hold.id}/confirm`, { method: 'POST' });
      setPhase({ kind: 'done', bookings: [data], title, hood: { ...m, action: 'POST /holds/{id}/confirm · conditional UPDATE', bookingId: data.id } });
      toast('ok', 'Hold confirmed', 'Your booking is locked in.');
      sched.reload();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  };

  const release = async () => {
    if (phase.kind !== 'hold') return;
    setBusy('release');
    try {
      await api(`/api/v1/holds/${phase.hold.id}`, { method: 'DELETE' });
      setPhase({ kind: 'idle' });
      toast('info', 'Hold released', 'The slot is free for others again.');
      sched.reload();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  };

  const replay = async () => {
    if (phase.kind !== 'done' || !phase.hood.idemKey || !phase.hood.body) return;
    setBusy('replay');
    try {
      const path = phase.bookings.length > 1 ? '/api/v1/bookings/batch' : '/api/v1/bookings';
      const { data, meta: m } = await request<Booking | Booking[]>(path, { body: phase.hood.body, idem: phase.hood.idemKey });
      const ids = (Array.isArray(data) ? data : [data]).map((b) => b.id);
      toast('info', m.replayed || m.status === 201 ? `Replayed: still booking #${ids.join(', #')}` : 'Replayed', `HTTP ${m.status}${m.replayed ? ' · Idempotent-Replayed: true' : ''}. No second booking was created.`);
      setPhase({ ...phase, hood: { ...phase.hood, ...m, action: `${phase.hood.action} (replayed with the same key)` } });
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  };

  if (sched.error && !sched.data)
    return (
      <Content>
        <ErrorState error={sched.error} onRetry={sched.reload} />
      </Content>
    );
  if (!space) return <Loading />;
  const style = KIND_STYLE[space.kind];
  const frozen = meta?.bookings_frozen;

  return (
    <>
      <div className="topbar">
        <Link to="/app/spaces" className="btn ghost sm">
          <ArrowLeft size={16} /> All spaces
        </Link>
      </div>
      <Content>
        <div className="row top wrap" style={{ gap: 18, marginBottom: 22 }}>
          <KindIcon kind={space.kind} size={58} />
          <div className="grow">
            <div className="row wrap">
              <h1>{space.name}</h1>
              <span className="badge" style={{ background: style?.bg, color: style?.fg }}>{style?.label ?? space.kind}</span>
              {!space.is_active && <span className="badge bad">Not bookable</span>}
            </div>
            <div className="row wrap muted small" style={{ marginTop: 8, gap: 16 }}>
              <span className="row" style={{ gap: 5 }}><MapPin size={14} /> {space.location || 'On site'}</span>
              <span className="row" style={{ gap: 5 }}><Users size={14} /> {space.capacity} {space.capacity === 1 ? 'person' : 'people'}</span>
              <span className="row" style={{ gap: 5 }}><Clock size={14} /> {hours(space)}</span>
              <span className="row" style={{ gap: 5 }}><Timer size={14} /> {space.max_minutes ? `up to ${duration(space.max_minutes)}` : 'no length limit'} · {space.slot_minutes}-min slots</span>
            </div>
            {space.description && <p className="muted" style={{ marginTop: 10, maxWidth: 760 }}>{space.description}</p>}
            {space.features.length > 0 && (
              <div className="row wrap" style={{ marginTop: 10, gap: 6 }}>
                {space.features.map((f) => <span key={f} className="tag">{pretty(f)}</span>)}
              </div>
            )}
          </div>
        </div>

        <div className="grid detail-grid">
          <div className="card">
            <div className="card-head">
              <h3><CalendarCheck size={18} /> {dateLong(`${day}T12:00:00Z`)}</h3>
              <div className="row">
                {sched.loading && <Spinner />}
                <input type="date" className="input sm" style={{ width: 150 }} value={day} min={today} onChange={(e) => e.target.value && setParams({ date: e.target.value })} aria-label="Pick a date" />
              </div>
            </div>
            <div className="card-body stack lg">
              <div className="day-strip">
                {days.map((k) => (
                  <button key={k} className={`day${k === day ? ' on' : ''}${k === today ? ' today' : ''}`} onClick={() => setParams({ date: k })}>
                    <small>{k === today ? 'Today' : keyLabel(k, { weekday: 'short' })}</small>
                    <b>{keyLabel(k, { day: 'numeric' })}</b>
                    <small>{keyLabel(k, { month: 'short' })}</small>
                  </button>
                ))}
              </div>
              <SlotGrid slots={slots} sel={sel} onPick={pick} disabled={!space.is_active || frozen} />
              <div className="row between wrap">
                <SlotLegend />
                <span className="tiny faint">Times in {sched.data?.timezone}. Refreshes every 15 s.</span>
              </div>
            </div>
          </div>

          <aside style={{ position: 'sticky', top: 84 }} className="stack">
            <Panel
              phase={phase}
              chosen={chosen}
              mins={mins}
              title={title}
              setTitle={setTitle}
              weeks={weeks}
              setWeeks={setWeeks}
              busy={busy}
              frozen={!!frozen}
              onBook={book}
              onHold={hold}
              onConfirm={confirm}
              onRelease={release}
              onReplay={replay}
              onReset={() => setPhase({ kind: 'idle' })}
              spaceName={space.name}
              holdTtl={meta?.hold_ttl_s ?? 300}
            />
            <div className="card pad small muted">
              <div className="row" style={{ marginBottom: 6 }}>
                <ShieldCheck size={16} color="var(--ok)" /> <b style={{ color: 'var(--text)' }}>Why you can't be double-booked</b>
              </div>
              Every booking carries an idempotency key, and PostgreSQL refuses any overlapping range for this space. If two people click
              the same slot in the same millisecond, exactly one gets it and the other sees "just taken".
            </div>
          </aside>
        </div>
      </Content>
    </>
  );
}

function Panel(p: {
  phase: Phase;
  chosen: { start?: string; end?: string } | null;
  mins: number;
  title: string;
  setTitle: (v: string) => void;
  weeks: number;
  setWeeks: (v: number) => void;
  busy: string | null;
  frozen: boolean;
  onBook: () => void;
  onHold: () => void;
  onConfirm: () => void;
  onRelease: () => void;
  onReplay: () => void;
  onReset: () => void;
  spaceName: string;
  holdTtl: number;
}) {
  const now = useNow(250);
  const { phase } = p;

  if (phase.kind === 'hold') {
    const left = Math.max(0, (phase.deadline - now) / 1000);
    const expired = left <= 0;
    return (
      <div className="card pad stack">
        <div className="row">
          <Ring pct={left / Math.max(1, phase.ttl)} size={64} color={left < 30 ? '#d92d4b' : '#c27a00'}>
            <Timer size={18} />
          </Ring>
          <div>
            <div className="upper">Slot on hold</div>
            <div className="countdown" style={{ fontSize: 28 }}>{countdown(left)}</div>
          </div>
        </div>
        <div className="kv">
          <dt>Space</dt><dd>{p.spaceName}</dd>
          <dt>When</dt><dd>{dateLong(phase.hold.start)}<br />{range(phase.hold.start, phase.hold.end)}</dd>
        </div>
        {expired ? (
          <div className="callout warn small">The hold expired and the slot was released. Pick it again if it is still free.</div>
        ) : (
          <p className="small muted">The slot is reserved for you and nobody else can take it. Confirm before the timer runs out, or it is released automatically.</p>
        )}
        <div className="row">
          <button className="btn primary grow" onClick={p.onConfirm} disabled={!!p.busy || expired}>
            {p.busy === 'confirm' ? <Spinner /> : <CheckCircle2 size={16} />} Confirm booking
          </button>
          <button className="btn secondary" onClick={expired ? p.onReset : p.onRelease} disabled={!!p.busy}>
            {expired ? 'Close' : 'Release'}
          </button>
        </div>
        <Hood hood={phase.hood} />
      </div>
    );
  }

  if (phase.kind === 'done') {
    const b = phase.bookings[0];
    return (
      <div className="card pad stack">
        <div className="row">
          <div className="stat-icon ok" style={{ width: 42, height: 42 }}>
            <CheckCircle2 size={22} />
          </div>
          <div>
            <h3>{phase.bookings.length > 1 ? `${phase.bookings.length} bookings confirmed` : 'Booking confirmed'}</h3>
            <div className="small muted">{phase.title || p.spaceName}</div>
          </div>
        </div>
        <div className="kv">
          <dt>When</dt>
          <dd>
            {dateLong(b.start)}
            <br />
            {range(b.start, b.end)}
            {phase.bookings.length > 1 && <> · weekly ×{phase.bookings.length}</>}
          </dd>
          <dt>Booking</dt>
          <dd className="mono">#{phase.bookings.map((x) => x.id).join(', #')}</dd>
        </div>
        <div className="row wrap">
          <button className="btn secondary sm" onClick={() => download(`/api/v1/bookings/${b.id}/calendar.ics`, `slotguard-${b.id}.ics`)}>
            <CalendarPlus size={14} /> Add to calendar
          </button>
          <Link className="btn secondary sm" to="/app/bookings">My bookings</Link>
          <button className="btn ghost sm" onClick={p.onReset}>Book another</button>
        </div>
        <Hood hood={phase.hood} onReplay={p.onReplay} replaying={p.busy === 'replay'} open />
      </div>
    );
  }

  const has = !!(p.chosen?.start && p.chosen.end);
  return (
    <div className="card pad stack">
      <h3>Your booking</h3>
      {phase.kind === 'error' && <ErrorCallout err={phase.err} />}
      {has ? (
        <div className="callout" style={{ alignItems: 'center' }}>
          <Clock size={18} />
          <div>
            <b>{range(p.chosen!.start!, p.chosen!.end!)}</b>
            <div className="small">{dateLong(p.chosen!.start!)} · {duration(p.mins)}</div>
          </div>
        </div>
      ) : (
        <p className="small muted">Click a free slot to start, then click a later slot to extend the range.</p>
      )}
      <div className="field">
        <label htmlFor="title">Title (optional)</label>
        <input id="title" className="input" maxLength={120} placeholder="e.g. Sprint planning" value={p.title} onChange={(e) => p.setTitle(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="weeks">
          <Repeat size={13} style={{ verticalAlign: -2 }} /> Repeat
        </label>
        <select id="weeks" className="select input" value={p.weeks} onChange={(e) => p.setWeeks(+e.target.value)}>
          <option value={1}>Does not repeat</option>
          {[2, 3, 4, 6, 8, 10].map((w) => <option key={w} value={w}>Weekly, {w} weeks (all or nothing)</option>)}
        </select>
      </div>
      <button className="btn primary block lg" onClick={p.onBook} disabled={!has || !!p.busy || p.frozen}>
        {p.busy === 'book' ? <Spinner /> : <CheckCircle2 size={18} />} {p.weeks > 1 ? `Book ${p.weeks} weeks` : 'Book now'}
      </button>
      <button className="btn secondary block" onClick={p.onHold} disabled={!has || !!p.busy || p.frozen || p.weeks > 1}>
        {p.busy === 'hold' ? <Spinner /> : <Timer size={16} />} Hold for {countdown(p.holdTtl)} while I decide
      </button>
      {p.frozen && <div className="tiny faint">Bookings are paused by an administrator.</div>}
    </div>
  );
}

function ErrorCallout({ err }: { err: ApiError }) {
  if (err.status === 409) {
    const caught = err.details?.caught_by === 'database';
    return (
      <div className="callout bad">
        <XCircle size={18} />
        <div className="small">
          <b>Just taken by someone else.</b> Pick another time; the grid has been refreshed.
          <div className="tiny" style={{ marginTop: 4 }}>
            {caught
              ? 'Caught by the database: the exclusion constraint rejected the overlapping range (SQLSTATE 23P01).'
              : err.details?.strategy
                ? `Caught by the ${String(err.details.strategy)} strategy before the database had to step in.`
                : 'The slot overlaps an existing booking.'}
          </div>
        </div>
      </div>
    );
  }
  const tips: Record<string, string> = {
    VALIDATION_FAILED: 'This space has booking rules.',
    TOO_BUSY: 'The system is shedding load. Your request was retried with the same idempotency key.',
    UNAVAILABLE: 'Bookings are paused for maintenance.',
    HOLD_EXPIRED: 'The hold ran out before confirmation.',
  };
  return (
    <div className="callout warn">
      <XCircle size={18} />
      <div className="small">
        <b>{err.message}</b>
        {tips[err.code] && <div className="tiny" style={{ marginTop: 3 }}>{tips[err.code]}</div>}
      </div>
    </div>
  );
}

function Hood({ hood, onReplay, replaying, open }: { hood: Hood; onReplay?: () => void; replaying?: boolean; open?: boolean }) {
  return (
    <details className="under-hood" open={open}>
      <summary>
        <Cpu size={14} /> Under the hood
      </summary>
      <dl className="kv small" style={{ marginTop: 10 }}>
        <dt>Request</dt><dd className="mono">{hood.action}</dd>
        <dt>Response</dt><dd>HTTP {hood.status} in {hood.ms} ms{hood.attempts > 1 ? ` · ${hood.attempts} attempts` : ''}</dd>
        {hood.strategy && (<><dt>Strategy</dt><dd>{pretty(hood.strategy)} <span className="faint">on {hood.table}</span></dd></>)}
        {hood.retries ? (<><dt>Retries</dt><dd>{hood.retries} (inside the strategy)</dd></>) : null}
        {hood.idemKey && (<><dt>Idempotency</dt><dd className="mono tiny">{hood.idemKey}</dd></>)}
        {hood.replayed && (<><dt>Replayed</dt><dd>yes · original booking returned</dd></>)}
        {hood.requestId && (<><dt>Request id</dt><dd className="mono tiny">{hood.requestId}</dd></>)}
      </dl>
      {onReplay && hood.idemKey && (
        <button className="btn secondary sm" style={{ marginTop: 10 }} onClick={onReplay} disabled={replaying}>
          {replaying ? <Spinner /> : <RotateCcw size={14} />} Send it again (same key)
        </button>
      )}
    </details>
  );
}


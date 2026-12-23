import {
  ArrowRight,
  BarChart3,
  BellRing,
  CalendarClock,
  CalendarPlus,
  Check,
  CheckCircle2,
  Database,
  Fingerprint,
  Gauge,
  GitBranch,
  Layers,
  Lock,
  Play,
  Repeat,
  Send,
  ShieldCheck,
  Timer,
  Users,
  Wrench,
  XCircle,
  Zap,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useToast } from '../components/Toast';
import { KindIcon, Logo, Spinner } from '../components/ui';
import { api, ApiError } from '../lib/api';
import { useAuth } from '../lib/auth';
import { n } from '../lib/format';
import { useLoad, useTitle } from '../lib/hooks';
import type { Benchmarks, PublicStats, RaceResult } from '../lib/types';

const GITHUB = 'https://github.com/Sagnik120/SlotGuard';

export default function Landing() {
  useTitle('Double-booking-proof reservations');
  const { user, demo } = useAuth();
  const nav = useNavigate();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const stats = useLoad(() => api<PublicStats>('/api/v1/public/stats'));
  const bench = useLoad(() => api<Benchmarks>('/api/v1/public/benchmarks'));

  const enter = async (role: 'member' | 'admin') => {
    if (user && (role === 'member' || user.role === 'admin')) return nav(role === 'admin' ? '/admin' : '/app');
    setBusy(role);
    try {
      await demo(role);
      nav(role === 'admin' ? '/admin' : '/app');
    } catch (e) {
      toast('bad', 'Could not open the demo', (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="landing">
      <header className="l-nav">
        <div className="l-nav-inner">
          <Link to="/" className="brand" style={{ color: '#fff' }}>
            <Logo /> SlotGuard
          </Link>
          <nav className="row hide-sm" style={{ gap: 24 }}>
            <a className="link" href="#problem">The problem</a>
            <a className="link" href="#how">How it works</a>
            <a className="link" href="#race">Live race</a>
            <a className="link" href="#strategies">Strategies</a>
            <a className="link" href="#features">Features</a>
          </nav>
          <div className="row" style={{ marginLeft: 'auto' }}>
            {user ? (
              <Link to={user.role === 'admin' ? '/admin' : '/app'} className="btn white sm">
                Open app <ArrowRight size={14} />
              </Link>
            ) : (
              <>
                <Link to="/login" className="btn glass sm">
                  Sign in
                </Link>
                <button className="btn white sm" onClick={() => enter('member')} disabled={!!busy}>
                  {busy === 'member' ? <Spinner /> : <Play size={14} />} Try the demo
                </button>
              </>
            )}
          </div>
        </div>
      </header>

      {/* ------------------------------------------------------------------ hero */}
      <section className="hero">
        <div className="l-wrap hero-inner">
          <div>
            <div className="eyebrow">
              <ShieldCheck size={15} /> 0 double-bookings under 1,000 simultaneous requests
            </div>
            <h1>
              Book shared spaces.
              <br />
              <em>Never double-book.</em>
            </h1>
            <p className="lead">
              SlotGuard is a reservation platform for meeting rooms, desks, GPU nodes and lab benches. Underneath it is a
              concurrency-safe booking engine built on PostgreSQL. It is raced, benchmarked and audited, so two people can never
              walk into the same room at 10:00.
            </p>
            <div className="hero-cta">
              <button className="btn primary lg" onClick={() => enter('member')} disabled={!!busy}>
                {busy === 'member' ? <Spinner /> : <CalendarPlus size={18} />} Book as a demo member
              </button>
              <button className="btn glass lg" onClick={() => enter('admin')} disabled={!!busy}>
                {busy === 'admin' ? <Spinner /> : <Gauge size={18} />} Open the admin console
              </button>
            </div>
            <div className="hero-proof">
              <span><Check size={15} /> Six concurrency strategies, measured head-to-head</span>
              <span><Check size={15} /> Exclusion-constraint backstop</span>
              <span><Check size={15} /> Idempotent writes, outbox events</span>
            </div>
          </div>
          <HeroPreview />
        </div>
      </section>

      <div className="stats-band">
        <div className="l-wrap">
          <BandStat v={stats.data ? n(stats.data.bookings) : '…'} k="confirmed bookings" />
          <BandStat v={stats.data ? n(stats.data.spaces) : '…'} k="bookable spaces" />
          <BandStat v={stats.data ? n(stats.data.conflicts_prevented) : '…'} k="double-bookings prevented" />
          <BandStat
            v={
              <span style={{ color: '#6ee7b7' }}>
                {stats.data ? stats.data.double_bookings : '…'}
              </span>
            }
            k="overlapping bookings (live SQL audit)"
          />
        </div>
      </div>

      {/* --------------------------------------------------------------- problem */}
      <section className="section" id="problem">
        <div className="l-wrap grid g2" style={{ gap: 56, alignItems: 'center' }}>
          <div className="section-head" style={{ marginBottom: 0 }}>
            <div className="kicker">The problem</div>
            <h2>Two clicks, one millisecond apart, one room.</h2>
            <p>
              The obvious code reads "is 10:00 free?" and then writes the booking. Under real traffic two requests both read
              "free" before either one writes, and both succeed. The bug never appears in a demo with one user. It does appear at
              9:00 on Monday, when everyone books at once.
            </p>
            <p>
              SlotGuard makes the database itself refuse overlapping time ranges, then measures six ways of handling the race,
              so the guarantee does not depend on application code being perfect.
            </p>
          </div>
          <div className="card pad-lg">
            <div className="upper" style={{ marginBottom: 14 }}>check-then-insert, READ COMMITTED</div>
            <div className="timeline">
              <span />
              <b className="small">Asha</b>
              <b className="small">Rahul</b>
              <span className="t">t+0 ms</span>
              <span className="a">SELECT … 10:00 → free</span>
              <span />
              <span className="t">t+1 ms</span>
              <span />
              <span className="b">SELECT … 10:00 → free</span>
              <span className="t">t+3 ms</span>
              <span className="a">INSERT booking ✓</span>
              <span />
              <span className="t">t+4 ms</span>
              <span />
              <span className="b bad">INSERT booking ✓ (double-booked)</span>
              <span className="t">with SG</span>
              <span className="a ok">INSERT ✓ wins</span>
              <span className="b ok">23P01 → 409 “just taken”</span>
            </div>
            <div className="code-block" style={{ marginTop: 18 }}>
              <span className="k">CONSTRAINT</span> no_overlap <span className="k">EXCLUDE USING</span> gist{'\n'}
              {'  '}(resource_id <span className="k">WITH</span> =, during <span className="k">WITH</span> &&){'\n'}
              {'  '}<span className="k">WHERE</span> (status <span className="k">IN</span> (<span className="s">'held'</span>, <span className="s">'confirmed'</span>))
            </div>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------------ pipeline */}
      <section className="section dark" id="how">
        <div className="l-wrap">
          <div className="section-head center">
            <div className="kicker">How a booking travels</div>
            <h2>Seven layers between a click and a confirmed slot</h2>
            <p>Each layer has one job. Only the database decides overlaps. The rest keep the system fast, fair and honest when things fail.</p>
          </div>
          <div className="flow">
            <Flow icon={Users} title="Admission" text="Redis token bucket and an optional FIFO waiting room absorb registration spikes." />
            <Flow icon={Fingerprint} title="Auth & rules" text="JWT identity. Opening hours, max length and no past bookings are checked before any lock." />
            <Flow icon={Repeat} title="Idempotency key" text="A retried request replays the original result instead of booking twice." />
            <Flow icon={GitBranch} title="Strategy" text="Locks, CAS, SSI or a single INSERT. The admin picks one at runtime." />
            <Flow icon={Database} title="Exclusion constraint" text="GiST EXCLUDE on tstzrange: the final, unconditional arbiter." keyStep />
            <Flow icon={Send} title="Transactional outbox" text="The event commits in the same transaction as the booking, so there is no dual-write gap." />
            <Flow icon={BellRing} title="Idempotent consumer" text="At-least-once delivery, deduplicated: each notification is sent exactly once." />
          </div>
        </div>
      </section>

      <RaceDemo />

      <StrategyTable bench={bench.data} />

      {/* ------------------------------------------------------------- features */}
      <section className="section alt" id="features">
        <div className="l-wrap">
          <div className="section-head">
            <div className="kicker">The product</div>
            <h2>Everything a booking app needs, on top of a core you can trust</h2>
          </div>
          <div className="grid g3">
            <Feature icon={CalendarClock} title="Live day schedules" text="Slot grids in the site timezone. Your own bookings are highlighted, and other people's stay anonymous." />
            <Feature icon={Timer} title="Holds with a countdown" text="Reserve a slot for a few minutes while you decide. A SKIP LOCKED sweeper releases it if you walk away." />
            <Feature icon={Repeat} title="Recurring bookings" text="Weekly series are booked all-or-nothing in one transaction, with deadlock-free lock ordering." />
            <Feature icon={Layers} title="Atomic reschedule" text="A single UPDATE moves the booking. If the new time is taken, nothing changes." />
            <Feature icon={CalendarPlus} title="Calendar export" text="Download any booking as an .ics file for Google Calendar, Outlook or Apple Calendar." />
            <Feature icon={BellRing} title="Traceable notifications" text="Every event shows its path: committed, then published, then delivered." />
            <Feature icon={Gauge} title="Admin console" text="Switch strategies live, run the race lab, watch p95 latency, and repair conflicts." />
            <Feature icon={Wrench} title="Maintenance & high-demand modes" text="Pause writes without downtime, or switch on the waiting room before a big release." />
            <Feature icon={BarChart3} title="Utilisation analytics" text="Peak-hour heatmaps, utilisation per space, lead times and cancellation rates." />
          </div>
        </div>
      </section>

      <section className="section">
        <div className="l-wrap" style={{ textAlign: 'center' }}>
          <h2 style={{ fontSize: 36, fontWeight: 800, letterSpacing: '-0.03em' }}>See it for yourself</h2>
          <p className="muted" style={{ fontSize: 17, marginTop: 12 }}>
            Book a room as a member, then open the admin console and try to break it.
          </p>
          <div className="row" style={{ justifyContent: 'center', marginTop: 26, gap: 12, flexWrap: 'wrap' }}>
            <button className="btn primary lg" onClick={() => enter('member')} disabled={!!busy}>
              <CalendarPlus size={18} /> Try as member
            </button>
            <button className="btn secondary lg" onClick={() => enter('admin')} disabled={!!busy}>
              <Gauge size={18} /> Try as admin
            </button>
            <a className="btn ghost lg" href={GITHUB} target="_blank" rel="noreferrer">
              <GitBranch size={18} /> Source & design docs
            </a>
          </div>
        </div>
      </section>

      <footer className="footer">
        <div className="l-wrap row between wrap" style={{ gap: 20 }}>
          <div className="brand" style={{ color: '#fff' }}>
            <Logo size={26} /> SlotGuard
          </div>
          <div className="row wrap" style={{ gap: 22 }}>
            <a href="/docs">API reference</a>
            <a href={`${GITHUB}/blob/main/DESIGN.md`} target="_blank" rel="noreferrer">Design doc</a>
            <a href={`${GITHUB}/tree/main/docs/adr`} target="_blank" rel="noreferrer">ADRs</a>
            <a href={`${GITHUB}/tree/main/bench/results`} target="_blank" rel="noreferrer">Benchmarks</a>
            <a href={GITHUB} target="_blank" rel="noreferrer">GitHub</a>
          </div>
          <div>Built by Sagnik Chandra · FastAPI · PostgreSQL 18 · Redis · React</div>
        </div>
      </footer>
    </div>
  );
}

function BandStat({ v, k }: { v: React.ReactNode; k: string }) {
  return (
    <div className="s">
      <div className="v">{v}</div>
      <div className="k">{k}</div>
    </div>
  );
}

function Flow({ icon: I, title, text, keyStep }: { icon: typeof Users; title: string; text: string; keyStep?: boolean }) {
  return (
    <div className={`flow-step${keyStep ? ' key' : ''}`}>
      <div className="dot">
        <I size={22} />
      </div>
      <h4>{title}</h4>
      <p>{text}</p>
    </div>
  );
}

function Feature({ icon: I, title, text }: { icon: typeof Users; title: string; text: string }) {
  return (
    <div className="feature">
      <div className="f-icon">
        <I size={20} />
      </div>
      <h3>{title}</h3>
      <p>{text}</p>
    </div>
  );
}

/** A static rendering of the real booking UI, at the moment a race is lost. */
function HeroPreview() {
  const states = ['past', 'past', 'free', 'booked', 'booked', 'sel', 'free', 'mine', 'mine', 'free', 'held', 'free', 'free', 'booked', 'free', 'free'];
  return (
    <div className="hero-card" aria-hidden="true">
      <div className="row" style={{ marginBottom: 14 }}>
        <KindIcon kind="room" size={40} />
        <div className="grow">
          <b>Everest Boardroom</b>
          <div className="tiny faint">Tower A · Floor 9 · 12 seats · video conf</div>
        </div>
        <span className="badge ok dot">Free now</span>
      </div>
      <div className="day-strip" style={{ marginBottom: 14 }}>
        {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((d, i) => (
          <div key={d} className={`day${i === 1 ? ' on' : ''}`} style={{ width: 54 }}>
            <small>{d}</small>
            <b>{14 + i}</b>
          </div>
        ))}
      </div>
      <div className="slot-grid" style={{ gridTemplateColumns: 'repeat(4, 1fr)' }}>
        {states.map((s, i) => {
          const h = 8 + Math.floor(i / 2);
          const m = i % 2 ? '30' : '00';
          return (
            <div key={i} className={`slot ${s}`}>
              {`${String(h).padStart(2, '0')}:${m}`}
              <small>{s === 'booked' ? 'taken' : s === 'mine' ? 'yours' : s === 'held' ? 'on hold' : s === 'sel' ? 'selected' : s === 'past' ? 'past' : 'free'}</small>
            </div>
          );
        })}
      </div>
      <div className="callout bad" style={{ marginTop: 14, fontSize: 13 }}>
        <XCircle size={18} />
        <div>
          <b>10:30 was just taken by someone else.</b>
          <div className="small">The exclusion constraint rejected the overlap (SQLSTATE 23P01). Pick another time; nothing was charged twice.</div>
        </div>
      </div>
    </div>
  );
}

function RaceDemo() {
  const [contenders, setContenders] = useState(25);
  const [results, setResults] = useState<{ naive?: RaceResult; guarded?: RaceResult }>({});
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const run = async () => {
    setRunning(true);
    setErr(null);
    setResults({});
    try {
      const naive = await api<RaceResult>('/api/v1/lab/race', { body: { strategy: 'naive', contenders, race_window_ms: 40, arena: 'lab' } });
      setResults({ naive });
      const guarded = await api<RaceResult>('/api/v1/lab/race', { body: { strategy: 'naive', contenders, race_window_ms: 40, arena: 'production' } });
      setResults({ naive, guarded });
    } catch (e) {
      setErr(e instanceof ApiError && e.status === 429 ? 'The public race demo is busy. Give it a few seconds.' : (e as Error).message);
    } finally {
      setRunning(false);
    }
  };

  return (
    <section className="section" id="race">
      <div className="l-wrap">
        <div className="section-head">
          <div className="kicker">Live, on this server</div>
          <h2>Race {contenders} people for one slot</h2>
          <p>
            Both panels run the <b>same naive code</b> and fire {contenders} bookings for one slot at the same instant. On the left it runs alone. On
            the right it runs on SlotGuard's guarded table, where the exclusion constraint catches the race. Afterwards a SQL audit
            counts the overlapping bookings.
          </p>
        </div>
        <div className="row wrap" style={{ marginBottom: 20, gap: 16 }}>
          <label className="row small muted">
            Contenders
            <input type="range" min={5} max={60} value={contenders} onChange={(e) => setContenders(+e.target.value)} />
            <b className="num" style={{ width: 24 }}>{contenders}</b>
          </label>
          <button className="btn primary" onClick={run} disabled={running}>
            {running ? <Spinner /> : <Zap size={16} />} {running ? 'Racing…' : 'Start the race'}
          </button>
          {err && <span className="badge bad">{err}</span>}
        </div>
        <div className="race-demo">
          <RacePanel title="Naive code, on its own" sub="bookings_lab · no constraint" r={results.naive} running={running && !results.naive} bad />
          <RacePanel title="Same code, inside SlotGuard" sub="bookings · exclusion constraint backstop" r={results.guarded} running={running && !!results.naive && !results.guarded} />
        </div>
      </div>
    </section>
  );
}

function RacePanel({ title, sub, r, running, bad }: { title: string; sub: string; r?: RaceResult; running: boolean; bad?: boolean }) {
  const doubled = r ? r.created > 1 : false;
  return (
    <div className={`race-panel ${r ? (doubled ? 'bad' : 'ok') : ''}`}>
      <div className="row between">
        <div>
          <h3>{title}</h3>
          <div className="tiny faint mono">{sub}</div>
        </div>
        {r && (doubled ? <span className="badge bad"><XCircle size={13} /> double-booked</span> : <span className="badge ok"><CheckCircle2 size={13} /> invariant held</span>)}
      </div>
      <div className="row" style={{ gap: 28, marginTop: 18 }}>
        <div>
          <div className="big-num" style={{ color: r ? (doubled ? 'var(--bad)' : 'var(--ok)') : 'var(--text-3)' }}>{r ? r.created : '–'}</div>
          <div className="small muted">bookings created for one slot</div>
        </div>
        <div>
          <div className="big-num" style={{ color: 'var(--text)' }}>{r ? r.double_bookings : '–'}</div>
          <div className="small muted">overlapping pairs (audit)</div>
        </div>
      </div>
      <div className="blocks">
        {running && <Spinner />}
        {r &&
          Array.from({ length: r.contenders }, (_, i) => (
            <i key={i} className={i < r.created ? (r.created > 1 ? 'dbl' : 'win') : ''} style={{ animationDelay: `${i * 12}ms` }} title={i < r.created ? 'got the slot' : 'turned away (409)'} />
          ))}
      </div>
      {r && (
        <p className="small muted" style={{ marginTop: 10 }}>
          {doubled
            ? `${r.created} people "won" the same slot in ${Math.round(r.elapsed_ms)} ms.`
            : `1 winner, ${r.conflicts} clean 409s${r.caught_by_db ? `, ${r.caught_by_db} of them caught by the database after the app check said "free"` : ''}.`}
        </p>
      )}
      {!r && !running && <p className="small faint" style={{ marginTop: 10 }}>{bad ? 'Expect more than one winner here.' : 'Expect exactly one winner here.'}</p>}
    </div>
  );
}

const STRATS: { key: string; label: string; how: string }[] = [
  { key: 'constraint', label: 'Exclusion constraint', how: 'one INSERT, GiST EXCLUDE' },
  { key: 'temporal_pk', label: 'PG18 temporal key', how: 'PRIMARY KEY … WITHOUT OVERLAPS' },
  { key: 'pessimistic', label: 'Pessimistic lock', how: 'SELECT … FOR UPDATE' },
  { key: 'optimistic', label: 'Optimistic CAS', how: 'version check + retry' },
  { key: 'serializable', label: 'SERIALIZABLE', how: 'SSI + retry on 40001' },
];

function StrategyTable({ bench }: { bench: Benchmarks | null }) {
  const rows = useMemo(() => {
    const cells = bench?.matrix?.cells ?? {};
    return STRATS.map((s) => ({ ...s, hot: cells[`1:${s.key}`], cool: cells[`1000:${s.key}`] }));
  }, [bench]);
  const naive = bench?.bug_surface?.rows.find((r) => r.slots === 1 && r.rtt_ms === 0);
  const env = bench?.matrix?.env as { host?: string; server_version?: string } | undefined;
  return (
    <section className="section alt" id="strategies">
      <div className="l-wrap">
        <div className="section-head">
          <div className="kicker">Measured, not claimed</div>
          <h2>Six strategies, one invariant, real numbers</h2>
          <p>
            {bench?.matrix ? `${n(bench.matrix.requests)} booking requests from ${bench.matrix.clients} concurrent clients per cell, 3-run median.` : 'Benchmark matrix from bench/results.'}{' '}
            "Hot" sends everyone at one resource; "spread" spreads them over 1,000. The admin console switches the live strategy at runtime.
          </p>
        </div>
        <div className="card table-wrap">
          <table className="table cmp">
            <thead>
              <tr>
                <th>Strategy</th>
                <th>Mechanism</th>
                <th className="right">p95 · hot</th>
                <th className="right">goodput · hot</th>
                <th className="right">p95 · spread</th>
                <th className="right">retries · hot</th>
                <th>Double-bookings</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className={r.key === 'constraint' ? 'hl' : ''}>
                  <td>
                    <b>{r.label}</b> {r.key === 'constraint' && <span className="badge brand">default</span>}
                  </td>
                  <td className="mono small muted">{r.how}</td>
                  <td className="right">{r.hot ? `${n(r.hot.p95_ms, 1)} ms` : '–'}</td>
                  <td className="right">{r.hot ? `${n(r.hot.goodput_rps)} /s` : '–'}</td>
                  <td className="right">{r.cool ? `${n(r.cool.p95_ms, 1)} ms` : '–'}</td>
                  <td className="right">{r.hot ? n(r.hot.retries) : '–'}</td>
                  <td>
                    <span className="badge ok"><Lock size={12} /> 0</span>
                  </td>
                </tr>
              ))}
              <tr>
                <td>
                  <b>Naive</b> <span className="badge">control</span>
                </td>
                <td className="mono small muted">SELECT then INSERT</td>
                <td className="right faint">–</td>
                <td className="right faint">–</td>
                <td className="right faint">–</td>
                <td className="right faint">–</td>
                <td>
                  <span className="badge bad"><XCircle size={12} /> {naive ? `${naive.double_bookings} pairs` : 'yes'}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        {env && (
          <p className="tiny faint" style={{ marginTop: 10 }}>
            Measured on {env.host ?? 'a laptop'} · PostgreSQL {env.server_version ?? '18'} · reproduce with <code>make bench</code>.
          </p>
        )}
      </div>
    </section>
  );
}

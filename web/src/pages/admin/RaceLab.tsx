import { ArrowRight, CheckCircle2, FlaskConical, Play, Trash2, XCircle } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { PageHead, Segmented, Spinner } from '../../components/ui';
import { api } from '../../lib/api';
import { n, pretty } from '../../lib/format';
import { useTitle } from '../../lib/hooks';
import type { RaceResult } from '../../lib/types';

const LAB = ['naive', 'pessimistic', 'pessimistic_advisory', 'optimistic', 'constraint', 'serializable', 'temporal_pk'];
const PROD = ['naive', 'pessimistic', 'pessimistic_advisory', 'optimistic', 'constraint', 'serializable'];

type Run = RaceResult & { arena: 'lab' | 'production'; at: number; error?: string };

export default function RaceLab() {
  useTitle('Race lab');
  const [arena, setArena] = useState<'lab' | 'production'>('lab');
  const [contenders, setContenders] = useState(30);
  const [windowMs, setWindowMs] = useState(40);
  const [chosen, setChosen] = useState<string[]>(LAB);
  const [runs, setRuns] = useState<Run[]>([]);
  const [running, setRunning] = useState<string | null>(null);
  const pool = arena === 'lab' ? LAB : PROD;
  const selected = chosen.filter((s) => pool.includes(s));

  const toggle = (s: string) => setChosen((xs) => (xs.includes(s) ? xs.filter((x) => x !== s) : [...xs, s]));

  const go = async () => {
    const batch: Run[] = [];
    for (const s of selected) {
      setRunning(s);
      try {
        const r = await api<RaceResult>('/api/v1/lab/race', { body: { strategy: s, contenders, race_window_ms: windowMs, arena } });
        batch.push({ ...r, arena, at: Date.now() });
      } catch (e) {
        batch.push({ strategy: s, arena, at: Date.now(), error: (e as Error).message } as Run);
      }
      setRuns((prev) => [...batch.slice(-1), ...prev].slice(0, 60));
    }
    setRunning(null);
  };

  const latest = new Map<string, Run>();
  for (const r of runs) if (r.arena === arena && !latest.has(r.strategy)) latest.set(r.strategy, r);

  return (
    <Content wide>
      <PageHead
        title="Race lab"
        sub="Fire N truly simultaneous bookings at ONE slot (an asyncio barrier releases them together), then run the SQL overlap audit. Each race uses a fresh internal resource, so the catalog is never touched."
      />
      <div className="card pad" style={{ marginBottom: 18 }}>
        <div className="row wrap" style={{ gap: 22 }}>
          <div className="stack sm">
            <span className="label">Arena</span>
            <Segmented
              value={arena}
              onChange={setArena}
              options={[
                { value: 'lab', label: 'Lab: no constraint' },
                { value: 'production', label: 'Production: constraint backstop' },
              ]}
            />
          </div>
          <label className="stack sm">
            <span className="label">Contenders · {contenders}</span>
            <input type="range" min={2} max={100} value={contenders} onChange={(e) => setContenders(+e.target.value)} />
          </label>
          <label className="stack sm">
            <span className="label">Naive race window · {windowMs} ms</span>
            <input type="range" min={0} max={200} step={5} value={windowMs} onChange={(e) => setWindowMs(+e.target.value)} />
          </label>
          <button className="btn primary lg" onClick={go} disabled={!!running || selected.length === 0} style={{ marginLeft: 'auto' }}>
            {running ? <><Spinner /> Racing {pretty(running)}…</> : <><Play size={16} /> Race {selected.length} strateg{selected.length === 1 ? 'y' : 'ies'}</>}
          </button>
        </div>
        <div className="row wrap" style={{ gap: 8, marginTop: 16 }}>
          {pool.map((s) => (
            <button key={s} className={`chip${selected.includes(s) ? ' on' : ''}`} onClick={() => toggle(s)}>{pretty(s)}</button>
          ))}
        </div>
        <p className="tiny faint" style={{ marginTop: 12 }}>
          {arena === 'lab'
            ? 'Lab: app-level strategies write to bookings_lab, which has no exclusion constraint, so their own logic is the only guard. Expect naive to double-book.'
            : 'Production: the same code writes to bookings. The exclusion constraint catches whatever the app layer lets through ("caught by DB").'}
          {' '}The race window widens naive's check→insert gap so the bug reproduces every time.
        </p>
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <div className="card-head">
          <h3><FlaskConical size={18} /> Latest result per strategy</h3>
          <div className="legend">
            <span><span className="legend-swatch seg-win" /> got the slot</span>
            <span><span className="legend-swatch seg-double" /> double-booked</span>
            <span><span className="legend-swatch seg-conflict" /> clean 409</span>
            <span><span className="legend-swatch seg-error" /> error</span>
          </div>
        </div>
        <div className="card-body race-bars">
          {latest.size === 0 && <p className="muted small">Pick strategies and press race.</p>}
          {pool.filter((s) => latest.has(s)).map((s) => {
            const r = latest.get(s)!;
            if (r.error) return <div key={s} className="race-row"><b>{pretty(s)}</b><span className="badge bad">{r.error}</span><span /></div>;
            const total = Math.max(1, r.contenders);
            const extra = Math.max(0, r.created - 1);
            return (
              <div key={s} className="race-row">
                <div>
                  <b>{pretty(s)}</b>
                  <div className="tiny faint">{n(r.elapsed_ms, 0)} ms · {r.retries} retries</div>
                </div>
                <div className="race-track">
                  <div className="seg-win" style={{ width: `${(100 * Math.min(1, r.created)) / total}%` }}>{r.created ? 1 : ''}</div>
                  <div className="seg-double" style={{ width: `${(100 * extra) / total}%` }}>{extra || ''}</div>
                  <div className="seg-conflict" style={{ width: `${(100 * r.conflicts) / total}%` }}>{r.conflicts || ''}</div>
                  <div className="seg-error" style={{ width: `${(100 * r.errors) / total}%` }}>{r.errors || ''}</div>
                </div>
                <div>
                  {r.double_bookings === 0 ? <span className="badge ok"><CheckCircle2 size={12} /> 0 overlaps</span> : <span className="badge bad"><XCircle size={12} /> {r.double_bookings} overlaps</span>}
                  {r.caught_by_db > 0 && <div className="tiny faint" style={{ marginTop: 3 }}>{r.caught_by_db} caught by DB</div>}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {runs.some((r) => r.double_bookings > 0) && (
        <div className="callout warn" style={{ marginBottom: 18, alignItems: 'center' }}>
          <XCircle size={18} />
          <div className="grow small">The lab table now holds overlapping bookings. That is the bug the lab exists to show. Repair them with a first-come-first-served policy in the conflict center.</div>
          <Link to="/admin/conflicts" className="btn secondary sm">Conflict center <ArrowRight size={14} /></Link>
        </div>
      )}

      <div className="card">
        <div className="card-head">
          <h3>Run history</h3>
          {runs.length > 0 && <button className="btn ghost sm" onClick={() => setRuns([])}><Trash2 size={14} /> Clear</button>}
        </div>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr><th>Strategy</th><th>Arena</th><th className="right">Contenders</th><th className="right">Created</th><th className="right">409s</th><th className="right">Caught by DB</th><th className="right">Retries</th><th className="right">Overlaps</th><th className="right">Time</th></tr>
            </thead>
            <tbody>
              {runs.filter((r) => !r.error).map((r) => (
                <tr key={r.at + r.strategy}>
                  <td><b>{pretty(r.strategy)}</b></td>
                  <td className="mono small">{r.table}</td>
                  <td className="right">{r.contenders}</td>
                  <td className="right">{r.created}</td>
                  <td className="right">{r.conflicts}</td>
                  <td className="right">{r.caught_by_db}</td>
                  <td className="right">{r.retries}</td>
                  <td className="right">{r.double_bookings ? <span className="badge bad">{r.double_bookings}</span> : <span className="badge ok">0</span>}</td>
                  <td className="right">{n(r.elapsed_ms, 0)} ms</td>
                </tr>
              ))}
              {runs.length === 0 && <tr><td colSpan={9} className="muted small">No runs yet in this session.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </Content>
  );
}

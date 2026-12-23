import { Clock, MapPin, Search, SlidersHorizontal, Users, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { Empty, ErrorState, KindIcon, KIND_STYLE, Meter, PageHead } from '../../components/ui';
import { api, qs } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { hours, pretty, relative, time } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { Space } from '../../lib/types';

export default function Spaces() {
  useTitle('Find a space');
  const { meta } = useAuth();
  const [params, setParams] = useSearchParams();
  const kind = params.get('kind') ?? '';
  const feature = params.get('feature') ?? '';
  const [q, setQ] = useState(params.get('q') ?? '');
  const [minCap, setMinCap] = useState(Number(params.get('cap') ?? 0));
  const [freeOnly, setFreeOnly] = useState(params.get('free') === '1');
  const spaces = useLoad(() => api<Space[]>(`/api/v1/spaces${qs({ kind, feature, min_capacity: minCap || undefined })}`), [kind, feature, minCap], { pollMs: 30000 });

  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (v) p.set(k, v);
    else p.delete(k);
    setParams(p, { replace: true });
  };

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (spaces.data ?? []).filter(
      (s) => (!freeOnly || s.free_now) && (!needle || `${s.name} ${s.location} ${s.description} ${s.features.join(' ')}`.toLowerCase().includes(needle)),
    );
  }, [spaces.data, q, freeOnly]);

  const kinds = Object.entries(meta?.kinds ?? {});
  const filtersOn = !!(kind || feature || minCap || freeOnly || q);

  return (
    <Content>
      <PageHead title="Find a space" sub="Live availability across every room, desk, GPU node and bench. Badges update every 30 seconds." />
      <div className="card pad stack" style={{ marginBottom: 20 }}>
        <div className="row wrap">
          <div className="search grow" style={{ minWidth: 240 }}>
            <Search size={16} />
            <input className="input" placeholder="Search by name, floor or feature…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search spaces" />
          </div>
          <select className="select input" style={{ width: 170 }} value={feature} onChange={(e) => set('feature', e.target.value)} aria-label="Feature">
            <option value="">Any feature</option>
            {(meta?.features ?? []).map((f) => <option key={f} value={f}>{pretty(f)}</option>)}
          </select>
          <select className="select input" style={{ width: 150 }} value={minCap} onChange={(e) => setMinCap(+e.target.value)} aria-label="Capacity">
            <option value={0}>Any size</option>
            {[2, 4, 8, 12, 20].map((c) => <option key={c} value={c}>{c}+ people</option>)}
          </select>
          <label className="row small" style={{ gap: 8, cursor: 'pointer' }}>
            <input type="checkbox" checked={freeOnly} onChange={(e) => setFreeOnly(e.target.checked)} /> Free now
          </label>
          {filtersOn && (
            <button
              className="btn ghost sm"
              onClick={() => {
                setQ('');
                setMinCap(0);
                setFreeOnly(false);
                setParams({}, { replace: true });
              }}
            >
              <X size={14} /> Clear
            </button>
          )}
        </div>
        <div className="row wrap" style={{ gap: 8 }}>
          <SlidersHorizontal size={15} className="faint" />
          <button className={`chip${!kind ? ' on' : ''}`} onClick={() => set('kind', '')}>All</button>
          {kinds.map(([k, label]) => {
            const I = KIND_STYLE[k]?.icon;
            return (
              <button key={k} className={`chip${kind === k ? ' on' : ''}`} onClick={() => set('kind', kind === k ? '' : k)}>
                {I && <I size={14} />} {label}
              </button>
            );
          })}
        </div>
      </div>

      {spaces.error && <ErrorState error={spaces.error} onRetry={spaces.reload} />}
      {!spaces.data && !spaces.error && (
        <div className="grid g3">
          {Array.from({ length: 6 }, (_, i) => <div key={i} className="skeleton" style={{ height: 190 }} />)}
        </div>
      )}
      {spaces.data && shown.length === 0 && (
        <div className="card">
          <Empty icon={Search} title="No spaces match">Try removing a filter.</Empty>
        </div>
      )}
      <div className="grid g3">
        {shown.map((s) => <SpaceCard key={s.id} s={s} />)}
      </div>
    </Content>
  );
}

function SpaceCard({ s }: { s: Space }) {
  const style = KIND_STYLE[s.kind];
  const busy = s.busy_today_pct ?? 0;
  return (
    <Link to={`/app/spaces/${s.id}`} className="card hover space-card">
      <div className="row top">
        <KindIcon kind={s.kind} />
        <div className="grow">
          <h3 className="ellipsis">{s.name}</h3>
          <div className="small" style={{ color: style?.fg, fontWeight: 600 }}>{style?.label ?? s.kind}</div>
        </div>
        {s.free_now ? <span className="badge ok dot">Free now</span> : s.next_free_at ? <span className="badge warn">from {time(s.next_free_at)}</span> : <span className="badge">Full</span>}
      </div>
      <div className="meta">
        <span><MapPin size={13} /> {s.location || 'On site'}</span>
        <span><Users size={13} /> {s.capacity}</span>
        <span><Clock size={13} /> {hours(s)}</span>
      </div>
      <div className="row wrap" style={{ gap: 6 }}>
        {s.features.slice(0, 3).map((f) => <span key={f} className="tag">{pretty(f)}</span>)}
        {s.features.length > 3 && <span className="tag">+{s.features.length - 3}</span>}
      </div>
      <div>
        <div className="row between tiny faint" style={{ marginBottom: 5 }}>
          <span>Today {busy}% booked</span>
          <span>{s.next_free_at ? `next free ${relative(s.next_free_at)}` : 'no free slot in 2 days'}</span>
        </div>
        <Meter pct={busy} />
      </div>
    </Link>
  );
}

// Small dependency-free SVG charts. They scale with their container (viewBox) and use
// one consistent palette: brand indigo for primary series, slate for secondary.

import { useState } from 'react';

export const SERIES = ['#4f46e5', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#64748b'];

const niceMax = (v: number) => {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const m = v / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
};

export function Bars({
  data,
  height = 220,
  series,
  highlightFrom,
  format = (v: number) => String(v),
}: {
  data: { label: string; values: number[]; sub?: string }[];
  series: { name: string; color: string }[];
  height?: number;
  highlightFrom?: number; // index from which bars are "future" (lighter)
  format?: (v: number) => string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 760;
  const H = height;
  const pad = { l: 36, r: 8, t: 12, b: 30 };
  const max = niceMax(Math.max(1, ...data.map((d) => d.values.reduce((a, b) => a + b, 0))));
  const bw = (W - pad.l - pad.r) / Math.max(1, data.length);
  const y = (v: number) => pad.t + (H - pad.t - pad.b) * (1 - v / max);
  const ticks = [0, max / 2, max];
  return (
    <div style={{ position: 'relative' }}>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="bar chart">
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid-line" x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} />
            <text x={pad.l - 8} y={y(t) + 4} textAnchor="end">
              {format(t)}
            </text>
          </g>
        ))}
        {data.map((d, i) => {
          let acc = 0;
          const x = pad.l + i * bw + bw * 0.18;
          const w = bw * 0.64;
          const future = highlightFrom !== undefined && i >= highlightFrom;
          return (
            <g key={d.label + i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={pad.l + i * bw} y={pad.t} width={bw} height={H - pad.t - pad.b} fill={hover === i ? 'rgba(79,70,229,0.06)' : 'transparent'} />
              {d.values.map((v, j) => {
                const y0 = y(acc);
                acc += v;
                const y1 = y(acc);
                return <rect key={j} x={x} y={y1} width={w} height={Math.max(0, y0 - y1)} rx={j === d.values.length - 1 ? 3 : 0} fill={series[j]?.color} opacity={future ? 0.45 : 1} />;
              })}
              {(data.length <= 16 || i % Math.ceil(data.length / 14) === 0) && (
                <text x={x + w / 2} y={H - 10} textAnchor="middle">
                  {d.label}
                </text>
              )}
            </g>
          );
        })}
        {highlightFrom !== undefined && highlightFrom > 0 && highlightFrom < data.length && (
          <line x1={pad.l + highlightFrom * bw} x2={pad.l + highlightFrom * bw} y1={pad.t} y2={H - pad.b} stroke="#4f46e5" strokeDasharray="4 4" />
        )}
      </svg>
      {hover !== null && data[hover] && (
        <div className="card" style={{ position: 'absolute', top: 0, right: 0, padding: '8px 12px', fontSize: 12.5, pointerEvents: 'none', boxShadow: 'var(--shadow)' }}>
          <b>{data[hover].sub ?? data[hover].label}</b>
          {series.map((s, j) => (
            <div key={s.name} className="row" style={{ gap: 6 }}>
              <span className="legend-swatch" style={{ background: s.color }} />
              {s.name}: <b className="num">{format(data[hover].values[j] ?? 0)}</b>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Grouped bars: one group per category (x), one bar per series. Optional log scale. */
export function GroupedBars({
  groups,
  series,
  values,
  height = 260,
  log,
  unit = '',
}: {
  groups: string[];
  series: string[];
  values: (number | null)[][]; // [group][series]
  height?: number;
  log?: boolean;
  unit?: string;
}) {
  const W = 760;
  const H = height;
  const pad = { l: 52, r: 8, t: 14, b: 34 };
  const flat = values.flat().filter((v): v is number => v !== null && v > 0);
  const maxV = niceMax(Math.max(1, ...flat));
  const minV = log ? Math.max(0.1, 10 ** Math.floor(Math.log10(Math.min(...flat, maxV)))) : 0;
  const scale = (v: number) => {
    const inner = H - pad.t - pad.b;
    if (!log) return pad.t + inner * (1 - v / maxV);
    const lv = Math.log10(Math.max(v, minV));
    return pad.t + inner * (1 - (lv - Math.log10(minV)) / (Math.log10(maxV) - Math.log10(minV) || 1));
  };
  const ticks = log
    ? Array.from({ length: Math.round(Math.log10(maxV / minV)) + 1 }, (_, i) => minV * 10 ** i)
    : [0, maxV / 4, maxV / 2, (3 * maxV) / 4, maxV];
  const gw = (W - pad.l - pad.r) / groups.length;
  const bw = (gw * 0.78) / series.length;
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="grouped bar chart">
      {ticks.map((t) => (
        <g key={t}>
          <line className="grid-line" x1={pad.l} x2={W - pad.r} y1={scale(t)} y2={scale(t)} />
          <text x={pad.l - 8} y={scale(t) + 4} textAnchor="end">
            {t >= 1000 ? `${t / 1000}k` : Number(t.toPrecision(3))}
            {unit}
          </text>
        </g>
      ))}
      {groups.map((g, gi) => (
        <g key={g}>
          {series.map((s, si) => {
            const v = values[gi]?.[si];
            if (v === null || v === undefined) return null;
            const x = pad.l + gi * gw + gw * 0.11 + si * bw;
            const yv = scale(v);
            return (
              <rect key={s} x={x} y={yv} width={bw - 2} height={Math.max(1, H - pad.b - yv)} rx={2} fill={SERIES[si % SERIES.length]}>
                <title>{`${s} @ ${g}: ${v}${unit}`}</title>
              </rect>
            );
          })}
          <text x={pad.l + gi * gw + gw / 2} y={H - 12} textAnchor="middle" className="axis-label">
            {g}
          </text>
        </g>
      ))}
    </svg>
  );
}

export function Legend({ items }: { items: { name: string; color: string }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.name}>
          <span className="legend-swatch" style={{ background: i.color }} />
          {i.name}
        </span>
      ))}
    </div>
  );
}

export function Heatmap({ cells }: { cells: { dow: number; hour: number; n: number }[] }) {
  const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const max = Math.max(1, ...cells.map((c) => c.n));
  const at = (d: number, h: number) => cells.find((c) => c.dow === d && c.hour === h)?.n ?? 0;
  return (
    <div className="heat" role="img" aria-label="bookings by weekday and hour">
      <span />
      {Array.from({ length: 24 }, (_, h) => (
        <span key={h} style={{ textAlign: 'center' }}>
          {h % 3 === 0 ? h : ''}
        </span>
      ))}
      {days.map((d, i) => (
        <div key={d} style={{ display: 'contents' }}>
          <span className="lbl">{d}</span>
          {Array.from({ length: 24 }, (_, h) => {
            const v = at(i + 1, h);
            const a = v / max;
            return <div key={h} className="cell" title={`${d} ${h}:00 · ${v} bookings`} style={{ background: v ? `rgba(79,70,229,${0.12 + a * 0.85})` : undefined }} />;
          })}
        </div>
      ))}
    </div>
  );
}

export function HBars({ rows, format = (v: number) => `${v}` }: { rows: { label: string; value: number; sub?: string }[]; format?: (v: number) => string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div>
      {rows.map((r) => (
        <div className="hbar" key={r.label}>
          <div className="ellipsis" title={r.label}>
            {r.label}
            {r.sub && <div className="tiny faint">{r.sub}</div>}
          </div>
          <div className="track">
            <div className="fill" style={{ width: `${(100 * r.value) / max}%` }} />
          </div>
          <div className="right num small" style={{ textAlign: 'right', fontWeight: 600 }}>
            {format(r.value)}
          </div>
        </div>
      ))}
    </div>
  );
}

export function Ring({ pct, size = 64, stroke = 7, color = '#4f46e5', children }: { pct: number; size?: number; stroke?: number; color?: string; children?: React.ReactNode }) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  return (
    <div style={{ position: 'relative', width: size, height: size }}>
      <svg width={size} height={size} className="ring">
        <circle cx={size / 2} cy={size / 2} r={r} stroke="#e7e9f2" strokeWidth={stroke} fill="none" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={color}
          strokeWidth={stroke}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - Math.max(0, Math.min(1, pct)))}
          style={{ transition: 'stroke-dashoffset 0.5s' }}
        />
      </svg>
      <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 13 }}>{children}</div>
    </div>
  );
}

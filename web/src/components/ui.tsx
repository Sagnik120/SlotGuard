import {
  AlertTriangle,
  Camera,
  Cpu,
  FlaskConical,
  GraduationCap,
  Inbox,
  Mic,
  Monitor,
  Presentation,
  X,
  type LucideIcon,
} from 'lucide-react';
import { useEffect, type ReactNode } from 'react';
import { ApiError } from '../lib/api';

export const KIND_STYLE: Record<string, { icon: LucideIcon; bg: string; fg: string; label: string }> = {
  room: { icon: Presentation, bg: '#eef0ff', fg: '#4f46e5', label: 'Meeting room' },
  desk: { icon: Monitor, bg: '#e7f6f1', fg: '#0f9d74', label: 'Focus desk' },
  gpu: { icon: Cpu, bg: '#f3e8ff', fg: '#8b3fd9', label: 'GPU node' },
  lab_bench: { icon: FlaskConical, bg: '#e6f4fb', fg: '#0b74c9', label: 'Lab bench' },
  exam_seat: { icon: GraduationCap, bg: '#fff4e0', fg: '#c27a00', label: 'Exam seat' },
  studio: { icon: Mic, bg: '#fdecef', fg: '#d92d4b', label: 'Studio' },
  equipment: { icon: Camera, bg: '#eef2f6', fg: '#475569', label: 'Equipment' },
};

export function KindIcon({ kind, size = 44 }: { kind: string; size?: number }) {
  const k = KIND_STYLE[kind] ?? KIND_STYLE.equipment;
  const I = k.icon;
  return (
    <div className="space-thumb" style={{ background: k.bg, color: k.fg, width: size, height: size, borderRadius: size * 0.28 }}>
      <I size={size * 0.48} />
    </div>
  );
}

export function Spinner({ lg }: { lg?: boolean }) {
  return <div className={`spinner${lg ? ' lg' : ''}`} aria-label="Loading" />;
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="center-pad">
      <div className="stack" style={{ alignItems: 'center' }}>
        <Spinner lg />
        <span className="muted small">{label}</span>
      </div>
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  const e = error as ApiError;
  return (
    <div className="callout bad">
      <AlertTriangle size={18} />
      <div className="grow">
        <b>{e.code ? e.code.replace(/_/g, ' ').toLowerCase() : 'Something went wrong'}</b>
        <div className="small">{e.message}</div>
        {e.requestId && <div className="tiny faint mono">request {e.requestId}</div>}
      </div>
      {onRetry && (
        <button className="btn sm secondary" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty({ icon: I = Inbox, title, children }: { icon?: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <I size={22} />
      </div>
      <h3>{title}</h3>
      {children && <div className="small muted" style={{ marginTop: 6 }}>{children}</div>}
    </div>
  );
}

export function Stat({
  icon: I,
  label,
  value,
  sub,
  tone,
}: {
  icon: LucideIcon;
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: 'ok' | 'warn' | 'bad' | 'info';
}) {
  return (
    <div className="card stat">
      <div className="label">
        <span className={`stat-icon ${tone ?? ''}`}>
          <I size={16} />
        </span>
        {label}
      </div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

export function Modal({
  title,
  sub,
  onClose,
  children,
  footer,
  wide,
}: {
  title: string;
  sub?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${wide ? ' wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <div>
            <h2>{title}</h2>
            {sub && <div className="muted small" style={{ marginTop: 4 }}>{sub}</div>}
          </div>
          <button className="btn ghost icon" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <label className="toggle" title={label}>
      <input type="checkbox" checked={checked} disabled={disabled} aria-label={label} onChange={(e) => onChange(e.target.checked)} />
      <span />
    </label>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const tone: Record<string, string> = { confirmed: 'ok', held: 'warn', cancelled: 'bad', expired: '' };
  return <span className={`badge dot ${tone[status] ?? ''}`}>{status}</span>;
}

export function Segmented<T extends string>({ value, options, onChange }: { value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void }) {
  return (
    <div className="segmented" role="tablist">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={o.value === value} className={o.value === value ? 'on' : ''} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Meter({ pct, tone }: { pct: number; tone?: 'ok' | 'warn' | 'bad' }) {
  const t = tone ?? (pct >= 85 ? 'bad' : pct >= 60 ? 'warn' : undefined);
  return (
    <div className={`meter ${t ?? ''}`}>
      <div style={{ width: `${Math.max(2, Math.min(100, pct))}%` }} />
    </div>
  );
}

export function PageHead({ title, sub, actions, crumbs }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; crumbs?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        {crumbs && <div className="crumbs" style={{ marginBottom: 8 }}>{crumbs}</div>}
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {actions && <div className="row wrap">{actions}</div>}
    </div>
  );
}

export function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <linearGradient id="sg-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#818cf8" />
          <stop offset="1" stopColor="#4338ca" />
        </linearGradient>
      </defs>
      <path d="M16 2 4 6.5v8.2c0 7.3 5.1 13.6 12 15.3 6.9-1.7 12-8 12-15.3V6.5z" fill="url(#sg-g)" />
      <rect x="9.5" y="10.5" width="13" height="11" rx="2" fill="none" stroke="#fff" strokeWidth="2" />
      <path d="M9.5 14.5h13M13 8.5v4M19 8.5v4" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
      <path d="m13.2 17.6 1.9 1.9 3.8-3.8" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

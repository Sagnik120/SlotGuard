// Every wall-clock time is shown in the SITE timezone (where the spaces physically are),
// not the browser's, so "09:00" means the same thing to every member.

let TZ = 'Asia/Kolkata';
export function setTimezone(tz: string): void {
  TZ = tz;
}
export const getTimezone = () => TZ;

const cache = new Map<string, Intl.DateTimeFormat>();
function fmt(opts: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = TZ + JSON.stringify(opts);
  let f = cache.get(key);
  if (!f) {
    f = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, ...opts });
    cache.set(key, f);
  }
  return f;
}

const d = (v: string | Date) => (typeof v === 'string' ? new Date(v) : v);

export const time = (v: string | Date) => fmt({ hour: '2-digit', minute: '2-digit', hour12: false }).format(d(v));
export const dateShort = (v: string | Date) => fmt({ weekday: 'short', day: 'numeric', month: 'short' }).format(d(v));
export const dateLong = (v: string | Date) => fmt({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(d(v));
export const dateTime = (v: string | Date) => `${dateShort(v)}, ${time(v)}`;
export const weekday = (v: string | Date) => fmt({ weekday: 'short' }).format(d(v));
export const dayNum = (v: string | Date) => fmt({ day: 'numeric' }).format(d(v));
export const monthShort = (v: string | Date) => fmt({ month: 'short' }).format(d(v));
export const range = (s: string, e: string) => `${time(s)} – ${time(e)}`;

/** YYYY-MM-DD of an instant, in the site timezone. */
export function dayKey(v: string | Date = new Date()): string {
  const parts = fmt({ year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(d(v));
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '';
  return `${get('year')}-${get('month')}-${get('day')}`;
}

/** Calendar arithmetic on a YYYY-MM-DD key (timezone-free). */
export function addDays(key: string, n: number): string {
  const [y, m, dd] = key.split('-').map(Number);
  const t = new Date(Date.UTC(y, m - 1, dd + n, 12));
  return t.toISOString().slice(0, 10);
}

/** A key rendered as a label, using noon UTC so no timezone can shift the day. */
export function keyLabel(key: string, opts: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...opts }).format(new Date(`${key}T12:00:00Z`));
}

export function minutes(s: string, e: string) {
  return Math.round((new Date(e).getTime() - new Date(s).getTime()) / 60000);
}

export function duration(mins: number): string {
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

export function hhmm(minute: number | null | undefined): string {
  if (minute === null || minute === undefined) return '';
  const h = Math.floor(minute / 60) % 24;
  const m = minute % 60;
  return `${String(minute === 1440 ? 24 : h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
}

export function hours(space: { open_minute: number | null; close_minute: number | null }): string {
  if (space.open_minute === null || space.close_minute === null) return 'Open 24 hours';
  return `${hhmm(space.open_minute)} – ${hhmm(space.close_minute)}`;
}

export function relative(v: string | Date, now = Date.now()): string {
  const diff = d(v).getTime() - now;
  const abs = Math.abs(diff);
  const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
  if (abs < 60_000) return diff >= 0 ? 'in a moment' : 'just now';
  if (abs < 3_600_000) return rtf.format(Math.round(diff / 60_000), 'minute');
  if (abs < 86_400_000) return rtf.format(Math.round(diff / 3_600_000), 'hour');
  return rtf.format(Math.round(diff / 86_400_000), 'day');
}

export function countdown(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export const n = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined ? '–' : v.toLocaleString('en-IN', { maximumFractionDigits: digits, minimumFractionDigits: digits });

export const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join('') || '?';

export const pretty = (s: string) => s.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

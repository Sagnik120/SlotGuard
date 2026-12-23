export type Role = 'member' | 'admin';

export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
  is_demo: boolean;
  created_at?: string;
  last_login_at?: string | null;
}

export interface TokenOut {
  token: string;
  expires_in: number;
  user: User;
}

export interface AppMeta {
  timezone: string;
  kinds: Record<string, string>;
  features: string[];
  demo_enabled: boolean;
  hold_ttl_s: number;
  waiting_room_enabled: boolean;
  bookings_frozen: boolean;
  production_strategy: string;
  now: string;
}

export interface Space {
  id: number;
  kind: string;
  name: string;
  capacity: number;
  description: string;
  location: string;
  features: string[];
  open_minute: number | null;
  close_minute: number | null;
  max_minutes: number | null;
  slot_minutes: number;
  is_active: boolean;
  next_free_at?: string | null;
  free_now?: boolean | null;
  busy_today_pct?: number | null;
}

export type SlotState = 'free' | 'booked' | 'held' | 'mine' | 'mine_held' | 'past';
export interface Slot {
  start: string;
  end: string;
  state: SlotState;
  booking_id?: number | null;
}
export interface Schedule {
  space: Space;
  date: string;
  timezone: string;
  slots: Slot[];
}

export interface Booking {
  id: number;
  resource_id: number;
  user_id: number;
  start: string;
  end: string;
  status: string;
  created_at?: string;
  expires_at?: string | null;
  strategy?: string | null;
  retries?: number | null;
}

export interface MyBooking {
  id: number;
  resource_id: number;
  start: string;
  end: string;
  status: string;
  created_at?: string;
  expires_at?: string | null;
  title?: string | null;
  space_name: string;
  space_kind: string;
  location: string;
}

export interface Summary {
  upcoming: number;
  active_holds: number;
  completed: number;
  cancelled: number;
  hours_this_month: number;
  spaces_used: number;
  next: MyBooking | null;
}

export interface InboxItem {
  id: number;
  topic: string;
  created_at: string;
  published_at: string | null;
  delivered_at: string | null;
  dead_at: string | null;
  attempts: number;
  booking_id: number;
  start: string;
  end: string;
  space_name: string;
  title?: string | null;
  payload: Record<string, unknown>;
}

export interface HoldStatus {
  hold: Booking;
  seconds_left: number;
  source: 'redis' | 'postgres';
}

export interface RaceResult {
  strategy: string;
  contenders: number;
  created: number;
  conflicts: number;
  errors: number;
  double_bookings: number;
  retries: number;
  elapsed_ms: number;
  resource_id: number;
  correct: boolean;
  outcomes: Record<string, number>;
  table: string;
  caught_by_db: number;
}

export interface PublicStats {
  spaces: number;
  members: number;
  bookings: number;
  double_bookings: number;
  conflicts_prevented: number;
}

export interface BenchCell {
  requests: number;
  created: number;
  conflicts: number;
  errors: number;
  retries: number;
  double_bookings: number;
  rps: number;
  goodput_rps: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
}
export interface Benchmarks {
  matrix?: { env: Record<string, unknown>; clients: number; requests: number; cells: Record<string, BenchCell> };
  spike?: { env: Record<string, unknown>; clients: number; slots: number; cells: Record<string, BenchCell> };
  bug_surface?: { clients: number; rows: { rtt_ms: number; slots: number; created: number; double_bookings: number }[] };
}

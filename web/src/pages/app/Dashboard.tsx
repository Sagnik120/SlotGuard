import { ArrowRight, CalendarCheck, CalendarClock, Clock3, Layers, MapPin, Sparkles, Timer } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { Empty, ErrorState, KindIcon, KIND_STYLE, PageHead, Stat, StatusBadge } from '../../components/ui';
import { api } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { dateLong, dayNum, monthShort, n, range, relative, time } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { MyBooking, Space, Summary } from '../../lib/types';

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
}

export default function Dashboard() {
  useTitle('Dashboard');
  const { user, meta } = useAuth();
  const summary = useLoad(() => api<Summary>('/api/v1/me/summary'), [], { pollMs: 30000 });
  const upcoming = useLoad(() => api<MyBooking[]>('/api/v1/me/bookings?scope=upcoming'), [], { pollMs: 30000 });
  const spaces = useLoad(() => api<Space[]>('/api/v1/spaces'), [], { pollMs: 60000 });
  const s = summary.data;
  const freeNow = (spaces.data ?? []).filter((x) => x.free_now).slice(0, 6);
  const next = s?.next;

  return (
    <Content>
      <PageHead
        title={`${greeting()}, ${user?.name.split(' ')[0] ?? ''}`}
        sub={`${dateLong(new Date())} · times shown in ${meta?.timezone ?? 'site time'}`}
        actions={
          <Link to="/app/spaces" className="btn primary">
            <CalendarClock size={16} /> Book a space
          </Link>
        }
      />
      {summary.error && <ErrorState error={summary.error} onRetry={summary.reload} />}
      <div className="grid g4" style={{ marginBottom: 20 }}>
        <Stat icon={CalendarCheck} label="Upcoming" value={s ? n(s.upcoming) : '–'} sub="confirmed bookings" />
        <Stat icon={Clock3} label="This month" value={s ? `${n(s.hours_this_month, 1)} h` : '–'} sub="booked time" tone="info" />
        <Stat icon={Layers} label="Spaces used" value={s ? n(s.spaces_used) : '–'} sub={`${s ? n(s.completed) : '–'} completed`} tone="ok" />
        <Stat icon={Timer} label="Active holds" value={s ? n(s.active_holds) : '–'} sub="expire automatically" tone="warn" />
      </div>

      <div className="grid g3" style={{ alignItems: 'start' }}>
        <div className="stack lg span2">
          <div className="card pad-lg" style={{ background: 'linear-gradient(135deg, #1e1b4b 0%, #312e81 55%, #4338ca 100%)', color: '#fff', border: 0 }}>
            <div className="upper" style={{ color: '#a5b4fc' }}>Next up</div>
            {next ? (
              <div className="row wrap" style={{ marginTop: 10, gap: 18 }}>
                <div className="date-tile" style={{ background: 'rgba(255,255,255,0.12)', color: '#fff' }}>
                  <small>{monthShort(next.start)}</small>
                  <b>{dayNum(next.start)}</b>
                </div>
                <div className="grow">
                  <h2 style={{ color: '#fff' }}>{next.title || next.space_name}</h2>
                  <div style={{ color: '#c7d2fe', marginTop: 4 }}>
                    {range(next.start, next.end)} · {next.space_name}
                    {next.location && <> · {next.location}</>}
                  </div>
                </div>
                <span className="badge" style={{ background: 'rgba(255,255,255,0.14)', color: '#fff' }}>starts {relative(next.start)}</span>
              </div>
            ) : (
              <div style={{ marginTop: 10 }}>
                <h2 style={{ color: '#fff' }}>Nothing booked yet</h2>
                <p style={{ color: '#c7d2fe', marginTop: 6 }}>Find a room, desk or GPU node and lock in your first slot.</p>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-head">
              <h3><CalendarCheck size={18} /> Upcoming bookings</h3>
              <Link to="/app/bookings" className="btn ghost sm">View all <ArrowRight size={14} /></Link>
            </div>
            {upcoming.data && upcoming.data.length === 0 && <Empty icon={CalendarClock} title="No upcoming bookings">Your next bookings will appear here.</Empty>}
            {(upcoming.data ?? []).slice(0, 5).map((b) => (
              <div key={b.id} className="booking-row">
                <div className="date-tile">
                  <small>{monthShort(b.start)}</small>
                  <b>{dayNum(b.start)}</b>
                </div>
                <div className="grow">
                  <b>{b.title || b.space_name}</b>
                  <div className="small muted">{range(b.start, b.end)} · {b.space_name}</div>
                </div>
                <StatusBadge status={b.status} />
              </div>
            ))}
          </div>
        </div>

        <div className="stack lg">
          <div className="card">
            <div className="card-head">
              <h3><Sparkles size={18} /> Free right now</h3>
              <Link to="/app/spaces?free=1" className="btn ghost sm">More</Link>
            </div>
            {spaces.data && freeNow.length === 0 && <Empty title="Everything is busy">Check back in a few minutes.</Empty>}
            {freeNow.map((sp) => (
              <Link key={sp.id} to={`/app/spaces/${sp.id}`} className="booking-row" style={{ color: 'inherit', textDecoration: 'none' }}>
                <KindIcon kind={sp.kind} size={38} />
                <div className="grow">
                  <b className="ellipsis" style={{ display: 'block' }}>{sp.name}</b>
                  <div className="tiny faint row" style={{ gap: 4 }}><MapPin size={11} /> {sp.location}</div>
                </div>
                <span className="badge ok">{sp.next_free_at ? time(sp.next_free_at) : 'now'}</span>
              </Link>
            ))}
            {spaces.error && <div className="card-body"><ErrorState error={spaces.error} /></div>}
          </div>
          <div className="card pad">
            <h3 style={{ marginBottom: 12 }}>Browse by type</h3>
            <div className="row wrap" style={{ gap: 8 }}>
              {Object.entries(meta?.kinds ?? {}).map(([k, label]) => {
                const I = KIND_STYLE[k]?.icon;
                return (
                  <Link key={k} to={`/app/spaces?kind=${k}`} className="chip" style={{ textDecoration: 'none' }}>
                    {I && <I size={14} />} {label}
                  </Link>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </Content>
  );
}

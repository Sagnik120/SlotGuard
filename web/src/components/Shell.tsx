import {
  Activity,
  AlertOctagon,
  Bell,
  Building2,
  CalendarCheck,
  FlaskConical,
  Gauge,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Mailbox,
  Search,
  Settings2,
  ShieldCheck,
  User as UserIcon,
  Users,
  Wrench,
} from 'lucide-react';
import { useEffect, type ReactNode } from 'react';
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import { initials } from '../lib/format';
import { Loading, Logo } from './ui';

function Item({ to, icon: I, children, end }: { to: string; icon: typeof LayoutDashboard; children: ReactNode; end?: boolean }) {
  return (
    <NavLink to={to} end={end} className={({ isActive }) => `navlink${isActive ? ' active' : ''}`}>
      <I size={18} />
      {children}
    </NavLink>
  );
}

const MEMBER_NAV = [
  { to: '/app', icon: LayoutDashboard, label: 'Dashboard', end: true },
  { to: '/app/spaces', icon: Search, label: 'Find a space' },
  { to: '/app/bookings', icon: CalendarCheck, label: 'My bookings' },
  { to: '/app/inbox', icon: Bell, label: 'Notifications' },
  { to: '/app/profile', icon: UserIcon, label: 'Profile' },
];

const ADMIN_NAV = [
  { to: '/admin', icon: Gauge, label: 'Overview', end: true },
  { to: '/admin/control', icon: Settings2, label: 'Strategy & switches' },
  { to: '/admin/lab', icon: FlaskConical, label: 'Race lab' },
  { to: '/admin/performance', icon: Activity, label: 'Performance' },
  { to: '/admin/conflicts', icon: AlertOctagon, label: 'Conflict center' },
  { to: '/admin/bookings', icon: ListChecks, label: 'Bookings & holds' },
  { to: '/admin/spaces', icon: Building2, label: 'Spaces' },
  { to: '/admin/events', icon: Mailbox, label: 'Event outbox' },
  { to: '/admin/people', icon: Users, label: 'People & audit' },
];

export function Shell({ admin }: { admin?: boolean }) {
  const { user, ready, logout, meta, refreshMeta } = useAuth();
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => {
    // pick up admin switches (maintenance, waiting room) without a reload
    const id = setInterval(() => refreshMeta().catch(() => {}), 20_000);
    return () => clearInterval(id);
  }, [refreshMeta]);
  if (!ready) return <Loading label="Starting SlotGuard…" />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  if (admin && user.role !== 'admin') return <Navigate to="/app" replace />;

  const links = admin ? ADMIN_NAV : MEMBER_NAV;
  return (
    <div className="shell">
      <aside className="sidebar">
        <Link to="/" className="brand">
          <Logo /> SlotGuard
        </Link>
        <div className="nav-section">{admin ? 'Operations' : 'Book'}</div>
        {links.map((l) => (
          <Item key={l.to} to={l.to} icon={l.icon} end={l.end}>
            {l.label}
          </Item>
        ))}
        <div className="nav-section">{admin ? 'Member app' : 'Workspace'}</div>
        {admin ? (
          <Item to="/app" icon={LayoutDashboard}>
            Open member app
          </Item>
        ) : user.role === 'admin' ? (
          <Item to="/admin" icon={ShieldCheck}>
            Admin console
          </Item>
        ) : (
          <a className="navlink" href="/#how">
            <Wrench size={18} /> How it works
          </a>
        )}
        <div className="sidebar-foot">
          <div className="user-card">
            <div className="avatar">{initials(user.name)}</div>
            <div className="grow">
              <div className="ellipsis" style={{ color: '#fff', fontWeight: 600, fontSize: 13.5 }}>
                {user.name}
              </div>
              <div className="ellipsis tiny" style={{ color: '#8b91b3' }}>
                {user.role === 'admin' ? 'Administrator' : 'Member'}
                {user.is_demo ? ' · demo' : ''}
              </div>
            </div>
            <button
              className="btn ghost icon sm"
              style={{ color: '#8b91b3' }}
              title="Sign out"
              aria-label="Sign out"
              onClick={() => {
                logout();
                nav('/');
              }}
            >
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>
      <div className="main">
        <nav className="mobile-nav">
          {links.map((l) => (
            <Item key={l.to} to={l.to} icon={l.icon} end={l.end}>
              {l.label}
            </Item>
          ))}
        </nav>
        {meta?.bookings_frozen && (
          <div className="banner warn">
            <Wrench size={16} /> Bookings are paused for maintenance. You can still browse; new bookings will open again shortly.
          </div>
        )}
        {meta?.waiting_room_enabled && !meta.bookings_frozen && (
          <div className="banner info">
            <Users size={16} /> High-demand mode: bookings go through a first-come, first-served waiting room.
          </div>
        )}
        <Outlet />
      </div>
    </div>
  );
}

export function Content({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return (
    <main className="content" style={wide ? { maxWidth: 'none' } : undefined}>
      {children}
    </main>
  );
}

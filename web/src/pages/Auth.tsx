import { ArrowRight, CheckCircle2, Gauge, UserRound } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { Logo, Spinner } from '../components/ui';
import { ApiError } from '../lib/api';
import { useAuth } from '../lib/auth';
import { useTitle } from '../lib/hooks';

function Layout({ children }: { children: ReactNode }) {
  return (
    <div className="auth-page">
      <aside className="auth-aside">
        <Link to="/" className="brand" style={{ color: '#fff' }}>
          <Logo /> SlotGuard
        </Link>
        <div>
          <h2 style={{ fontSize: 34, fontWeight: 800, letterSpacing: '-0.03em', lineHeight: 1.1 }}>
            The slot you book
            <br />
            is the slot you get.
          </h2>
          <div className="stack" style={{ marginTop: 26, color: '#c3c8e6' }}>
            {[
              'Overlaps rejected by PostgreSQL itself, not by app code',
              'Retries are safe: every write carries an idempotency key',
              'Holds expire on time, even if your browser closes',
            ].map((t) => (
              <div key={t} className="row top">
                <CheckCircle2 size={18} color="#6ee7b7" style={{ flex: 'none', marginTop: 2 }} />
                {t}
              </div>
            ))}
          </div>
        </div>
        <div className="small" style={{ color: '#7f86ad' }}>
          Demo deployment · data resets on request · times shown in the site timezone
        </div>
      </aside>
      <main className="auth-main">
        <div className="auth-card">{children}</div>
      </main>
    </div>
  );
}

function DemoButtons({ next }: { next?: string | null }) {
  const { demo } = useAuth();
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const go = async (role: 'member' | 'admin') => {
    setBusy(role);
    setErr(null);
    try {
      await demo(role);
      nav(next && (role === 'admin' || !next.startsWith('/admin')) ? next : role === 'admin' ? '/admin' : '/app');
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="stack sm">
      <button className="demo-btn" onClick={() => go('member')} disabled={!!busy}>
        <span className="stat-icon"><UserRound size={18} /></span>
        <span className="grow">
          <b>Demo member</b>
          <div className="small muted">Browse spaces, book, hold, reschedule</div>
        </span>
        {busy === 'member' ? <Spinner /> : <ArrowRight size={16} />}
      </button>
      <button className="demo-btn" onClick={() => go('admin')} disabled={!!busy}>
        <span className="stat-icon ok"><Gauge size={18} /></span>
        <span className="grow">
          <b>Demo admin</b>
          <div className="small muted">Switch strategies, race lab, live metrics</div>
        </span>
        {busy === 'admin' ? <Spinner /> : <ArrowRight size={16} />}
      </button>
      {err && <div className="badge bad">{err}</div>}
    </div>
  );
}

export function Login() {
  useTitle('Sign in');
  const { user, login, meta } = useAuth();
  const [params] = useSearchParams();
  const next = params.get('next');
  const nav = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to={next ?? (user.role === 'admin' ? '/admin' : '/app')} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const u = await login(email, password);
      nav(next ?? (u.role === 'admin' ? '/admin' : '/app'));
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : 'Could not sign in');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Layout>
      <h1>Welcome back</h1>
      <p className="muted" style={{ marginTop: 6, marginBottom: 24 }}>
        Sign in to book and manage your spaces.
      </p>
      {meta?.demo_enabled !== false && (
        <>
          <DemoButtons next={next} />
          <div className="or" style={{ margin: '22px 0' }}>or with email</div>
        </>
      )}
      <form className="stack" onSubmit={submit}>
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" className="input" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {err && <div className="callout bad small">{err}</div>}
        <button className="btn primary block lg" disabled={busy}>
          {busy ? <Spinner /> : 'Sign in'}
        </button>
      </form>
      <p className="small muted" style={{ marginTop: 18, textAlign: 'center' }}>
        New here? <Link to={`/register${next ? `?next=${encodeURIComponent(next)}` : ''}`}>Create an account</Link>
      </p>
    </Layout>
  );
}

export function Register() {
  useTitle('Create account');
  const { user, register } = useAuth();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const [form, setForm] = useState({ name: '', email: '', password: '' });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/app" replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await register(form.name, form.email, form.password);
      nav(params.get('next') ?? '/app');
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : 'Could not create the account');
    } finally {
      setBusy(false);
    }
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <Layout>
      <h1>Create your account</h1>
      <p className="muted" style={{ marginTop: 6, marginBottom: 24 }}>
        Members can book any active space. Admins are promoted from the console.
      </p>
      <form className="stack" onSubmit={submit}>
        <div className="field">
          <label htmlFor="name">Full name</label>
          <input id="name" className="input" required maxLength={80} value={form.name} onChange={set('name')} />
        </div>
        <div className="field">
          <label htmlFor="email">Work email</label>
          <input id="email" className="input" type="email" autoComplete="email" required value={form.email} onChange={set('email')} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input id="password" className="input" type="password" autoComplete="new-password" minLength={8} required value={form.password} onChange={set('password')} />
          <span className="hint">At least 8 characters. Stored as a salted scrypt hash.</span>
        </div>
        {err && <div className="callout bad small">{err}</div>}
        <button className="btn primary block lg" disabled={busy}>
          {busy ? <Spinner /> : 'Create account'}
        </button>
      </form>
      <p className="small muted" style={{ marginTop: 18, textAlign: 'center' }}>
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </Layout>
  );
}

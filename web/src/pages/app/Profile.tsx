import { Copy, KeyRound, LogOut, Save, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { PageHead, Spinner } from '../../components/ui';
import { api, getToken } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { dateTime, initials } from '../../lib/format';
import { useTitle } from '../../lib/hooks';
import type { User } from '../../lib/types';

export default function Profile() {
  useTitle('Profile');
  const { user, setUser, logout, meta } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const [name, setName] = useState(user?.name ?? '');
  const [busy, setBusy] = useState(false);
  if (!user) return null;
  const token = getToken() ?? '';
  const origin = window.location.origin;

  const save = async () => {
    setBusy(true);
    try {
      setUser(await api<User>('/api/v1/auth/me', { method: 'PATCH', body: { name } }));
      toast('ok', 'Profile updated');
    } catch (e) {
      toast('bad', 'Could not save', (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const curl = `curl -X POST ${origin}/api/v1/bookings \\
  -H "Authorization: Bearer $TOKEN" \\
  -H "Idempotency-Key: $(uuidgen)" \\
  -H "Content-Type: application/json" \\
  -d '{"resource_id": 1, "start": "2030-01-06T10:00:00+05:30", "end": "2030-01-06T11:00:00+05:30"}'`;

  return (
    <Content>
      <PageHead title="Profile" sub="Your account and API access." />
      <div className="grid g2" style={{ alignItems: 'start' }}>
        <div className="card pad-lg stack lg">
          <div className="row">
            <div className="avatar lg">{initials(user.name)}</div>
            <div>
              <h2>{user.name}</h2>
              <div className="muted">{user.email}</div>
              <div className="row" style={{ marginTop: 6, gap: 6 }}>
                <span className={`badge ${user.role === 'admin' ? 'brand' : ''}`}>{user.role}</span>
                {user.is_demo && <span className="badge warn">shared demo account</span>}
              </div>
            </div>
          </div>
          <div className="field">
            <label htmlFor="name">Display name</label>
            <div className="row">
              <input id="name" className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
              <button className="btn primary" onClick={save} disabled={busy || !name.trim() || name === user.name}>
                {busy ? <Spinner /> : <Save size={16} />} Save
              </button>
            </div>
          </div>
          <dl className="kv">
            <dt>Member since</dt><dd>{user.created_at ? dateTime(user.created_at) : '–'}</dd>
            <dt>Last sign-in</dt><dd>{user.last_login_at ? dateTime(user.last_login_at) : '–'}</dd>
            <dt>Timezone</dt><dd>{meta?.timezone} (site time)</dd>
          </dl>
          <button className="btn secondary" style={{ alignSelf: 'flex-start' }} onClick={() => { logout(); nav('/'); }}>
            <LogOut size={16} /> Sign out
          </button>
        </div>

        <div className="card pad-lg stack">
          <h3 className="row"><KeyRound size={18} /> API access</h3>
          <p className="small muted">
            Everything this app does goes through the public REST API. Your session token is a signed HS256 JWT, valid for 12 hours.
            See the full reference at <a href="/docs">/docs</a>.
          </p>
          <div className="row">
            <input className="input mono small" readOnly value={token} aria-label="Bearer token" />
            <button className="btn secondary" onClick={() => { navigator.clipboard.writeText(token); toast('ok', 'Token copied'); }}>
              <Copy size={15} />
            </button>
          </div>
          <div className="code-block">{curl}</div>
          <div className="callout ok small">
            <ShieldCheck size={18} />
            <div>Send the request twice with the same <code>Idempotency-Key</code>: the second call returns the original booking with <code>Idempotent-Replayed: true</code>.</div>
          </div>
        </div>
      </div>
    </Content>
  );
}

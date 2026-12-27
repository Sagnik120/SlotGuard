import { LogOut, Save } from 'lucide-react';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { PageHead, Spinner } from '../../components/ui';
import { api } from '../../lib/api';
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

  return (
    <Content>
      <PageHead title="Profile" sub="Your account details." />
      <div className="grid" style={{ maxWidth: 640 }}>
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

      </div>
    </Content>
  );
}

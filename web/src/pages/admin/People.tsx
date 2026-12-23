import { ScrollText, ShieldCheck, Users } from 'lucide-react';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { ErrorState, PageHead } from '../../components/ui';
import { api } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { dateTime, initials, relative } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';

interface Person {
  id: number;
  email: string;
  name: string;
  role: string;
  is_demo: boolean;
  created_at: string;
  last_login_at: string | null;
  confirmed: number;
  upcoming: number;
  cancelled: number;
}
interface Audit {
  id: number;
  actor_id: number | null;
  actor_email: string | null;
  actor_name: string | null;
  action: string;
  target: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

const ACTION: Record<string, string> = {
  'config.update': 'changed runtime config',
  'booking.cancel': 'cancelled a booking',
  'conflicts.resolve': 'resolved conflicts',
  'outbox.requeue': 'requeued dead letters',
  'outbox.relay': 'ran the outbox relay',
  'holds.sweep': 'ran the hold sweeper',
  'space.create': 'created a space',
  'space.update': 'updated a space',
  'user.role': 'changed a role',
  'demo.reset': 'reset demo data',
};

export default function People() {
  useTitle('People & audit');
  const toast = useToast();
  const { user } = useAuth();
  const people = useLoad(() => api<Person[]>('/api/v1/admin/users'));
  const audit = useLoad(() => api<Audit[]>('/api/v1/admin/audit'), [], { pollMs: 10000 });

  const setRole = async (p: Person, role: string) => {
    try {
      await api(`/api/v1/admin/users/${p.id}`, { method: 'PATCH', body: { role } });
      toast('ok', `${p.name} is now ${role === 'admin' ? 'an admin' : 'a member'}`, 'Takes effect at their next sign-in (role is a signed token claim).');
      people.reload();
      audit.reload();
    } catch (e) {
      toast('bad', 'Could not change role', (e as Error).message);
    }
  };

  return (
    <Content wide>
      <PageHead title="People & audit" sub="Accounts, roles and booking activity, plus an append-only trail of every admin action." />
      <div className="grid g3" style={{ alignItems: 'start' }}>
        <div className="card span2">
          <div className="card-head"><h3><Users size={18} /> Accounts</h3><span className="tiny faint">{people.data?.length ?? 0} people</span></div>
          {people.error && <div className="card-body"><ErrorState error={people.error} onRetry={people.reload} /></div>}
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Person</th><th>Role</th><th className="right">Confirmed</th><th className="right">Upcoming</th><th className="right">Cancelled</th><th>Last sign-in</th></tr></thead>
              <tbody>
                {(people.data ?? []).map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="row">
                        <div className="avatar" style={{ width: 30, height: 30, fontSize: 11.5 }}>{initials(p.name)}</div>
                        <div>
                          <b>{p.name}</b> {p.is_demo && <span className="badge">demo</span>}
                          <div className="tiny faint">{p.email}</div>
                        </div>
                      </div>
                    </td>
                    <td>
                      <select className="select input sm" style={{ width: 110 }} value={p.role} disabled={p.id === user?.id} onChange={(e) => setRole(p, e.target.value)} aria-label={`Role of ${p.name}`}>
                        <option value="member">member</option>
                        <option value="admin">admin</option>
                      </select>
                    </td>
                    <td className="right">{p.confirmed}</td>
                    <td className="right">{p.upcoming}</td>
                    <td className="right">{p.cancelled}</td>
                    <td className="small muted">{p.last_login_at ? relative(p.last_login_at) : 'never'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h3><ScrollText size={18} /> Audit log</h3></div>
          <div className="card-body stack" style={{ maxHeight: 640, overflowY: 'auto' }}>
            {(audit.data ?? []).length === 0 && <p className="small muted">No admin actions yet.</p>}
            {(audit.data ?? []).map((a) => (
              <div key={a.id} className="row top" style={{ gap: 10 }}>
                <span className="stat-icon" style={{ width: 26, height: 26 }}><ShieldCheck size={13} /></span>
                <div className="grow">
                  <div className="small"><b>{a.actor_name ?? `user ${a.actor_id}`}</b> {ACTION[a.action] ?? a.action}{a.target ? <span className="faint"> · {a.target}</span> : null}</div>
                  <div className="mono tiny faint" style={{ wordBreak: 'break-all' }}>{JSON.stringify(a.details)}</div>
                  <div className="tiny faint" title={dateTime(a.created_at)}>{relative(a.created_at)}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Content>
  );
}

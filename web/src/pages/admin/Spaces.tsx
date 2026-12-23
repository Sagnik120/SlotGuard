import { Pencil, Plus } from 'lucide-react';
import { useState } from 'react';
import { Content } from '../../components/Shell';
import { useToast } from '../../components/Toast';
import { ErrorState, KindIcon, Modal, PageHead, Spinner, Toggle } from '../../components/ui';
import { api } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { duration, hhmm, hours, pretty } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { Space } from '../../lib/types';

type Draft = Omit<Space, 'id' | 'next_free_at' | 'free_now' | 'busy_today_pct'> & { id?: number };
const blank: Draft = {
  kind: 'room',
  name: '',
  capacity: 4,
  description: '',
  location: '',
  features: [],
  open_minute: 480,
  close_minute: 1260,
  max_minutes: 240,
  slot_minutes: 30,
  is_active: true,
};
const toMin = (v: string) => {
  const [h, m] = v.split(':').map(Number);
  return h * 60 + m;
};

export default function AdminSpaces() {
  useTitle('Spaces');
  const toast = useToast();
  const { meta, refreshMeta } = useAuth();
  const list = useLoad(() => api<Space[]>('/api/v1/admin/spaces'));
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    if (!draft) return;
    setBusy(true);
    const { id, ...body } = draft;
    try {
      if (id) await api(`/api/v1/admin/spaces/${id}`, { method: 'PATCH', body });
      else await api('/api/v1/admin/spaces', { body });
      toast('ok', id ? 'Space updated' : 'Space created', draft.name);
      setDraft(null);
      list.reload();
      refreshMeta();
    } catch (e) {
      toast('bad', 'Could not save', (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const quickToggle = async (s: Space, v: boolean) => {
    try {
      await api(`/api/v1/admin/spaces/${s.id}`, { method: 'PATCH', body: { is_active: v } });
      list.reload();
      toast('ok', v ? `${s.name} is bookable` : `${s.name} is closed to new bookings`, v ? undefined : 'Existing bookings stay. New requests get a clear rule error.');
    } catch (e) {
      toast('bad', 'Could not update', (e as Error).message);
    }
  };

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => (d ? { ...d, [k]: v } : d));
  const allDay = draft?.open_minute === null;

  return (
    <Content wide>
      <PageHead
        title="Spaces"
        sub="The catalog members book from. Opening hours, max length and slot size are booking rules, enforced server-side before any lock is taken."
        actions={<button className="btn primary" onClick={() => setDraft({ ...blank })}><Plus size={16} /> New space</button>}
      />
      {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
      <div className="card table-wrap">
        <table className="table">
          <thead><tr><th>Space</th><th>Location</th><th className="right">Capacity</th><th>Hours</th><th>Rules</th><th>Today</th><th>Bookable</th><th /></tr></thead>
          <tbody>
            {(list.data ?? []).map((s) => (
              <tr key={s.id}>
                <td>
                  <div className="row">
                    <KindIcon kind={s.kind} size={34} />
                    <div><b>{s.name}</b><div className="tiny faint">{meta?.kinds[s.kind] ?? s.kind} · #{s.id}</div></div>
                  </div>
                </td>
                <td className="small">{s.location}</td>
                <td className="right">{s.capacity}</td>
                <td className="small">{hours(s)}</td>
                <td className="small muted">{s.max_minutes ? `≤ ${duration(s.max_minutes)}` : 'no cap'} · {s.slot_minutes}m slots</td>
                <td className="small">{s.busy_today_pct ?? 0}% booked</td>
                <td><Toggle label="Bookable" checked={s.is_active} onChange={(v) => quickToggle(s, v)} /></td>
                <td className="right"><button className="btn ghost sm" onClick={() => setDraft({ ...s })}><Pencil size={14} /> Edit</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.data && <div className="center-pad"><Spinner lg /></div>}
      </div>

      {draft && (
        <Modal
          wide
          title={draft.id ? `Edit ${draft.name}` : 'New space'}
          onClose={() => setDraft(null)}
          footer={
            <>
              <button className="btn secondary" onClick={() => setDraft(null)}>Cancel</button>
              <button className="btn primary" onClick={save} disabled={busy || !draft.name.trim()}>{busy ? <Spinner /> : 'Save'}</button>
            </>
          }
        >
          <div className="grid g2">
            <div className="field">
              <label htmlFor="sp-name">Name</label>
              <input id="sp-name" className="input" value={draft.name} onChange={(e) => set('name', e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="sp-kind">Type</label>
              <select id="sp-kind" className="select input" value={draft.kind} onChange={(e) => set('kind', e.target.value)}>
                {Object.entries(meta?.kinds ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="sp-loc">Location</label>
              <input id="sp-loc" className="input" value={draft.location} onChange={(e) => set('location', e.target.value)} placeholder="Tower A · Floor 9" />
            </div>
            <div className="field">
              <label htmlFor="sp-cap">Capacity</label>
              <input id="sp-cap" className="input" type="number" min={1} value={draft.capacity} onChange={(e) => set('capacity', +e.target.value)} />
            </div>
            <div className="field span2">
              <label htmlFor="sp-desc">Description</label>
              <textarea id="sp-desc" className="input" value={draft.description} onChange={(e) => set('description', e.target.value)} />
            </div>
            <div className="field span2">
              <label htmlFor="sp-feat">Features (comma separated)</label>
              <input
                id="sp-feat"
                className="input"
                value={draft.features.join(', ')}
                onChange={(e) => set('features', e.target.value.split(',').map((f) => f.trim().toLowerCase().replace(/\s+/g, '_')).filter(Boolean))}
                placeholder="video_conf, whiteboard"
              />
              <span className="hint">{draft.features.map(pretty).join(' · ')}</span>
            </div>
            <div className="field">
              <label>Opening hours ({meta?.timezone})</label>
              <div className="row">
                <label className="row small" style={{ gap: 6 }}>
                  <input type="checkbox" checked={allDay} onChange={(e) => setDraft((d) => (d ? { ...d, open_minute: e.target.checked ? null : 480, close_minute: e.target.checked ? null : 1260 } : d))} /> 24 h
                </label>
                {!allDay && (
                  <>
                    <input type="time" className="input sm" value={hhmm(draft.open_minute)} onChange={(e) => set('open_minute', toMin(e.target.value))} aria-label="Opens" />
                    <span className="faint">to</span>
                    <input type="time" className="input sm" value={hhmm(draft.close_minute === 1440 ? 0 : draft.close_minute)} onChange={(e) => set('close_minute', toMin(e.target.value) || 1440)} aria-label="Closes" />
                  </>
                )}
              </div>
            </div>
            <div className="row" style={{ gap: 12 }}>
              <div className="field grow">
                <label htmlFor="sp-max">Max booking (minutes)</label>
                <input id="sp-max" className="input" type="number" min={15} step={15} value={draft.max_minutes ?? ''} placeholder="no cap" onChange={(e) => set('max_minutes', e.target.value ? +e.target.value : null)} />
              </div>
              <div className="field">
                <label htmlFor="sp-slot">Slot size</label>
                <select id="sp-slot" className="select input" value={draft.slot_minutes} onChange={(e) => set('slot_minutes', +e.target.value)}>
                  {[15, 30, 60].map((m) => <option key={m} value={m}>{m} min</option>)}
                </select>
              </div>
            </div>
            <label className="row small span2" style={{ gap: 10 }}>
              <Toggle label="Bookable" checked={draft.is_active} onChange={(v) => set('is_active', v)} /> Accepting new bookings
            </label>
          </div>
        </Modal>
      )}
    </Content>
  );
}

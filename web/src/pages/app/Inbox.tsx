import { Bell, CalendarCheck2, CalendarX2, Check, MoveRight, X } from 'lucide-react';
import { Content } from '../../components/Shell';
import { Empty, ErrorState, PageHead } from '../../components/ui';
import { api } from '../../lib/api';
import { dateShort, dateTime, range, relative } from '../../lib/format';
import { useLoad, useTitle } from '../../lib/hooks';
import type { InboxItem } from '../../lib/types';

const TOPIC = {
  'booking.confirmed': { icon: CalendarCheck2, label: 'Booking confirmed', tone: 'ok' },
  'booking.cancelled': { icon: CalendarX2, label: 'Booking cancelled', tone: 'bad' },
  'booking.rescheduled': { icon: MoveRight, label: 'Booking moved', tone: 'info' },
} as const;

export default function Inbox() {
  useTitle('Notifications');
  const items = useLoad(() => api<InboxItem[]>('/api/v1/me/notifications'), [], { pollMs: 5000 });

  return (
    <Content>
      <PageHead
        title="Notifications"
        sub="Every change to your bookings, with its delivery trail. Events are written in the same transaction as the booking, relayed at least once, and deduplicated so each is delivered once."
      />
      {items.error && <ErrorState error={items.error} onRetry={items.reload} />}
      {items.data && items.data.length === 0 && (
        <div className="card">
          <Empty icon={Bell} title="No notifications yet">Book something and watch its event move through the pipeline here.</Empty>
        </div>
      )}
      <div className="card">
        {(items.data ?? []).map((e) => {
          const t = TOPIC[e.topic as keyof typeof TOPIC] ?? { icon: Bell, label: e.topic, tone: 'info' };
          const I = t.icon;
          const consumerHandles = e.topic === 'booking.confirmed';
          return (
            <div key={e.id} className="booking-row" style={{ alignItems: 'flex-start' }}>
              <span className={`stat-icon ${t.tone}`} style={{ width: 38, height: 38 }}>
                <I size={18} />
              </span>
              <div className="grow stack sm">
                <div className="row between wrap">
                  <b>{t.label} · {e.title || e.space_name}</b>
                  <span className="tiny faint">{relative(e.created_at)}</span>
                </div>
                <div className="small muted">
                  {e.space_name} · {dateShort(e.start)}, {range(e.start, e.end)}
                </div>
                <div className="pipe">
                  <Step done label="Committed" at={e.created_at} />
                  <span className={`pipe-line${e.published_at ? ' done' : ''}`} />
                  {e.dead_at ? <Step bad label={`Dead-lettered after ${e.attempts} tries`} at={e.dead_at} /> : <Step done={!!e.published_at} label={e.published_at ? 'Published' : 'Queued'} at={e.published_at} />}
                  {consumerHandles && (
                    <>
                      <span className={`pipe-line${e.delivered_at ? ' done' : ''}`} />
                      <Step done={!!e.delivered_at} label={e.delivered_at ? 'Delivered' : 'Awaiting consumer'} at={e.delivered_at} />
                    </>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </Content>
  );
}

function Step({ done, bad, label, at }: { done?: boolean; bad?: boolean; label: string; at?: string | null }) {
  return (
    <span className={`pipe-step${done ? ' done' : ''}${bad ? ' bad' : ''}`} title={at ? dateTime(at) : undefined}>
      <i>{bad ? <X size={11} /> : done ? <Check size={11} /> : null}</i>
      {label}
    </span>
  );
}

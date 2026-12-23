import { Users } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { api, setAdmissionHandler } from '../lib/api';
import { Ring } from './charts';

interface Ticket {
  event: string;
  ticket: number;
  position: number;
  admitted: boolean;
  admission_token?: string | null;
  eta_seconds?: number | null;
  degraded: boolean;
}

/**
 * When the admin turns the waiting room on, booking writes answer 403 ADMISSION_REQUIRED.
 * The API client calls the handler registered here: we join the FIFO queue, show the
 * position, poll until admitted, and hand the signed admission token back for the retry.
 */
export function WaitingRoomHost() {
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [startPos, setStartPos] = useState(1);
  const resolver = useRef<((token: string) => void) | null>(null);

  useEffect(() => {
    setAdmissionHandler(
      () =>
        new Promise<string>((resolve, reject) => {
          resolver.current = resolve;
          (async () => {
            try {
              let t = await api<Ticket>('/api/v1/queue/bookings/join', { method: 'POST' });
              setStartPos(Math.max(1, t.position));
              setTicket(t);
              while (!t.admitted || !t.admission_token) {
                await new Promise((r) => setTimeout(r, 1000));
                t = await api<Ticket>(`/api/v1/queue/bookings/status?ticket=${t.ticket}`);
                setTicket(t);
              }
              await new Promise((r) => setTimeout(r, 500));
              setTicket(null);
              resolver.current?.(t.admission_token);
            } catch (e) {
              setTicket(null);
              reject(e);
            }
          })();
        }),
    );
    return () => setAdmissionHandler(null);
  }, []);

  if (!ticket) return null;
  const done = ticket.admitted ? 1 : 1 - ticket.position / Math.max(startPos, 1);
  return (
    <div className="overlay">
      <div className="modal" style={{ width: 420 }}>
        <div className="modal-body" style={{ textAlign: 'center', padding: 32 }}>
          <div style={{ display: 'grid', placeItems: 'center', marginBottom: 16 }}>
            <Ring pct={done} size={96} stroke={8}>
              {ticket.admitted ? '✓' : `#${ticket.position}`}
            </Ring>
          </div>
          <h2 className="row" style={{ justifyContent: 'center' }}>
            <Users size={20} /> {ticket.admitted ? "You're in" : "You're in line"}
          </h2>
          <p className="muted" style={{ marginTop: 8 }}>
            Demand is high right now, so bookings are admitted first-come, first-served.
            {!ticket.admitted && ticket.eta_seconds != null && <> Estimated wait: about {Math.ceil(ticket.eta_seconds)} s.</>}
          </p>
          <p className="tiny faint" style={{ marginTop: 14 }}>
            Ticket {ticket.ticket} · Your booking continues automatically. Refreshing keeps your place.
          </p>
        </div>
      </div>
    </div>
  );
}

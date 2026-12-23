import { Compass } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTitle } from '../lib/hooks';

export default function NotFound() {
  useTitle('Not found');
  return (
    <div className="not-found">
      <div>
        <div className="empty-icon" style={{ width: 64, height: 64, borderRadius: 18, background: 'var(--brand-50)', color: 'var(--brand)', display: 'grid', placeItems: 'center', margin: '0 auto 18px' }}>
          <Compass size={30} />
        </div>
        <h1>This page is fully booked</h1>
        <p className="muted" style={{ marginTop: 8 }}>
          Or it never existed. Either way, there is nothing at this address.
        </p>
        <div className="row" style={{ justifyContent: 'center', marginTop: 22 }}>
          <Link to="/" className="btn secondary">Home</Link>
          <Link to="/app" className="btn primary">Go to the app</Link>
        </div>
      </div>
    </div>
  );
}

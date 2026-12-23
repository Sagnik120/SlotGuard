import { addDays, countdown, dayKey, duration, hhmm, hours, initials, keyLabel, range, setTimezone, time } from '../lib/format';

describe('format', () => {
  beforeEach(() => setTimezone('Asia/Kolkata'));

  it('renders instants in the site timezone, not the browser one', () => {
    expect(time('2030-07-01T03:30:00Z')).toBe('09:00');
    expect(range('2030-07-01T03:30:00Z', '2030-07-01T05:00:00Z')).toBe('09:00 – 10:30');
    expect(dayKey('2030-06-30T20:00:00Z')).toBe('2030-07-01'); // already the next day in IST
    setTimezone('America/New_York');
    expect(dayKey('2030-06-30T20:00:00Z')).toBe('2030-06-30');
  });

  it('does calendar arithmetic on day keys across month and year ends', () => {
    expect(addDays('2030-01-31', 1)).toBe('2030-02-01');
    expect(addDays('2030-12-31', 1)).toBe('2031-01-01');
    expect(addDays('2030-03-01', -1)).toBe('2030-02-28');
    expect(keyLabel('2030-07-01', { weekday: 'short' })).toBe('Mon');
  });

  it('formats durations, hours and countdowns', () => {
    expect(duration(45)).toBe('45 min');
    expect(duration(90)).toBe('1 h 30 min');
    expect(duration(120)).toBe('2 h');
    expect(hhmm(480)).toBe('08:00');
    expect(hhmm(1440)).toBe('24:00');
    expect(hours({ open_minute: null, close_minute: null })).toBe('Open 24 hours');
    expect(hours({ open_minute: 540, close_minute: 1260 })).toBe('09:00 – 21:00');
    expect(countdown(125)).toBe('2:05');
    expect(countdown(-3)).toBe('0:00');
    expect(initials('Sagnik Chandra')).toBe('SC');
  });
});

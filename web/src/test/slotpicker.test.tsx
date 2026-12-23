import { fireEvent, render, screen } from '@testing-library/react';
import { SlotGrid, nextSelection } from '../components/SlotPicker';
import { setTimezone } from '../lib/format';
import type { Slot, SlotState } from '../lib/types';

setTimezone('Asia/Kolkata');

const mk = (states: SlotState[]): Slot[] =>
  states.map((state, i) => {
    const start = new Date(Date.UTC(2030, 6, 1, 3, 30) + i * 30 * 60000); // 09:00 IST + i*30m
    return { start: start.toISOString(), end: new Date(start.getTime() + 30 * 60000).toISOString(), state };
  });

describe('nextSelection', () => {
  const slots = mk(['free', 'free', 'free', 'booked', 'free', 'free']);

  it('picks, extends forwards and backwards, and clears', () => {
    let sel = nextSelection(slots, null, 1, 30, null);
    expect(sel).toEqual({ from: 1, to: 1 });
    sel = nextSelection(slots, sel, 2, 30, null);
    expect(sel).toEqual({ from: 1, to: 2 });
    sel = nextSelection(slots, sel, 0, 30, null);
    expect(sel).toEqual({ from: 0, to: 2 });
    expect(nextSelection(slots, { from: 1, to: 1 }, 1, 30, null)).toBeNull();
    expect(nextSelection(slots, { from: 0, to: 2 }, 1, 30, null)).toEqual({ from: 1, to: 1 });
  });

  it('never spans a taken slot and respects the max length', () => {
    expect(nextSelection(slots, { from: 1, to: 2 }, 4, 30, null)).toEqual({ from: 4, to: 4 });
    expect(nextSelection(slots, { from: 0, to: 0 }, 2, 30, 60)).toEqual({ from: 2, to: 2 });
    expect(nextSelection(slots, { from: 0, to: 0 }, 1, 30, 60)).toEqual({ from: 0, to: 1 });
  });

  it('ignores clicks on unavailable slots', () => {
    expect(nextSelection(slots, { from: 0, to: 0 }, 3, 30, null)).toEqual({ from: 0, to: 0 });
    expect(nextSelection(mk(['past', 'free']), null, 0, 30, null)).toBeNull();
  });
});

describe('SlotGrid', () => {
  it('renders site-timezone labels and only lets free slots be clicked', () => {
    const picks: number[] = [];
    render(<SlotGrid slots={mk(['free', 'booked', 'mine', 'held'])} sel={null} onPick={(i) => picks.push(i)} />);
    const free = screen.getByRole('button', { name: '09:00 free' });
    fireEvent.click(free);
    expect(picks).toEqual([0]);
    expect(screen.getByRole('button', { name: '09:30 taken' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '10:00 yours' })).toBeDisabled();
    expect(screen.getByRole('button', { name: '10:30 on hold' })).toBeDisabled();
  });

  it('shows a closed state for an empty day', () => {
    render(<SlotGrid slots={[]} sel={null} onPick={() => {}} />);
    expect(screen.getByText(/closed on this day/i)).toBeInTheDocument();
  });
});

import type { Slot } from '../lib/types';
import { time } from '../lib/format';

export type Selection = { from: number; to: number } | null;

const selectable = (s: Slot | undefined) => !!s && s.state === 'free';

/**
 * Click-to-extend range selection over a day's slots (pure, unit-tested).
 * First click picks one slot; a later click extends the range if every slot between is
 * free and the total stays within `maxMinutes`, otherwise it starts a new selection.
 * Clicking the only selected slot clears it.
 */
export function nextSelection(slots: Slot[], sel: Selection, i: number, slotMinutes: number, maxMinutes: number | null): Selection {
  if (!selectable(slots[i])) return sel;
  if (!sel) return { from: i, to: i };
  if (i >= sel.from && i <= sel.to) return sel.from === sel.to ? null : { from: i, to: i };
  const from = Math.min(sel.from, i);
  const to = Math.max(sel.to, i);
  const contiguous = slots.slice(from, to + 1).every(selectable);
  const withinMax = maxMinutes === null || (to - from + 1) * slotMinutes <= maxMinutes;
  return contiguous && withinMax ? { from, to } : { from: i, to: i };
}

const LABEL: Record<string, string> = { free: 'free', booked: 'taken', held: 'on hold', mine: 'yours', mine_held: 'your hold', past: 'past' };

export function SlotGrid({
  slots,
  sel,
  onPick,
  disabled,
}: {
  slots: Slot[];
  sel: Selection;
  onPick: (i: number) => void;
  disabled?: boolean;
}) {
  if (!slots.length) return <div className="empty small">Closed on this day.</div>;
  return (
    <div className="slot-grid" role="grid" aria-label="time slots">
      {slots.map((s, i) => {
        const selected = sel && i >= sel.from && i <= sel.to;
        return (
          <button
            key={s.start}
            className={`slot ${selected ? 'sel' : s.state}`}
            disabled={disabled || (s.state !== 'free' && !selected)}
            aria-pressed={!!selected}
            aria-label={`${time(s.start)} ${LABEL[s.state]}`}
            onClick={() => onPick(i)}
          >
            {time(s.start)}
            <small>{selected ? 'selected' : LABEL[s.state]}</small>
          </button>
        );
      })}
    </div>
  );
}

export function SlotLegend() {
  return (
    <div className="legend">
      <span><i /> Free</span>
      <span><i className="sel" /> Selected</span>
      <span><i className="mine" /> Yours</span>
      <span><i className="held" /> On hold</span>
      <span><i className="booked" /> Taken</span>
    </div>
  );
}

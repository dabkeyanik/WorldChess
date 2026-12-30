import React, { useState } from 'react';
import './TimeControlPicker.css';

/** The clocks a game can be created or searched with: [value, label, family]. */
export const TIME_CONTROLS: ReadonlyArray<readonly [string, string, string]> = [
  ['180+0', '3 min', 'Blitz'], ['300+0', '5 min', 'Blitz'],
  ['600+0', '10 min', 'Rapid'], ['900+0', '15 min', 'Rapid'],
  ['900+10', '15 + 10', 'Classical'], ['1800+0', '30 min', 'Classical'],
];
/** No clock at all. Only friend games offer it; the server refuses it elsewhere. */
export const UNTIMED = '0+0';
const FAMILIES = ['Blitz', 'Rapid', 'Classical'] as const;
const TIME_CONTROL_KEY = 'worldchess_time_control';
const DEFAULT_TIME_CONTROL = '900+0';

/** "15 min", "15 + 10", or "Untimed". */
export const formatClock = (timeSeconds: number, incrementSeconds: number) =>
  timeSeconds === 0 ? 'Untimed'
    : `${Math.round(timeSeconds / 60)}${incrementSeconds ? ` + ${incrementSeconds}` : ' min'}`;

const parse = (value: string) => value.split('+').map(Number) as [number, number];

/** The chosen clock, remembered across visits. */
export function useTimeControl() {
  const [value, setValue] = useState(() => {
    try {
      const saved = localStorage.getItem(TIME_CONTROL_KEY);
      return saved && (saved === UNTIMED || TIME_CONTROLS.some(([v]) => v === saved)) ? saved : DEFAULT_TIME_CONTROL;
    } catch { return DEFAULT_TIME_CONTROL; }
  });
  const choose = (next: string) => {
    setValue(next);
    try { localStorage.setItem(TIME_CONTROL_KEY, next); } catch { /* private mode */ }
  };
  const [timeSeconds, incrementSeconds] = parse(value);
  // Modes without an untimed option (queues, public games) fall back to the default.
  const timedValue = value === UNTIMED ? DEFAULT_TIME_CONTROL : value;
  const [timedSeconds, timedIncrementSeconds] = parse(timedValue);
  return { value, choose, timeSeconds, incrementSeconds, timedValue, timedSeconds, timedIncrementSeconds };
}

interface Props {
  value: string;
  onChange: (value: string) => void;
  /** Shown above the options; says what the clock affects in this mode. */
  note?: string;
  /** Adds an "Untimed" option after the clocks (friend games only). */
  allowUntimed?: boolean;
}

/** The six clocks in three columns (Blitz, Rapid, Classical); one is always selected. */
const TimeControlPicker: React.FC<Props> = ({ value, onChange, note, allowUntimed }) => (
  <div className="time-picker" role="radiogroup" aria-label="Time control">
    <div className="time-picker-head"><span>Time control</span>{note && <small>{note}</small>}</div>
    <div className="time-picker-grid">
      {FAMILIES.map(family => (
        <div key={family} className="time-picker-family">
          <small>{family}</small>
          {TIME_CONTROLS.filter(([, , f]) => f === family).map(([v, label]) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={value === v}
              className={value === v ? 'is-active' : ''}
              onClick={() => onChange(v)}
            >{label}</button>
          ))}
        </div>
      ))}
    </div>
    {allowUntimed && (
      <button
        type="button"
        role="radio"
        aria-checked={value === UNTIMED}
        className={`time-picker-untimed${value === UNTIMED ? ' is-active' : ''}`}
        onClick={() => onChange(UNTIMED)}
      >∞ Untimed · no clock</button>
    )}
  </div>
);

export default TimeControlPicker;

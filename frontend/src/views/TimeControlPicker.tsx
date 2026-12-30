import React, { useState } from 'react';

/** The clocks a game can be created or searched with: [value, label, family]. */
export const TIME_CONTROLS: ReadonlyArray<readonly [string, string, string]> = [
  ['180+0', '3 min', 'Blitz'], ['300+0', '5 min', 'Blitz'],
  ['600+0', '10 min', 'Rapid'], ['900+0', '15 min', 'Rapid'],
  ['900+10', '15 + 10', 'Classical'], ['1800+0', '30 min', 'Classical'],
];
const FAMILIES = ['Blitz', 'Rapid', 'Classical'] as const;
const TIME_CONTROL_KEY = 'worldchess_time_control';
const DEFAULT_TIME_CONTROL = '900+0';

/** "15 min" or "15 + 10". */
export const formatClock = (timeSeconds: number, incrementSeconds: number) =>
  `${Math.round(timeSeconds / 60)}${incrementSeconds ? ` + ${incrementSeconds}` : ' min'}`;

/** The chosen clock, remembered across visits. */
export function useTimeControl() {
  const [value, setValue] = useState(() => {
    try {
      const saved = localStorage.getItem(TIME_CONTROL_KEY);
      return saved && TIME_CONTROLS.some(([v]) => v === saved) ? saved : DEFAULT_TIME_CONTROL;
    } catch { return DEFAULT_TIME_CONTROL; }
  });
  const choose = (next: string) => {
    setValue(next);
    try { localStorage.setItem(TIME_CONTROL_KEY, next); } catch { /* private mode */ }
  };
  const [timeSeconds, incrementSeconds] = value.split('+').map(Number);
  return { value, choose, timeSeconds, incrementSeconds };
}

interface Props {
  value: string;
  onChange: (value: string) => void;
  /** Shown above the options; says what the clock affects in this mode. */
  note?: string;
}

/** The six clocks in three columns (Blitz, Rapid, Classical); one is always selected. */
const TimeControlPicker: React.FC<Props> = ({ value, onChange, note }) => (
  <div className="time-picker">
    <div className="time-picker-head"><span>Time control</span>{note && <small>{note}</small>}</div>
    <div className="time-picker-grid" role="radiogroup" aria-label="Time control">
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
  </div>
);

export default TimeControlPicker;

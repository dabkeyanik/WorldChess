import { memo, useEffect, useState } from 'react';

interface GameClockProps {
  /** The server's latest reading for this side, in seconds. */
  serverSeconds: number;
  /** Counting down now: this side is to move in a live, timed game. */
  running: boolean;
  active: boolean;
  untimed: boolean;
}

const formatTime = (s: number): string => {
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return `${m}:${sec.toString().padStart(2, '0')}`;
};

/**
 * One side's clock. It ticks on its own, so the countdown redraws only this
 * element, not the whole board ten times a second.
 */
function GameClock({ serverSeconds, running, active, untimed }: GameClockProps) {
  const [seconds, setSeconds] = useState(serverSeconds);

  // The server is authoritative, but never let a late reading jump the
  // display back up mid-countdown.
  useEffect(() => {
    setSeconds(previous => Math.min(previous, serverSeconds));
  }, [serverSeconds]);

  useEffect(() => {
    if (!running || untimed) return;
    const id = setInterval(() => setSeconds(previous => Math.max(0, previous - 0.1)), 100);
    return () => clearInterval(id);
  }, [running, untimed]);

  return (
    <div className={`clock${active ? ' clock-active' : ''}${seconds < 60 && !untimed ? ' clock-low' : ''}${
      seconds < 10 && running && !untimed ? ' clock-critical' : ''}`}>
      {untimed ? '∞' : formatTime(seconds)}
    </div>
  );
}

export default memo(GameClock);

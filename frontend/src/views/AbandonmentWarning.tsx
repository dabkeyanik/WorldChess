import { memo, useEffect, useState } from 'react';

const WARN_AFTER_SECONDS = 45;
const FORFEIT_AFTER_SECONDS = 300;

/**
 * "Opponent disconnected" notice with its forfeit countdown. It keeps its own
 * one-second timer, so the countdown no longer redraws the whole board.
 */
function AbandonmentWarning({ opponentLastActive }: { opponentLastActive?: number | null }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(id);
  }, []);

  const awayFor = opponentLastActive ? Math.max(0, now - opponentLastActive) : 0;
  if (awayFor < WARN_AFTER_SECONDS) return null;
  const remaining = Math.max(0, FORFEIT_AFTER_SECONDS - awayFor);
  const clock = `${Math.floor(remaining / 60)}:${Math.floor(remaining % 60).toString().padStart(2, '0')}`;
  return (
    <div className="abandonment-warning" role="status">
      <span className="abandonment-warning-dot" />
      <div>
        <strong>Opponent disconnected</strong>
        <span>Game forfeits in {clock} unless they return.</span>
      </div>
    </div>
  );
}

export default memo(AbandonmentWarning);

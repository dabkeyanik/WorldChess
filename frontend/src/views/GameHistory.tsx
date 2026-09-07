import React, { useEffect, useState } from 'react';
import { authApi, GameHistoryEntry } from '../services/authApi';
import './GameHistory.css';
import UiIcon from './UiIcon';

interface GameHistoryProps {
  token: string;
  onClose: () => void;
}

function _ago(ts: number): string {
  const diff = Math.floor(Date.now() / 1000 - ts);
  if (diff < 60)  return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

const GameHistory: React.FC<GameHistoryProps> = ({ token, onClose }) => {
  const [games, setGames] = useState<GameHistoryEntry[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    authApi.getMyGames(token)
      .then(setGames)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token]);

  return (
    <div className="gh-overlay" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="gh-modal">
        <div className="arena-modal-art arena-modal-art--network"><span>MATCH ARCHIVE</span></div>
        <div className="gh-header">
          <h2 className="gh-title">Game History</h2>
          <button className="gh-close" onClick={onClose} aria-label="Close"><UiIcon name="close" /></button>
        </div>

        {loading ? (
          <p className="gh-empty">Loading...</p>
        ) : games.length === 0 ? (
          <p className="gh-empty">No ranked games played yet.</p>
        ) : (
          <div className="gh-list">
            {games.map(g => (
              <div key={g.id} className={`gh-row gh-row--${g.outcome}`}>
                <span className={`gh-outcome gh-outcome--${g.outcome}`}>
                  {g.outcome === 'win' ? 'W' : g.outcome === 'loss' ? 'L' : 'D'}
                </span>
                <span className="gh-opponent">vs {g.opponent}</span>
                <span className={`gh-color gh-color--${g.color}`} aria-label={`Played ${g.color}`} />
                <span className={`gh-change ${g.change !== null && g.change >= 0 ? 'gh-change--pos' : 'gh-change--neg'}`}>
                  {g.change !== null ? (g.change >= 0 ? `+${g.change}` : `${g.change}`) : '—'}
                </span>
                <span className="gh-rating">
                  {g.rating_before !== null ? `${g.rating_before} → ${g.rating_after}` : '—'}
                </span>
                <span className="gh-time">{_ago(g.played_at)}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export default GameHistory;

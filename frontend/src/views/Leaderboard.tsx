import React, { useEffect, useState } from 'react';
import { gameAPI } from '../services/api';
import './Leaderboard.css';
import UiIcon from './UiIcon';
import useEscapeToClose from './useEscapeToClose';

interface LeaderboardEntry {
  rank: number;
  id: string;
  username: string;
  rating: number;
  rd: number;
}

interface LeaderboardProps {
  currentUserId?: string;
  onClose: () => void;
}

const Leaderboard: React.FC<LeaderboardProps> = ({ currentUserId, onClose }) => {
  useEscapeToClose(onClose);
  const [entries, setEntries] = useState<LeaderboardEntry[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    gameAPI.getLeaderboard()
      .then(setEntries)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="lb-overlay" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="lb-modal">
        <div className="arena-modal-art arena-modal-art--network"><span>GLOBAL RANKING</span></div>
        <div className="lb-header">
          <h2 className="lb-title">Leaderboard</h2>
          <button className="lb-close" onClick={onClose} aria-label="Close"><UiIcon name="close" /></button>
        </div>
        {loading ? (
          <p className="lb-loading">Loading...</p>
        ) : entries.length === 0 ? (
          <p className="lb-empty">No ranked games played yet.</p>
        ) : (
          <>
            <div className="lb-col-header">
              <span className="lb-rank-h">#</span>
              <span className="lb-username-h">Player</span>
              <span className="lb-rating-h">Rating</span>
              <span className="lb-rd-h">±RD</span>
            </div>
            <div className="lb-list">
              {entries.map(e => (
                <div key={e.id} className={`lb-row${e.id === currentUserId ? ' lb-row--me' : ''}`}>
                  <span className="lb-rank">#{e.rank}</span>
                  <span className="lb-username">{e.username}{e.id === currentUserId ? ' ★' : ''}</span>
                  <span className="lb-rating">{e.rating}</span>
                  <span className="lb-rd">±{e.rd}</span>
                </div>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default Leaderboard;

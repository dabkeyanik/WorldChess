import React, { useState, useEffect } from 'react';
import { GameSession } from '../types/game';
import { COUNTRY_DESCRIPTIONS } from '../utils/countryDescriptions';
import { gameAPI } from '../utils/api';
import './BanPhase.css';

interface BanPhaseProps {
  session: GameSession;
  playerColor: 'white' | 'black';
  playerId: string;
}

const BanPhase: React.FC<BanPhaseProps> = ({ session, playerColor, playerId }) => {
  const [countries, setCountries] = useState<string[]>([]);
  const [selected, setSelected] = useState('');

  useEffect(() => {
    gameAPI.getCountries().then(setCountries).catch(() => {});
  }, []);
  const [submitted, setSubmitted] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const myBan = playerColor === 'white' ? session.white_ban : session.black_ban;
  const oppBan = playerColor === 'white' ? session.black_ban : session.white_ban;
  const oppName = playerColor === 'white' ? session.black_username : session.white_username;

  const handleSubmit = async () => {
    if (!selected || loading) return;
    setLoading(true);
    setError('');
    try {
      await gameAPI.submitBan(session.session_id, playerColor, selected, playerId);
      setSubmitted(true);
    } catch (err: any) {
      setError(err?.response?.data?.detail ?? 'Failed to submit ban');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="ban-phase">
      <h2 className="ban-title">Ban Phase</h2>
      <p className="ban-subtitle">
        Pick one country to remove from the pool. You and your opponent will each be randomly assigned a country from what remains.
      </p>

      <div className="ban-players">
        <div className="ban-player">
          <span className="ban-player-label">You ({playerColor})</span>
          {myBan ? (
            <span className="ban-pill ban-pill--mine">
              {COUNTRY_DESCRIPTIONS[myBan]
                ? `${COUNTRY_DESCRIPTIONS[myBan].emoji} ${COUNTRY_DESCRIPTIONS[myBan].name}`
                : myBan} banned
            </span>
          ) : (
            <span className="ban-pill ban-pill--pending">Choosing...</span>
          )}
        </div>
        <div className="ban-player">
          <span className="ban-player-label">{oppName ?? 'Opponent'}</span>
          {oppBan ? (
            <span className="ban-pill ban-pill--opp">
              {COUNTRY_DESCRIPTIONS[oppBan]
                ? `${COUNTRY_DESCRIPTIONS[oppBan].emoji} ${COUNTRY_DESCRIPTIONS[oppBan].name}`
                : oppBan} banned
            </span>
          ) : (
            <span className="ban-pill ban-pill--pending">Choosing...</span>
          )}
        </div>
      </div>

      {!myBan && !submitted && (
        <div className="ban-picker">
          <div className="ban-grid">
            {countries.map(c => {
              const desc = COUNTRY_DESCRIPTIONS[c];
              return (
                <button
                  key={c}
                  className={`ban-option${selected === c ? ' ban-option--selected' : ''}`}
                  onClick={() => setSelected(c)}
                >
                  <span className="ban-option-emoji">{desc?.emoji}</span>
                  <span className="ban-option-name">{desc?.name ?? c}</span>
                </button>
              );
            })}
          </div>
          {error && <p className="ban-error">{error}</p>}
          <button
            className="ban-submit-btn"
            onClick={handleSubmit}
            disabled={!selected || loading}
          >
            {loading ? '...' : selected ? `Ban ${COUNTRY_DESCRIPTIONS[selected]?.name ?? selected}` : 'Select a country to ban'}
          </button>
        </div>
      )}

      {(myBan || submitted) && !oppBan && (
        <p className="ban-waiting">⏳ Waiting for opponent to ban...</p>
      )}
    </div>
  );
};

export default BanPhase;

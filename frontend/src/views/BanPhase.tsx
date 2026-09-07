import React, { useState, useEffect } from 'react';
import { GameSession } from '../models/game';
import { COUNTRY_DESCRIPTIONS } from '../models/countryDescriptions';
import { gameAPI } from '../services/api';
import './BanPhase.css';
import CountryFlag from './CountryFlag';
import UiIcon from './UiIcon';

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
      <header className="ban-hero">
        <span className="ban-kicker">Arena protocol · Stage one</span>
        <h2 className="ban-title">Shape the battlefield</h2>
      </header>
      <p className="ban-subtitle">
        Pick one country to remove from the pool. You and your opponent will each be randomly assigned a country from what remains.
      </p>

      <div className="ban-players">
        <div className="ban-player">
          <span className="ban-player-label">You ({playerColor})</span>
          {myBan ? (
            <span className="ban-pill ban-pill--mine">
              <CountryFlag country={myBan} size="sm" /> {COUNTRY_DESCRIPTIONS[myBan]?.name ?? myBan} removed
            </span>
          ) : (
            <span className="ban-pill ban-pill--pending">Choosing...</span>
          )}
        </div>
        <div className="ban-player">
          <span className="ban-player-label">{oppName ?? 'Opponent'}</span>
          {oppBan ? (
            <span className="ban-pill ban-pill--opp">
              <CountryFlag country={oppBan} size="sm" /> {COUNTRY_DESCRIPTIONS[oppBan]?.name ?? oppBan} removed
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
                  <CountryFlag country={c} size="lg" />
                  <span className="ban-option-copy"><span className="ban-option-name">{desc?.name ?? c}</span><small>{desc?.rules.length ?? 0} active rules</small></span>
                  <span className="ban-option-mark"><UiIcon name={selected === c ? 'check' : 'close'} size={13} /></span>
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
        <div className="ban-waiting"><span className="ban-waiting-orbit" /><div><strong>Selection encrypted</strong><span>Waiting for your opponent's decision</span></div></div>
      )}
    </div>
  );
};

export default BanPhase;

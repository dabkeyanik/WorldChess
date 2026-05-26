/**Lobby screen component */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { GameSession } from '../types/game';
import { gameAPI } from '../utils/api';
import { COUNTRY_DESCRIPTIONS } from '../utils/countryDescriptions';
import './LobbyScreen.css';

interface LobbyEntry {
  session_id: string;
  created_at: number;
}

interface LobbyScreenProps {
  session: GameSession | null;
  playerId: string;
  playerColor: 'white' | 'black' | null;
  isSpectator: boolean;
  isQueueing: boolean;
  onCreateSession: () => void;
  onCreatePublicSession: () => void;
  onCreateBotGame: (difficulty: 'easy' | 'medium' | 'hard') => void;
  onJoinSession: (sessionId: string) => void;
  onQuickMatch: () => void;
  onCancelQueue: () => void;
  onCancelSession: () => void;
  onReady: (country: string) => void;
  onUnready: () => void;
}

const CountryCard: React.FC<{ country: string }> = ({ country }) => {
  const desc = COUNTRY_DESCRIPTIONS[country];
  if (!desc) return null;
  return (
    <div className="country-card">
      <strong>{desc.emoji} {desc.name}</strong>
      <ul>
        {desc.rules.map((rule, i) => (
          <li key={i}>{rule}</li>
        ))}
      </ul>
    </div>
  );
};

const CountrySelector: React.FC<{
  value: string;
  countries: string[];
  onChange: (c: string) => void;
  disabled?: boolean;
}> = ({ value, countries, onChange, disabled }) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const desc = COUNTRY_DESCRIPTIONS[value];

  return (
    <div className="country-selector" ref={ref}>
      <button
        type="button"
        className="cs-btn"
        onClick={() => !disabled && setOpen(o => !o)}
        disabled={disabled}
      >
        <span className="cs-emoji">{desc?.emoji}</span>
        <span className="cs-name">{desc?.name ?? value}</span>
        <span className="cs-arrow">{open ? '▲' : '▼'}</span>
      </button>
      {open && (
        <div className="cs-dropdown">
          {countries.map(c => {
            const d = COUNTRY_DESCRIPTIONS[c];
            return (
              <button
                key={c}
                type="button"
                className={`cs-option${c === value ? ' cs-selected' : ''}`}
                onClick={() => { onChange(c); setOpen(false); }}
              >
                <span className="cs-emoji">{d?.emoji}</span>
                <span className="cs-name">{d?.name ?? c}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

const LobbyScreen: React.FC<LobbyScreenProps> = ({
  session,
  playerColor,
  isSpectator,
  isQueueing,
  onCreateSession,
  onCreatePublicSession,
  onCreateBotGame,
  onJoinSession,
  onQuickMatch,
  onCancelQueue,
  onCancelSession,
  onReady,
  onUnready,
}) => {
  const [difficulty, setDifficulty] = useState<'easy' | 'medium' | 'hard'>('medium');
  const [countries, setCountries] = useState<string[]>([]);
  const [sessionIdInput, setSessionIdInput] = useState('');
  const [myChoice, setMyChoice] = useState('');
  const [isRandom, setIsRandom] = useState(false);
  const [isReady, setIsReady] = useState(false);
  const [initialized, setInitialized] = useState(false);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);
  const [showBrowse, setShowBrowse] = useState(false);
  const [lobbyList, setLobbyList] = useState<LobbyEntry[]>([]);
  const [showPrivate, setShowPrivate] = useState(false);

  useEffect(() => {
    gameAPI.getCountries()
      .then(list => { setCountries(list); })
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  // Set a default choice once countries are available
  useEffect(() => {
    if (initialized || countries.length === 0) return;
    setMyChoice(countries[0]);
    setInitialized(true);
  }, [countries, initialized]);

  const fetchLobby = useCallback(() => {
    gameAPI.getLobby().then(setLobbyList).catch(() => {});
  }, []);

  useEffect(() => {
    if (!showBrowse) return;
    fetchLobby();
    const id = setInterval(fetchLobby, 4000);
    return () => clearInterval(id);
  }, [showBrowse, fetchLobby]);

  // Sync ready state from session (e.g. if opponent un-readies which might reset ours on next poll)
  const myReadyFromSession = playerColor === 'white' ? session?.white_ready : session?.black_ready;
  useEffect(() => {
    if (myReadyFromSession !== undefined) setIsReady(myReadyFromSession);
  }, [myReadyFromSession]);

  const unreadyIfReady = () => {
    if (isReady) {
      setIsReady(false);
      onUnready();
    }
  };

  const handleChoiceChange = (country: string) => {
    setMyChoice(country);
    unreadyIfReady();
  };

  const handleToggleRandom = () => {
    const next = !isRandom;
    setIsRandom(next);
    if (!next && !myChoice && countries[0]) setMyChoice(countries[0]);
    unreadyIfReady();
  };

  const handleRandomizeSpecific = () => {
    const pick = countries[Math.floor(Math.random() * countries.length)];
    handleChoiceChange(pick);
  };

  const handleReady = () => {
    const country = isRandom ? 'RANDOM' : (myChoice || countries[0]);
    setIsReady(true);
    onReady(country);
  };

  const handleUnready = () => {
    setIsReady(false);
    onUnready();
  };

  const bothConnected = !!(session?.white_player_id && session?.black_player_id);
  const opponentReady = playerColor === 'white' ? session?.black_ready : session?.white_ready;
  const myChoiceSet = isRandom || !!myChoice;

  const handleCopyLink = async () => {
    const link = `${window.location.origin}?session=${session?.session_id}`;
    try {
      await navigator.clipboard.writeText(link);
    } catch {
      prompt('Copy this link:', link);
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  if (loading) return <div className="lobby">Loading...</div>;

  return (
    <div className="lobby">
      {!session ? (
        <div className="lobby-section">
          <h2>World Chess</h2>

          {/* ── Quick Match ─────────────────────────────────────── */}
          {isQueueing ? (
            <div className="qm-searching">
              <span className="qm-spinner" />
              <span className="qm-label">Searching for an opponent...</span>
              <button className="btn btn-secondary qm-cancel" onClick={onCancelQueue}>
                Cancel
              </button>
            </div>
          ) : (
            <button onClick={onQuickMatch} className="btn btn-primary qm-btn">
              ⚔ Find a Game
            </button>
          )}

          <div className="or-divider">OR</div>

          {/* ── Browse open games ────────────────────────────────── */}
          <div className="browse-section">
            <button
              className="btn btn-secondary browse-toggle"
              onClick={() => setShowBrowse(v => !v)}
            >
              {showBrowse ? '▲' : '▼'} Browse Open Games
              {lobbyList.length > 0 && !showBrowse && (
                <span className="browse-badge">{lobbyList.length}</span>
              )}
            </button>

            {showBrowse && (
              <div className="browse-list">
                <button
                  className="btn btn-secondary browse-create-btn"
                  onClick={onCreatePublicSession}
                >
                  + Create Public Game
                </button>
                {lobbyList.length === 0 ? (
                  <p className="browse-empty">No open games right now</p>
                ) : (
                  lobbyList.map(entry => (
                    <div key={entry.session_id} className="browse-entry">
                      <span className="browse-entry-id">
                        #{entry.session_id.slice(0, 8)}
                      </span>
                      <span className="browse-entry-status">Waiting for player</span>
                      <button
                        className="btn btn-primary browse-join-btn"
                        onClick={() => onJoinSession(entry.session_id)}
                      >
                        Join
                      </button>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>

          <div className="or-divider">OR</div>

          {/* ── Private / Bot ────────────────────────────────────── */}
          <div className="private-section">
            <button
              className="btn btn-secondary browse-toggle"
              onClick={() => setShowPrivate(v => !v)}
            >
              {showPrivate ? '▲' : '▼'} Private Game / vs Bot
            </button>

            {showPrivate && (
              <div className="private-inner">
                <button onClick={onCreateSession} className="btn btn-secondary">
                  Create Private Game
                </button>
                <div className="bot-game-row">
                  <select
                    className="difficulty-select"
                    value={difficulty}
                    onChange={e => setDifficulty(e.target.value as 'easy' | 'medium' | 'hard')}
                  >
                    <option value="easy">Easy</option>
                    <option value="medium">Medium</option>
                    <option value="hard">Hard</option>
                  </select>
                  <button onClick={() => onCreateBotGame(difficulty)} className="btn btn-secondary">
                    🤖 vs Bot
                  </button>
                </div>
                <div className="join-section">
                  <input
                    type="text"
                    placeholder="Enter session ID or paste link"
                    value={sessionIdInput}
                    onChange={e => setSessionIdInput(e.target.value.trim())}
                    onKeyDown={e => e.key === 'Enter' && sessionIdInput && onJoinSession(sessionIdInput)}
                  />
                  <button
                    onClick={() => onJoinSession(sessionIdInput)}
                    className="btn btn-secondary"
                    disabled={!sessionIdInput}
                  >
                    Join by ID
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="how-to-play">
            <p className="how-to-play-title">How it works</p>
            <ul>
              <li>The game ends when a king is <strong>captured</strong> — not on checkmate</li>
              <li>You are <strong>allowed to move into check</strong> — your opponent must actually take your king to win</li>
              <li>Each country has unique rules that change how pieces move, capture, or interact</li>
            </ul>
            <p className="how-to-play-tip">Tip: always keep an eye on your king — one unguarded move and it can be taken immediately</p>
          </div>
        </div>
      ) : (
        <div className="lobby-section">
          <h2>Game Lobby</h2>

          <div className="session-info">
            <div className="session-link-row">
              <code>{session.session_id}</code>
              <button
                type="button"
                className={`copy-link-btn${copied ? ' copy-link-btn--copied' : ''}`}
                onClick={handleCopyLink}
              >
                {copied ? '✓ Copied!' : '🔗 Copy Link'}
              </button>
            </div>
            <p>
              ⬜ White: {session.white_player_id ? (session.bot_color === 'white' ? '🤖 Bot' : '✓ Connected') : '⏳ Waiting...'}
              &nbsp;&nbsp;|&nbsp;&nbsp;
              ⬛ Black: {session.black_player_id ? (session.bot_color === 'black' ? '🤖 Bot' : '✓ Connected') : '⏳ Waiting...'}
            </p>
            {isSpectator && <p><strong>👁 Spectating</strong></p>}
          </div>

          {!isSpectator && session.status === 'waiting' && (
            <button
              type="button"
              className="btn btn-secondary cancel-session-btn"
              onClick={onCancelSession}
            >
              ✕ Leave & Cancel Game
            </button>
          )}

          {!isSpectator && playerColor && countries.length > 0 && (
            <div className="country-pick-section">
              {/* My pick */}
              <div className="my-pick">
                <label className="pick-label">
                  Your country&nbsp;
                  <span className="color-badge">{playerColor === 'white' ? '⬜ White' : '⬛ Black'}</span>
                </label>

                {!isRandom ? (
                  <>
                    <div className="pick-row">
                      <CountrySelector
                        value={myChoice}
                        countries={countries}
                        onChange={handleChoiceChange}
                        disabled={isReady}
                      />
                      {!isReady && (
                        <button
                          className="btn btn-secondary random-btn"
                          onClick={handleRandomizeSpecific}
                          title="Pick a random specific country (you'll see which one)"
                        >
                          🎲
                        </button>
                      )}
                    </div>
                    {!isReady && (
                      <button
                        className="btn random-toggle-btn"
                        onClick={handleToggleRandom}
                      >
                        🎲 Go Random (secret — both must choose Random)
                      </button>
                    )}
                  </>
                ) : (
                  <>
                    <div className="random-chosen">
                      <span className="random-lock-icon">🎲</span>
                      <span>You're going <strong>Random</strong> — country revealed at game start</span>
                    </div>
                    {!isReady && (
                      <button
                        className="btn random-toggle-btn random-toggle-active"
                        onClick={handleToggleRandom}
                      >
                        ↩ Pick a specific country instead
                      </button>
                    )}
                  </>
                )}

                {/* Fixed-height wrapper prevents lobby from shifting when card content changes */}
                {!isRandom && (
                  <div className="country-card-wrap">
                    {myChoice && <CountryCard country={myChoice} />}
                  </div>
                )}
              </div>

              {/* Opponent status — no country info shown */}
              <div className="opponent-status">
                <label className="pick-label">
                  Opponent&nbsp;
                  <span className="color-badge">{playerColor === 'white' ? '⬛ Black' : '⬜ White'}</span>
                </label>
                {!bothConnected ? (
                  <p className="pick-waiting">⏳ Waiting for opponent to join...</p>
                ) : session.bot_color ? (
                  <p className="opponent-ready">🤖 Bot (auto-picks on ready)</p>
                ) : opponentReady ? (
                  <p className="opponent-ready">✅ Ready</p>
                ) : (
                  <p className="pick-waiting">⏳ Choosing...</p>
                )}
              </div>

              {/* Ready button */}
              {bothConnected && (
                <div className="ready-section">
                  {!isReady ? (
                    <button
                      className="btn btn-primary ready-btn"
                      onClick={handleReady}
                      disabled={!myChoiceSet}
                    >
                      ✅ I'm Ready
                    </button>
                  ) : (
                    <div className="ready-state">
                      <span className="ready-label">✅ You're ready!</span>
                      <button className="btn btn-secondary unready-btn" onClick={handleUnready}>
                        Change my choice
                      </button>
                    </div>
                  )}
                  {isReady && !opponentReady && (
                    <p className="pick-waiting" style={{ marginTop: '8px' }}>
                      ⏳ Waiting for opponent to ready up...
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          {isSpectator && (
            <p className="waiting-text">You are spectating. Waiting for players to start.</p>
          )}
        </div>
      )}
    </div>
  );
};

export default LobbyScreen;

/**Lobby screen component */

import React, { useState, useEffect } from 'react';
import { GameSession } from '../types/game';
import { gameAPI } from '../utils/api';
import './LobbyScreen.css';

interface LobbyScreenProps {
  session: GameSession | null;
  playerId: string;
  playerColor: 'white' | 'black' | null;
  onCreateSession: () => void;
  onJoinSession: (sessionId: string) => void;
  onStartGame: (whiteCountry: string, blackCountry: string) => void;
}

const LobbyScreen: React.FC<LobbyScreenProps> = ({
  session,
  playerId,
  playerColor,
  onCreateSession,
  onJoinSession,
  onStartGame,
}) => {
  const [countries, setCountries] = useState<string[]>([]);
  const [sessionIdInput, setSessionIdInput] = useState('');
  const [whiteCountry, setWhiteCountry] = useState('');
  const [blackCountry, setBlackCountry] = useState('');
  const [loading, setLoading] = useState(true);
  const [currentSession, setCurrentSession] = useState<GameSession | null>(session);

  // Poll for session updates
  useEffect(() => {
    if (!currentSession?.session_id) return;

    const interval = setInterval(async () => {
      try {
        const updated = await gameAPI.getSession(currentSession.session_id);
        setCurrentSession(updated);
      } catch (err) {
        console.error('Failed to refresh session:', err);
      }
    }, 500); // Poll every 500ms

    return () => clearInterval(interval);
  }, [currentSession?.session_id]);

  // Update currentSession when session prop changes
  useEffect(() => {
    if (session) {
      setCurrentSession(session);
    }
  }, [session]);

  useEffect(() => {
    const fetchCountries = async () => {
      try {
        const countryList = await gameAPI.getCountries();
        setCountries(countryList);
        if (countryList.length > 0) {
          setWhiteCountry(countryList[0]);
          setBlackCountry(countryList[1] || countryList[0]);
        }
      } catch (err) {
        console.error('Failed to fetch countries:', err);
      } finally {
        setLoading(false);
      }
    };

    fetchCountries();
  }, []);

  const handleJoin = () => {
    if (sessionIdInput) {
      onJoinSession(sessionIdInput);
    }
  };

  const handleSpinCountries = () => {
    const randomCountry1 = countries[Math.floor(Math.random() * countries.length)];
    let randomCountry2 = countries[Math.floor(Math.random() * countries.length)];
    while (randomCountry2 === randomCountry1) {
      randomCountry2 = countries[Math.floor(Math.random() * countries.length)];
    }
    setWhiteCountry(randomCountry1);
    setBlackCountry(randomCountry2);
  };

  const canStartGame = currentSession && currentSession.white_player_id && currentSession.black_player_id;
  const isReadyToStart = whiteCountry && blackCountry && whiteCountry !== blackCountry;

  if (loading) {
    return <div className="lobby">Loading countries...</div>;
  }

  return (
    <div className="lobby">
      {!currentSession ? (
        <div className="lobby-section">
          <h2>Create or Join a Game</h2>
          <button onClick={onCreateSession} className="btn btn-primary">
            Create New Game
          </button>
          <div className="or-divider">OR</div>
          <div className="join-section">
            <input
              type="text"
              placeholder="Enter session ID"
              value={sessionIdInput}
              onChange={(e) => setSessionIdInput(e.target.value)}
            />
            <button onClick={handleJoin} className="btn btn-secondary" disabled={!sessionIdInput}>
              Join Game
            </button>
          </div>
        </div>
      ) : (
        <div className="lobby-section">
          <h2>Game Lobby</h2>
          <div className="session-info">
            <p>Session ID: <code>{currentSession.session_id}</code></p>
            <p>Your ID: <code>{playerId}</code></p>
            <p>Your Color: <strong>{playerColor || 'Waiting...'}</strong></p>
            <p>
              White Player: {currentSession.white_player_id ? '✓ Connected' : '⏳ Waiting...'}
            </p>
            <p>
              Black Player: {currentSession.black_player_id ? '✓ Connected' : '⏳ Waiting...'}
            </p>
          </div>

          {canStartGame && (
            <div className="country-selection">
              <h3>Select Countries</h3>
              <button onClick={handleSpinCountries} className="btn btn-secondary">
                🎡 Spin Random
              </button>
              
              <div className="country-row">
                <div className="country-select">
                  <label>White Country:</label>
                  <select value={whiteCountry} onChange={(e) => setWhiteCountry(e.target.value)}>
                    {countries.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="country-select">
                  <label>Black Country:</label>
                  <select value={blackCountry} onChange={(e) => setBlackCountry(e.target.value)}>
                    {countries.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {whiteCountry === blackCountry && (
                <p className="warning">⚠️ Both players must select different countries!</p>
              )}

              <button
                onClick={() => onStartGame(whiteCountry, blackCountry)}
                className="btn btn-primary"
                disabled={!isReadyToStart}
              >
                Start Game
              </button>
            </div>
          )}

          {!canStartGame && (
            <p className="waiting-text">Waiting for both players to connect...</p>
          )}
        </div>
      )}
    </div>
  );
};

export default LobbyScreen;

/**Main App component */

import React, { useState, useEffect } from 'react';
import './App.css';
import { GameSession } from './types/game';
import { gameAPI } from './utils/api';
import GameBoard from './components/GameBoard';
import LobbyScreen from './components/LobbyScreen';

type AppScreen = 'lobby' | 'game';

const App: React.FC = () => {
  const [screen, setScreen] = useState<AppScreen>('lobby');
  const [session, setSession] = useState<GameSession | null>(null);
  const [playerId] = useState<string>(() => {
    const stored = sessionStorage.getItem('worldchess_player_id');
    if (stored) return stored;
    const id = `player_${Math.random().toString(36).substr(2, 9)}`;
    sessionStorage.setItem('worldchess_player_id', id);
    return id;
  });
  const [playerColor, setPlayerColor] = useState<'white' | 'black' | null>(null);
  const [error, setError] = useState<string>('');
  const [notification, setNotification] = useState<string>('');

  useEffect(() => {
    // Check if there's a session ID in URL
    const params = new URLSearchParams(window.location.search);
    const sessionId = params.get('session');
    
    if (sessionId) {
      handleJoinSession(sessionId);
    }
  }, []);

  // Switch to game screen when session becomes active (handles player 2)
  useEffect(() => {
    if (session?.status === 'playing' && screen !== 'game') {
      setScreen('game');
    }
  }, [session?.status]);

  // Poll for session updates
  useEffect(() => {
    if (!session?.session_id) return;

    const interval = setInterval(async () => {
      try {
        const updated = await gameAPI.getSession(session.session_id, playerId);
        setSession(updated);
      } catch (err: any) {
        if (err?.response?.status === 404) {
          // Server restarted and lost the session — stop polling and go back to lobby
          clearInterval(interval);
          setSession(null);
          setPlayerColor(null);
          setScreen('lobby');
          setError('Session lost (server restarted). Please create a new game.');
        } else {
          console.error('Failed to refresh session:', err);
        }
      }
    }, 500);

    return () => clearInterval(interval);
  }, [session?.session_id]);

  const handleCreateSession = async () => {
    setError('');
    try {
      const sessionId = await gameAPI.createSession();
      
      // Player 1 joins as the first player (white)
      const joinResult = await gameAPI.joinSession(sessionId, playerId);
      
      const newSession = await gameAPI.getSession(sessionId, playerId);
      setSession(newSession);
      setPlayerColor(joinResult.player_color as 'white' | 'black');

      const link = `${window.location.origin}?session=${sessionId}`;
      try {
        await navigator.clipboard.writeText(link);
        setNotification('Session created! Link copied to clipboard.');
      } catch {
        setNotification(`Session created! Share this link: ${link}`);
      }
    } catch (err) {
      setError('Failed to create session');
      console.error(err);
    }
  };

  const handleJoinSession = async (sessionId: string) => {
    try {
      const joinResult = await gameAPI.joinSession(sessionId, playerId);
      const updatedSession = await gameAPI.getSession(sessionId, playerId);
      setSession(updatedSession);
      setPlayerColor(joinResult.player_color as 'white' | 'black');
      setError('');
    } catch (err) {
      setError('Failed to join session');
      console.error(err);
    }
  };

  const handleStartGame = async (whiteCountry: string, blackCountry: string) => {
    if (!session) return;

    try {
      const updatedSession = await gameAPI.startGame(session.session_id, whiteCountry, blackCountry);
      setSession(updatedSession);
      setScreen('game');
      setError('');
    } catch (err) {
      setError('Failed to start game');
      console.error(err);
    }
  };

  return (
    <div className="App">
      <header className="app-header">
        <h1>World Chess</h1>
        <p>A chess variant with country-specific rules</p>
      </header>

      {notification && <div className="notification-message">{notification}</div>}
      {error && <div className="error-message">{error}</div>}

      {screen === 'lobby' && (
        <LobbyScreen
          session={session}
          playerId={playerId}
          playerColor={playerColor}
          onCreateSession={handleCreateSession}
          onJoinSession={handleJoinSession}
          onStartGame={handleStartGame}
        />
      )}

      {screen === 'game' && session?.game_state && (
        <GameBoard 
          session={session} 
          playerColor={playerColor}
        />
      )}
    </div>
  );
};

export default App;

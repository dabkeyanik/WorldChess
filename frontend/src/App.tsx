/**Main App component */

import React, { useState, useEffect } from 'react';
import './App.css';
import { GameSession } from './types/game';
import { gameAPI } from './utils/api';
import { getPieceSymbol, PieceTheme } from './utils/chess';
import GameBoard from './components/GameBoard';
import LobbyScreen from './components/LobbyScreen';

type AppScreen = 'lobby' | 'game';

const App: React.FC = () => {
  const [screen, setScreen] = useState<AppScreen>('lobby');
  const [session, setSession] = useState<GameSession | null>(null);
  const [playerId] = useState<string>(() => {
    const stored = localStorage.getItem('worldchess_player_id');
    if (stored) return stored;
    const id = `player_${Math.random().toString(36).substr(2, 9)}`;
    localStorage.setItem('worldchess_player_id', id);
    return id;
  });
  const [playerColor, setPlayerColor] = useState<'white' | 'black' | null>(null);
  const [isSpectator, setIsSpectator] = useState(false);
  const [isQueueing, setIsQueueing] = useState(false);
  const [error, setError] = useState<string>('');
  const [notification, setNotification] = useState<string>('');
  const [pieceTheme, setPieceTheme] = useState<PieceTheme>(
    () => (localStorage.getItem('wc_piece_theme') as PieceTheme) || 'pixel'
  );
  const handlePieceTheme = (t: PieceTheme) => {
    setPieceTheme(t);
    localStorage.setItem('wc_piece_theme', t);
  };

  // Sync body background + grid pattern to the selected theme
  useEffect(() => {
    const bg: Record<PieceTheme, [string, string, string]> = {
      // [backgroundColor, backgroundImage, backgroundSize]
      pixel:   ['#0d0f1a',
                'linear-gradient(rgba(58,64,128,0.07) 1px,transparent 1px),linear-gradient(90deg,rgba(58,64,128,0.07) 1px,transparent 1px)',
                '16px 16px'],
      cartoon: ['#fff0f8',
                'radial-gradient(circle, rgba(255,34,51,0.07) 1px, transparent 1px)',
                '28px 28px'],
      retro:   ['#000800',
                'repeating-linear-gradient(0deg,transparent,transparent 2px,rgba(0,200,80,0.06) 2px,rgba(0,200,80,0.06) 4px)',
                'auto'],
      classic: ['#f2f2f2',
                'none',
                'auto'],
      '3d':    ['#0e0903',
                'repeating-linear-gradient(100deg,rgba(180,120,20,0.04) 0px,rgba(180,120,20,0.04) 1px,transparent 1px,transparent 14px)',
                'auto'],
    };
    const [color, image, size] = bg[pieceTheme] ?? bg.pixel;
    document.body.style.backgroundColor = color;
    document.body.style.backgroundImage = image;
    document.body.style.backgroundSize  = size;
  }, [pieceTheme]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const urlSession = params.get('session');
    if (urlSession) {
      handleJoinSession(urlSession);
      return;
    }
    // Try to silently rejoin the last known session (persists across tab closes)
    const lastSession = localStorage.getItem('worldchess_last_session');
    if (!lastSession) return;
    gameAPI.getSession(lastSession, playerId).then(sess => {
      const color =
        sess.white_player_id === playerId ? 'white' :
        sess.black_player_id === playerId ? 'black' : null;
      const bothJoined = !!(sess.white_player_id && sess.black_player_id);
      // Don't auto-rejoin a waiting session where only one player has joined —
      // that would drop the user into a lobby waiting for a stranger instead of
      // showing the home screen with the bot/create options.
      if (!color || sess.status === 'finished' || (sess.status === 'waiting' && !bothJoined)) {
        localStorage.removeItem('worldchess_last_session');
        return;
      }
      setSession(sess);
      setPlayerColor(color);
      setIsSpectator(false);
      setScreen(sess.status === 'playing' ? 'game' : 'lobby');
      window.history.replaceState(null, '', `?session=${lastSession}`);
    }).catch(() => localStorage.removeItem('worldchess_last_session'));
  }, []);

  // Switch to game screen when session becomes active (handles player 2 and spectators)
  useEffect(() => {
    if (session?.status === 'playing' && screen !== 'game') {
      setScreen('game');
    }
  }, [session?.status]);

  // Subscribe to server-sent session updates
  useEffect(() => {
    if (!session?.session_id) return;

    const es = new EventSource(
      `/api/session/${session.session_id}/stream?player_id=${playerId}`
    );

    es.onmessage = async (e) => {
      const updated: GameSession = JSON.parse(e.data);
      setSession(updated);
      if (updated.rematch_session_id && !isSpectator) {
        es.close();
        await handleJoinSession(updated.rematch_session_id);
      }
    };

    es.onerror = () => {
      // EventSource auto-reconnects on transient errors (network blip, sleep/wake).
      // Only bail out if it has permanently closed, which happens on 404.
      if (es.readyState === EventSource.CLOSED) {
        setSession(null);
        setPlayerColor(null);
        setIsSpectator(false);
        setScreen('lobby');
        setError('Session lost (server restarted). Please create a new game.');
      }
    };

    return () => es.close();
  }, [session?.session_id]);

  const handleGoHome = () => {
    localStorage.removeItem('worldchess_last_session');
    setSession(null);
    setPlayerColor(null);
    setIsSpectator(false);
    setScreen('lobby');
    window.history.replaceState(null, '', '/');
  };

  const handleCancelSession = async () => {
    if (!session) return;
    try {
      await gameAPI.cancelSession(session.session_id, playerId);
    } catch {
      // session may already be gone — ignore
    }
    handleGoHome();
  };

  useEffect(() => {
    if (!isQueueing) return;
    const interval = setInterval(async () => {
      try {
        const status = await gameAPI.quickMatchStatus(playerId);
        if (status.matched && status.session_id) {
          setIsQueueing(false);
          await handleJoinSession(status.session_id);
        } else if (!status.in_queue) {
          setIsQueueing(false);
        }
      } catch {
        // keep polling on transient errors
      }
    }, 1500);
    return () => clearInterval(interval);
  }, [isQueueing]);

  const handleQuickMatch = async () => {
    setError('');
    setIsQueueing(true);
    try {
      const result = await gameAPI.quickMatch(playerId);
      if (result.matched && result.session_id) {
        setIsQueueing(false);
        await handleJoinSession(result.session_id);
      }
      // else: in queue — polling effect takes over
    } catch {
      setIsQueueing(false);
      setError('Failed to enter matchmaking. Try again.');
    }
  };

  const handleCancelQueue = async () => {
    setIsQueueing(false);
    try {
      await gameAPI.cancelQueue(playerId);
    } catch {
      // best effort
    }
  };

  const handleCreatePublicSession = async () => {
    setError('');
    try {
      const sessionId = await gameAPI.createPublicSession();
      const joinResult = await gameAPI.joinSession(sessionId, playerId);
      const newSession = await gameAPI.getSession(sessionId, playerId);
      setSession(newSession);
      setPlayerColor(joinResult.player_color as 'white' | 'black');
      setIsSpectator(false);
      localStorage.setItem('worldchess_last_session', sessionId);
      window.history.replaceState(null, '', `?session=${sessionId}`);
    } catch {
      setError('Failed to create public game');
    }
  };

  const handleCreateBotGame = async (difficulty: 'easy' | 'medium' | 'hard' = 'medium') => {
    setError('');
    try {
      const sessionId = await gameAPI.createSession();
      await gameAPI.joinSession(sessionId, playerId);
      await gameAPI.joinBot(sessionId, difficulty);
      const newSession = await gameAPI.getSession(sessionId, playerId);
      setSession(newSession);
      setPlayerColor('white');
      setIsSpectator(false);
      setScreen('lobby');
      localStorage.setItem('worldchess_last_session', sessionId);
      window.history.replaceState(null, '', `?session=${sessionId}`);
    } catch (err) {
      setError('Failed to create bot game');
      console.error(err);
    }
  };

  const handleCreateSession = async () => {
    setError('');
    try {
      const sessionId = await gameAPI.createSession();
      const joinResult = await gameAPI.joinSession(sessionId, playerId);
      const newSession = await gameAPI.getSession(sessionId, playerId);
      setSession(newSession);
      setPlayerColor(joinResult.player_color as 'white' | 'black');
      setIsSpectator(false);
      localStorage.setItem('worldchess_last_session', sessionId);
      window.history.replaceState(null, '', `?session=${sessionId}`);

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
      if (joinResult.player_color === 'spectator') {
        setPlayerColor(null);
        setIsSpectator(true);
      } else {
        setPlayerColor(joinResult.player_color as 'white' | 'black');
        setIsSpectator(false);
        localStorage.setItem('worldchess_last_session', sessionId);
      }
      setScreen('lobby');
      window.history.replaceState(null, '', `?session=${sessionId}`);
      setError('');
    } catch (err) {
      setError('Failed to join session');
      console.error(err);
    }
  };

  const handleRematch = async () => {
    if (!session || !playerColor) return;
    try {
      const result = await gameAPI.requestRematch(session.session_id, playerColor);
      if (result.rematch_session_id) {
        // Other player had already requested — both agreed, navigate now
        await handleJoinSession(result.rematch_session_id);
      }
      // Otherwise: just requested, wait for opponent to accept (polling updates session)
    } catch (err) {
      setError('Failed to request rematch');
      console.error(err);
    }
  };

  const handleDeclineRematch = async () => {
    if (!session) return;
    try {
      await gameAPI.declineRematch(session.session_id);
    } catch (err) {
      console.error(err);
    }
  };

  const handleReady = async (country: string) => {
    if (!session || !playerColor) return;
    try {
      const updated = await gameAPI.setReady(session.session_id, playerColor, country);
      setSession(updated);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setError(detail ?? 'Could not ready up');
    }
  };

  const handleUnready = async () => {
    if (!session || !playerColor) return;
    try {
      await gameAPI.setUnready(session.session_id, playerColor);
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div className="App" data-theme={pieceTheme}>
      <header className="app-header">
        <h1>World Chess</h1>
        <div className="piece-theme-bar">
          {(['pixel', 'cartoon', 'retro', 'classic', '3d'] as PieceTheme[]).map(t => (
            <button
              key={t}
              className={`piece-theme-btn${pieceTheme === t ? ' active' : ''} ptb-${t}`}
              onClick={() => handlePieceTheme(t)}
              title={t.charAt(0).toUpperCase() + t.slice(1)}
            >
              <span>{getPieceSymbol('king', 'white', t)}</span>
              <span className="ptb-label">{t}</span>
            </button>
          ))}
        </div>
      </header>

      {notification && <div className="notification-message">{notification}</div>}
      {error && <div className="error-message">{error}</div>}

      {screen === 'lobby' && (
        <LobbyScreen
          session={session}
          playerId={playerId}
          playerColor={playerColor}
          isSpectator={isSpectator}
          isQueueing={isQueueing}
          onCreateSession={handleCreateSession}
          onCreatePublicSession={handleCreatePublicSession}
          onCreateBotGame={handleCreateBotGame}
          onJoinSession={handleJoinSession}
          onQuickMatch={handleQuickMatch}
          onCancelQueue={handleCancelQueue}
          onCancelSession={handleCancelSession}
          onReady={handleReady}
          onUnready={handleUnready}
        />
      )}

      {screen === 'game' && session?.game_state && (
        <GameBoard
          session={session}
          playerColor={playerColor}
          playerId={playerId}
          isSpectator={isSpectator}
          botColor={(session.bot_color as 'white' | 'black' | null) ?? null}
          pieceTheme={pieceTheme}
          onRematch={handleRematch}
          onDeclineRematch={handleDeclineRematch}
          onSessionUpdate={setSession}
          onGoHome={handleGoHome}
        />
      )}
    </div>
  );
};

export default App;

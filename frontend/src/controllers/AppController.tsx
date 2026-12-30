/**Main App component */

import React, { useState, useEffect, useRef } from 'react';
import '../views/App.css';
import { GameSession } from '../models/game';
import { User, FriendsData } from '../models/user';
import { gameAPI } from '../services/api';
import { withFullHistory } from '../models/history';
import { lazyScreen } from '../services/freshness';
import { authApi } from '../services/authApi';
import { friendsApi } from '../services/friendsApi';
import { supabase } from '../services/supabase';
import LobbyScreen from '../views/LobbyScreen';
import UiIcon from '../views/UiIcon';
import AuthScreen from '../views/AuthScreen';
import UsernameScreen from '../views/UsernameScreen';
import ProfilePage from '../views/ProfilePage';
import { BotLevel, DEFAULT_BOT_LEVEL } from '../botLevels';
const FriendsPanel = lazyScreen(() => import('../views/FriendsPanel'));
const CountryCodex = lazyScreen(() => import('../views/CountryCodex'));
const OpeningSchool = lazyScreen(() => import('../views/OpeningSchool'));
const Leaderboard = lazyScreen(() => import('../views/Leaderboard'));
const GameBoard = lazyScreen(() => import('../views/GameBoard'));
const BanPhase = lazyScreen(() => import('../views/BanPhase'));
const AnalysisLab = lazyScreen(() => import('../views/AnalysisLab'));

type AppScreen = 'lobby' | 'game';

const EMPTY_FRIENDS: FriendsData = { friends: [], incoming_requests: [], outgoing_requests: [], invites: [] };

const App: React.FC = () => {
  const [screen, setScreen] = useState<AppScreen>('lobby');
  const [session, setSession] = useState<GameSession | null>(null);
  // The latest session, for merging stream updates between renders.
  const latestSessionRef = useRef<GameSession | null>(null);
  latestSessionRef.current = session;

  // Guest ID — persisted in localStorage, used when not logged in
  const [guestId] = useState<string>(() => {
    const stored = localStorage.getItem('worldchess_player_id');
    if (stored) return stored;
    const id = `player_${Math.random().toString(36).substr(2, 9)}`;
    localStorage.setItem('worldchess_player_id', id);
    return id;
  });

  // Auth state
  const [authUser, setAuthUser] = useState<User | null>(null);
  const [authToken, setAuthToken] = useState<string | null>(null);
  const [authInitialized, setAuthInitialized] = useState(false);
  const [showAuth, setShowAuth] = useState(false);
  const [needsProfile, setNeedsProfile] = useState(false);

  // Friends state
  const [showFriendsPanel, setShowFriendsPanel] = useState(() => window.location.pathname.startsWith('/friends'));
  const [friendsView, setFriendsView] = useState<'network' | 'explore'>(() => window.location.pathname === '/friends/explore' ? 'explore' : 'network');
  const [friendsData, setFriendsData] = useState<FriendsData>(EMPTY_FRIENDS);

  const [playerColor, setPlayerColor] = useState<'white' | 'black' | null>(null);
  const [isSpectator, setIsSpectator] = useState(false);
  const [rejoinSession, setRejoinSession] = useState<{ sess: GameSession; color: 'white' | 'black' } | null>(null);
  const [opponentLeftPopup, setOpponentLeftPopup] = useState(false);
  const [error, setError] = useState<string>('');
  const [notification, setNotification] = useState<string>('');
  const seenInviteIds = useRef<Set<number>>(new Set());
  const selfCancellingSessionRef = useRef<string | null>(null);
  const [connectionState, setConnectionState] = useState<'live' | 'connecting' | 'reconnecting'>('connecting');
  const [searchingQueue, setSearchingQueue] = useState<'ranked' | 'casual_random' | 'casual_choice' | null>(null);
  const queueTimeRef = useRef({ timeSeconds: 900, incrementSeconds: 0 });
  const [showLeaderboard, setShowLeaderboard] = useState(() => window.location.pathname === '/leaderboard');
  const [showCodex, setShowCodex] = useState(() => window.location.pathname === '/codex');
  const [showLearn, setShowLearn] = useState(() => window.location.pathname === '/learn');
  const [showAnalysisLab, setShowAnalysisLab] = useState(() => window.location.pathname === '/studio');
  const [profileUsername,setProfileUsername] = useState<string|null>(() => window.location.pathname.startsWith('/profile/') ? decodeURIComponent(window.location.pathname.slice(9)) : null);
  const [archivedReview,setArchivedReview] = useState<GameSession|null>(null);
  const [archivedView,setArchivedView] = useState<'review'|'studio'>('review');
  const [matchReveal, setMatchReveal] = useState<{ session: GameSession; color: 'white'|'black' } | null>(null);
  const [confirmingRejoinDismiss, setConfirmingRejoinDismiss] = useState(false);

  // Effective player ID: registered account ID when logged in, guest ID otherwise
  const effectivePlayerId = authUser ? authUser.id : guestId;

  // One cohesive visual theme across the whole product.
  useEffect(() => {
    document.body.style.backgroundColor = '#0d0f1a';
    document.body.style.backgroundImage = 'linear-gradient(rgba(58,64,128,0.07) 1px,transparent 1px),linear-gradient(90deg,rgba(58,64,128,0.07) 1px,transparent 1px)';
    document.body.style.backgroundSize = '16px 16px';
  }, []);

  useEffect(() => {
    const syncStudioRoute = () => {
      const path = window.location.pathname;
      setShowAnalysisLab(path === '/studio');
      setProfileUsername(path.startsWith('/profile/') ? decodeURIComponent(path.slice(9)) : null);
      setShowFriendsPanel(path.startsWith('/friends'));
      setFriendsView(path === '/friends/explore' ? 'explore' : 'network');
      setShowLeaderboard(path === '/leaderboard');
      setShowCodex(path === '/codex');
      setShowLearn(path === '/learn');
    };
    window.addEventListener('popstate', syncStudioRoute);
    return () => window.removeEventListener('popstate', syncStudioRoute);
  }, []);

  const openStudio = () => {
    if (window.location.pathname !== '/studio') window.history.pushState({}, '', '/studio');
    setShowAnalysisLab(true);
  };

  const closeStudio = () => {
    if (window.location.pathname === '/studio') window.history.pushState({}, '', '/');
    setShowAnalysisLab(false);
    // A past game opened from a profile is not what the lobby's Studio should show next.
    setArchivedReview(null);
  };
  const openProfile=(username:string)=>{window.history.pushState({},'',`/profile/${encodeURIComponent(username)}`);setProfileUsername(username)};
  const closeProfile=()=>{window.history.pushState({},'','/');setProfileUsername(null)};
  const openFriends=(view:'network'|'explore'='network')=>{const path=view==='explore'?'/friends/explore':'/friends';window.history.pushState({},'',path);setFriendsView(view);setShowFriendsPanel(true);setProfileUsername(null)};
  const closeFriends=()=>{window.history.pushState({},'','/');setShowFriendsPanel(false)};
  const changeFriendsView=(view:'network'|'explore')=>{window.history.pushState({},'',view==='explore'?'/friends/explore':'/friends');setFriendsView(view)};
  const openLeaderboard=()=>{window.history.pushState({},'','/leaderboard');setShowLeaderboard(true)};
  const closeLeaderboard=()=>{window.history.pushState({},'','/');setShowLeaderboard(false)};
  const openCodex=()=>{window.history.pushState({},'','/codex');setShowCodex(true)};
  const closeCodex=()=>{window.history.pushState({},'','/');setShowCodex(false)};
  const openLearn=()=>{window.history.pushState({},'','/learn');setShowLearn(true)};
  const closeLearn=()=>{window.history.pushState({},'','/');setShowLearn(false)};
  const openArchivedReview=async(gameId:number,view:'review'|'studio'='review')=>{try{const archived=await authApi.getArchivedGame(gameId);setArchivedView(view);setShowAnalysisLab(false);setArchivedReview(archived);setProfileUsername(null);window.history.pushState({},'','/studio');setShowAnalysisLab(true)}catch{setError('This older game does not have a permanent move archive.')}};

  // Auth init via Supabase — must complete before session rejoin runs
  useEffect(() => {
    const { data: { subscription } } = supabase.auth.onAuthStateChange(
      async (event, supaSession) => {
        if (supaSession && (event === 'INITIAL_SESSION' || event === 'SIGNED_IN' || event === 'TOKEN_REFRESHED')) {
          const token = supaSession.access_token;
          setAuthToken(token);
          // The server may be waking up (free hosting) or briefly unable to
          // check the token; retry before giving up, and say so if it fails.
          for (let attempt = 0; attempt < 4; attempt++) {
            try {
              const user = await authApi.me(token);
              setAuthUser(user);
              setNeedsProfile(false);
              break;
            } catch (err: any) {
              if (err?.response?.status === 404) { setNeedsProfile(true); break; }
              if (attempt === 3) {
                if (event !== 'TOKEN_REFRESHED') setError('Signed in with Google, but your account could not be loaded. Please reload the page to try again.');
                break;
              }
              await new Promise(resolve => setTimeout(resolve, 1500 * (attempt + 1)));
            }
          }
        } else if (!supaSession) {
          setAuthToken(null);
          setAuthUser(null);
          setNeedsProfile(false);
          setFriendsData(EMPTY_FRIENDS);
          setShowFriendsPanel(false);
        }
        if (event === 'INITIAL_SESSION') setAuthInitialized(true);
      }
    );
    return () => subscription.unsubscribe();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Heartbeat to keep last_seen fresh. Beat at once on sign-in and whenever the
  // tab returns, so friends see this player online without a minute's delay.
  useEffect(() => {
    if (!authToken) return;
    const beat = () => { authApi.heartbeat(authToken).catch(() => {}); };
    const onVisible = () => { if (document.visibilityState === 'visible') beat(); };
    beat();
    const iv = setInterval(beat, 60_000);
    document.addEventListener('visibilitychange', onVisible);
    return () => { clearInterval(iv); document.removeEventListener('visibilitychange', onVisible); };
  }, [authToken]);

  // Persistent social notifications remain visible even after the player has
  // left the finished-game screen. The invite itself stays in Postgres until
  // accepted, declined, or expired.
  useEffect(() => {
    for (const invite of friendsData.invites) {
      if (seenInviteIds.current.has(invite.id)) continue;
      seenInviteIds.current.add(invite.id);
      if (invite.invite_type === 'rematch') {
        setNotification(`${invite.from_username} requested a rematch`);
      }
    }
  }, [friendsData.invites]);

  // Friends SSE stream — reconnects automatically with a new ticket on close
  useEffect(() => {
    if (!authToken) return;
    let es: EventSource | null = null;
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let retries = 0;

    const connect = (token: string) => {
      if (cancelled) return;
      authApi.getSseTicket(token).then(ticket => {
        if (cancelled) return;
        es = new EventSource(`/api/friends/stream?ticket=${ticket}`);
        es.onmessage = e => { retries = 0; setFriendsData(JSON.parse(e.data)); };
        es.onerror = () => {
          if (cancelled) return;
          if (es?.readyState === EventSource.CLOSED) {
            es?.close();
            retries += 1;
            const delay = Math.min(1000 * Math.pow(2, retries), 30000);
            retryTimer = setTimeout(() => connect(token), delay);
          }
        };
      }).catch(() => {});
    };

    connect(authToken);
    return () => {
      cancelled = true;
      es?.close();
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [authToken]);

  // Session rejoin — runs after auth is initialized so effectivePlayerId is correct
  useEffect(() => {
    if (!authInitialized) return;
    const params = new URLSearchParams(window.location.search);
    const urlSession = params.get('session');
    if (urlSession) {
      handleJoinSession(urlSession);
      return;
    }
    const lastSession = localStorage.getItem('worldchess_last_session');
    if (!lastSession) return;
    gameAPI.getSession(lastSession, effectivePlayerId).then(sess => {
      const color =
        sess.white_player_id === effectivePlayerId ? 'white' :
        sess.black_player_id === effectivePlayerId ? 'black' : null;
      if (!color || sess.status !== 'playing') {
        localStorage.removeItem('worldchess_last_session');
        return;
      }
      setRejoinSession({ sess, color });
    }).catch(() => localStorage.removeItem('worldchess_last_session'));
  }, [authInitialized]); // eslint-disable-line react-hooks/exhaustive-deps

  // Switch to game screen when session becomes active
  useEffect(() => {
    if (session?.status === 'playing' && screen !== 'game') {
      setScreen('game');
    }
  }, [session?.status]);

  // Refresh authUser rating when elo change arrives (SSE push after ranked game ends)
  useEffect(() => {
    if (!authToken || !playerColor || !session) return;
    const change = playerColor === 'white' ? session.white_elo_change : session.black_elo_change;
    if (change === null || change === undefined) return;
    authApi.me(authToken).then(setAuthUser).catch(() => {});
  }, [session?.white_elo_change, session?.black_elo_change]); // eslint-disable-line react-hooks/exhaustive-deps

  // Subscribe to server-sent updates. Temporary network failures must never
  // discard an active game; poll while reconnecting and keep retrying SSE.
  const sessionStatusRef = useRef(session?.status);
  sessionStatusRef.current = session?.status;

  useEffect(() => {
    if (!session?.session_id) return;
    let es: EventSource | null = null;
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let pollTimer: ReturnType<typeof setTimeout> | null = null;
    let retries = 0;
    const sessionId = session.session_id;

    const handleRemoteCancellation = () => {
      const cancelledByMe = selfCancellingSessionRef.current === sessionId;
      if (cancelledByMe) selfCancellingSessionRef.current = null;
      cancelled = true;
      es?.close();
      setSession(null);
      setPlayerColor(null);
      setIsSpectator(false);
      setScreen('lobby');
      setRejoinSession(null);
      localStorage.removeItem('worldchess_last_session');
      window.history.replaceState(null, '', '/');
      if (!cancelledByMe) setOpponentLeftPopup(true);
    };

    const connect = async () => {
      if (cancelled) return;
      setConnectionState(retries ? 'reconnecting' : 'connecting');
      let ticket: string;
      try {
        ticket = await gameAPI.getSessionStreamTicket(sessionId, effectivePlayerId);
      } catch (err: any) {
        if (err?.response?.status === 404) {
          handleRemoteCancellation();
          return;
        }
        if (!cancelled) retryTimer = setTimeout(connect, 3000);
        return;
      }
      if (cancelled) return;
      es = new EventSource(`/api/session/${sessionId}/stream?ticket=${encodeURIComponent(ticket)}`);
      es.onopen = () => setConnectionState('live');
      es.onmessage = async (e) => {
        if (cancelled) return;
        retries = 0;
        setConnectionState('live');
        const received: GameSession = JSON.parse(e.data);
        // Updates leave out board snapshots already sent; restore them.
        const updated = withFullHistory(received, latestSessionRef.current);
        if (updated) {
          latestSessionRef.current = updated;
          setSession(updated);
        } else {
          gameAPI.getSession(sessionId, effectivePlayerId)
            .then(full => { if (!cancelled) setSession(full); })
            .catch(() => {});
        }
        if (!updated) return;
        if (updated.rematch_session_id && !isSpectator) {
          es?.close();
          await handleJoinSession(updated.rematch_session_id, undefined, false, sessionId);
        }
      };
      es.addEventListener('cancelled', () => {
        handleRemoteCancellation();
      });
      es.onerror = () => {
        if (cancelled) return;
        if (es?.readyState === EventSource.CLOSED) {
          es?.close();
          retries += 1;
          setConnectionState('reconnecting');
          const delay = Math.min(1000 * Math.pow(2, Math.min(retries, 5)), 30000);
          retryTimer = setTimeout(connect, delay);
        }
      };
    };

    const poll = () => {
      if (cancelled) return;
      // Read the status now, not when this effect started: a bot game or a
      // lobby begins as 'waiting' and becomes 'playing' without a new session.
      const isPregame = sessionStatusRef.current === 'waiting';
      // Waiting-room cancellation is an edge-triggered event and a reconnect
      // can begin after it was emitted, so verify pre-game existence even
      // while SSE is open.  During a game the stream is enough; poll only
      // while it is down.
      if (isPregame || es?.readyState !== EventSource.OPEN) {
        gameAPI.getSession(sessionId, effectivePlayerId)
          .then(updated => { if (!cancelled) setSession(updated); })
          .catch((err: any) => {
            if (!cancelled && err?.response?.status === 404) handleRemoteCancellation();
          });
      }
      pollTimer = setTimeout(poll, isPregame ? 2000 : 5000);
    };
    pollTimer = setTimeout(poll, sessionStatusRef.current === 'waiting' ? 2000 : 5000);
    connect();
    return () => {
      cancelled = true;
      es?.close();
      if (retryTimer) clearTimeout(retryTimer);
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [session?.session_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Heartbeat — keeps abandon timer alive; fires immediately then every 30s
  useEffect(() => {
    if (!session?.session_id || session.bot_color || isSpectator) return;
    gameAPI.heartbeat(session.session_id, effectivePlayerId).catch(() => {});
    const id = setInterval(() => {
      gameAPI.heartbeat(session.session_id, effectivePlayerId).catch(() => {});
    }, 30000);
    return () => clearInterval(id);
  }, [session?.session_id, session?.bot_color, isSpectator, effectivePlayerId]);

  // Browsers throttle timers in background tabs. Re-sync from the server as
  // soon as the page becomes visible so the displayed clock catches up at once.
  useEffect(() => {
    if (!session?.session_id) return;
    const sessionId = session.session_id;
    const refreshWhenVisible = () => {
      if (document.visibilityState !== 'visible') return;
      gameAPI.getSession(sessionId, effectivePlayerId).then(setSession).catch(() => {});
    };
    document.addEventListener('visibilitychange', refreshWhenVisible);
    window.addEventListener('focus', refreshWhenVisible);
    return () => {
      document.removeEventListener('visibilitychange', refreshWhenVisible);
      window.removeEventListener('focus', refreshWhenVisible);
    };
  }, [session?.session_id, effectivePlayerId]);

  // Protect users from accidentally closing a live human game. Browser wording
  // is intentionally controlled by the browser for security.
  useEffect(() => {
    const active = session?.status === 'playing' && !session.bot_color && !isSpectator;
    if (!active) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [session?.status, session?.bot_color, isSpectator]);

  // ── Auth handlers ──────────────────────────────────────────────────────────

  const handleAuth = (user: User, token: string) => {
    setAuthUser(user);
    setAuthToken(token);
    setNeedsProfile(false);
    setShowAuth(false);
  };

  const handleProfileCreated = (user: User) => {
    setAuthUser(user);
    setNeedsProfile(false);
  };

  const handleLogout = () => {
    authApi.logout().catch(() => {});
    setAuthUser(null);
    setAuthToken(null);
    setShowFriendsPanel(false);
    setProfileUsername(null);
    window.history.replaceState({}, '', '/');
    setFriendsData(EMPTY_FRIENDS);
  };

  // ── Navigation ─────────────────────────────────────────────────────────────

  const handleGoHome = async () => {
    setShowAnalysisLab(false);
    setShowFriendsPanel(false);
    setProfileUsername(null);
    setShowLeaderboard(false);
    setShowCodex(false);
    setShowLearn(false);
    if (session?.status === 'waiting' && playerColor) {
      selfCancellingSessionRef.current = session.session_id;
      try {
        await gameAPI.cancelSession(session.session_id, effectivePlayerId);
      } catch (err: any) {
        if (err?.response?.status !== 404) {
          selfCancellingSessionRef.current = null;
          setError(err?.response?.data?.detail ?? 'Could not leave this pre-game lobby. Please try again.');
          return;
        }
      }
      localStorage.removeItem('worldchess_last_session');
      setRejoinSession(null);
    } else if (session && session.status === 'playing' && playerColor) {
      // Set the rejoin banner immediately — no page reload needed
      setRejoinSession({ sess: session, color: playerColor });
    } else {
      localStorage.removeItem('worldchess_last_session');
      setRejoinSession(null);
    }
    setSession(null);
    setPlayerColor(null);
    setIsSpectator(false);
    setScreen('lobby');
    window.history.replaceState(null, '', '/');
  };

  const handleCancelSession = async () => {
    if (!session) return;
    await handleGoHome();
  };

  // ── Session handlers ────────────────────────────────────────────────────────

  const handleCreatePublicSession = async (timeSeconds = 900, incrementSeconds = 0) => {
    setError('');
    try {
      const sessionId = await gameAPI.createPublicSession(timeSeconds, incrementSeconds);
      const joinResult = await gameAPI.joinSession(sessionId, effectivePlayerId, authUser?.username ?? undefined);
      const newSession = await gameAPI.getSession(sessionId, effectivePlayerId);
      setSession(newSession);
      setPlayerColor(joinResult.player_color as 'white' | 'black');
      setIsSpectator(false);
      localStorage.setItem('worldchess_last_session', sessionId);
      window.history.replaceState(null, '', `?session=${sessionId}`);
    } catch {
      setError('Failed to create public game');
    }
  };

  const handleCreateBotGame = async (difficulty: BotLevel = DEFAULT_BOT_LEVEL, timeSeconds = 900, incrementSeconds = 0) => {
    setError('');
    try {
      const sessionId = await gameAPI.createSession(timeSeconds, incrementSeconds);
      await gameAPI.joinSession(sessionId, effectivePlayerId, authUser?.username ?? undefined);
      await gameAPI.joinBot(sessionId, difficulty);
      const newSession = await gameAPI.getSession(sessionId, effectivePlayerId);
      setSession(newSession);
      setPlayerColor('white');
      setIsSpectator(false);
      setScreen('lobby');
      // Bot games don't use the rejoin key — we don't want them overwriting multiplayer sessions
      window.history.replaceState(null, '', `?session=${sessionId}`);
    } catch (err) {
      setError('Failed to create bot game');
      console.error(err);
    }
  };

  const handleCreateSession = async (timeSeconds = 900, incrementSeconds = 0) => {
    setError('');
    try {
      const sessionId = await gameAPI.createSession(timeSeconds, incrementSeconds);
      const joinResult = await gameAPI.joinSession(sessionId, effectivePlayerId, authUser?.username ?? undefined);
      const newSession = await gameAPI.getSession(sessionId, effectivePlayerId);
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

  // A rematch is joined from both the stream event and the button handler.
  // Share one in-flight join per session so the second caller cannot race the
  // first one's seat claim and show a false "Failed to join session".
  const joinsInFlight = useRef(new Map<string, Promise<void>>());
  const handleJoinSession = (sessionId: string, issuedToken?: string, revealMatch = false, previousSessionId?: string): Promise<void> => {
    const pending = joinsInFlight.current.get(sessionId);
    if (pending) return pending;
    const join = joinSessionOnce(sessionId, issuedToken, revealMatch, previousSessionId)
      .finally(() => joinsInFlight.current.delete(sessionId));
    joinsInFlight.current.set(sessionId, join);
    return join;
  };

  const joinSessionOnce = async (sessionId: string, issuedToken?: string, revealMatch = false, previousSessionId?: string) => {
    try {
      const joinResult = await gameAPI.joinSession(sessionId, effectivePlayerId, authUser?.username ?? undefined, issuedToken, previousSessionId);
      const updatedSession = await gameAPI.getSession(sessionId, effectivePlayerId);
      setSession(updatedSession);
      const reservedColor = (updatedSession.white_player_id === effectivePlayerId ? 'white' :
        updatedSession.black_player_id === effectivePlayerId ? 'black' : null);
      if (revealMatch && reservedColor) {
        // Derive the reveal side from the authoritative reserved seat instead
        // of the join response. This makes direct matcher and polled opponent
        // paths identical, including the player assigned Black.
        setMatchReveal({ session: updatedSession, color: reservedColor });
        window.setTimeout(() => setMatchReveal(null), 2400);
      }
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
      const result = await gameAPI.requestRematch(session.session_id, playerColor, effectivePlayerId);
      if (result.rematch_session_id) {
        await handleJoinSession(result.rematch_session_id, undefined, false, session.session_id);
      }
    } catch (err) {
      setError('Failed to request rematch');
      console.error(err);
    }
  };

  const handleDeclineRematch = async () => {
    if (!session) return;
    try { await gameAPI.declineRematch(session.session_id, playerColor!, effectivePlayerId); }
    catch (err) { console.error(err); }
  };

  const handleReady = async (country: string): Promise<boolean> => {
    if (!session || !playerColor) return false;
    try {
      const updated = await gameAPI.setReady(session.session_id, playerColor, country, effectivePlayerId);
      setSession(updated);
      return true;
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setError(detail ?? 'Could not ready up');
      return false;
    }
  };

  const handleUnready = async () => {
    if (!session || !playerColor) return;
    try { await gameAPI.setUnready(session.session_id, playerColor, effectivePlayerId); }
    catch (err) { console.error(err); }
  };

  // ── Queue handlers ─────────────────────────────────────────────────────────

  const handleJoinQueue = async (type: 'ranked' | 'casual_random' | 'casual_choice', timeSeconds = 900, incrementSeconds = 0) => {
    setError('');
    setSearchingQueue(type);
    queueTimeRef.current = { timeSeconds, incrementSeconds };
    try {
      const result = await gameAPI.joinQueue(type, effectivePlayerId, authUser?.username ?? undefined, authToken ?? undefined, timeSeconds, incrementSeconds);
      if (result.matched && result.session_id) {
        setSearchingQueue(null);
        await handleJoinSession(result.session_id, result.player_token, true);
      }
    } catch (err: any) {
      setSearchingQueue(null);
      setError(err?.response?.data?.detail ?? 'Failed to join queue');
    }
  };

  const handleLeaveQueue = async () => {
    if (!searchingQueue) return;
    const q = searchingQueue;
    setSearchingQueue(null);
    try { await gameAPI.leaveQueue(q, effectivePlayerId, authToken ?? undefined); } catch { /* ignore */ }
  };

  useEffect(() => {
    if (!searchingQueue) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      try {
        let result = await gameAPI.queueStatus(searchingQueue, effectivePlayerId, authToken ?? undefined);
        // Recover from a lost/expired entry instead of leaving the searching
        // scene spinning forever. The backend preserves queue age on normal
        // polls, so this only runs when storage actually lost the player.
        if (!result.in_queue && !result.matched) {
          result = {
            in_queue: true,
            ...await gameAPI.joinQueue(
              searchingQueue,
              effectivePlayerId,
              authUser?.username ?? undefined,
              authToken ?? undefined,
              queueTimeRef.current.timeSeconds,
              queueTimeRef.current.incrementSeconds,
            ),
          };
        }
        if (result.matched && result.session_id) {
          setSearchingQueue(null);
          await handleJoinSession(result.session_id, result.player_token, true);
          return;
        }
      } catch (err: any) {
        if (!cancelled && err?.response?.status === 503) {
          setSearchingQueue(null);
          setError(err?.response?.data?.detail ?? 'Matchmaking is temporarily unavailable');
          return;
        }
      }
      if (!cancelled) timer = setTimeout(poll, 2000);
    };

    timer = setTimeout(poll, 2000);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [searchingQueue, effectivePlayerId, authToken, authUser?.username]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── Friends handlers ────────────────────────────────────────────────────────

  const handleChallengeFriend = async (friendId: string, timeSeconds = 900, incrementSeconds = 0) => {
    if (!authToken) return;
    setError('');
    try {
      const sessionId = await gameAPI.createSession(timeSeconds, incrementSeconds);
      await gameAPI.joinSession(sessionId, effectivePlayerId, authUser?.username ?? undefined);
      const newSession = await gameAPI.getSession(sessionId, effectivePlayerId);
      setSession(newSession);
      setPlayerColor('white');
      setIsSpectator(false);
      localStorage.setItem('worldchess_last_session', sessionId);
      window.history.replaceState(null, '', `?session=${sessionId}`);
      await friendsApi.sendInvite(friendId, sessionId, authToken);
      setShowFriendsPanel(false);
    } catch {
      setError('Failed to challenge friend');
    }
  };

  const handleAcceptInvite = async (inviteId: number, sessionId: string, inviteType?: 'game' | 'rematch') => {
    if (!authToken) return;
    try {
      await friendsApi.respondInvite(inviteId, 'accepted', authToken);
    } catch (err: any) {
      const detail = err?.response?.data?.detail ?? '';
      setError(detail.includes('not found') ? 'Invite expired — ask your friend to send a new one.' : 'Failed to accept invite.');
      return;
    }
    if (inviteType === 'rematch') {
      try {
        const finished = await gameAPI.getSession(sessionId, effectivePlayerId);
        const color = finished.white_player_id === effectivePlayerId ? 'white' : 'black';
        const result = await gameAPI.requestRematch(sessionId, color, effectivePlayerId);
        if (!result.rematch_session_id) throw new Error('Rematch was not created');
        await handleJoinSession(result.rematch_session_id, undefined, false, sessionId);
      } catch {
        setError('Could not start the rematch. It may have expired.');
        return;
      }
    } else {
      await handleJoinSession(sessionId);
    }
    setShowFriendsPanel(false);
  };

  const handleDeclineInvite = async (inviteId: number, sessionId: string, inviteType?: 'game' | 'rematch') => {
    if (!authToken) return;
    try {
      await friendsApi.respondInvite(inviteId, 'declined', authToken);
      if (inviteType === 'rematch') {
        const finished = await gameAPI.getSession(sessionId, effectivePlayerId);
        const color = finished.white_player_id === effectivePlayerId ? 'white' : 'black';
        await gameAPI.declineRematch(sessionId, color, effectivePlayerId);
      }
    }
    catch { /* ignore */ }
  };

  const handleRejoin = async () => {
    if (!rejoinSession) return;
    const { sess, color } = rejoinSession;
    try {
      // The home banner is a snapshot. Fetch the authoritative game before
      // mounting the board so clocks and moves cannot jump backwards.
      const fresh = await gameAPI.getSession(sess.session_id, effectivePlayerId);
      if (fresh.status !== 'playing') {
        try { await gameAPI.cancelSession(fresh.session_id, effectivePlayerId); } catch { /* already gone */ }
        localStorage.removeItem('worldchess_last_session');
        setRejoinSession(null);
        setOpponentLeftPopup(true);
        return;
      }
      setSession(fresh);
      setScreen('game');
    } catch {
      setError('Could not refresh the active game. Please try again.');
      return;
    }
    setPlayerColor(color);
    setIsSpectator(false);
    window.history.replaceState(null, '', `?session=${sess.session_id}`);
    setRejoinSession(null);
  };

  const handleDeclineRejoin = async () => {
    if (!rejoinSession) return;
    if (rejoinSession.sess.status === 'playing') {
      setConfirmingRejoinDismiss(true);
      return;
    }
    localStorage.removeItem('worldchess_last_session');
    setRejoinSession(null);
  };

  const confirmDeclineRejoin = async () => {
    if (!rejoinSession) return;
    setConfirmingRejoinDismiss(false);
    if (rejoinSession.sess.status === 'playing') {
      try {
        await gameAPI.resign(
          rejoinSession.sess.session_id,
          rejoinSession.color,
          effectivePlayerId,
        );
      } catch (err: any) {
        // If the server already finished the game, it is safe to dismiss. Other
        // failures should keep the recovery banner available.
        if (err?.response?.status !== 400) {
          setError('Could not resign the active game. You can still rejoin it.');
          return;
        }
      }
    }
    localStorage.removeItem('worldchess_last_session');
    setRejoinSession(null);
  };

  // Auto-dismiss notification banner after 4s
  useEffect(() => {
    if (!notification) return;
    const t = setTimeout(() => setNotification(''), 4000);
    return () => clearTimeout(t);
  }, [notification]);

  // Auto-dismiss lobby error after 6s
  useEffect(() => {
    if (!error) return;
    const t = setTimeout(() => setError(''), 6000);
    return () => clearTimeout(t);
  }, [error]);

  // ── Derived ─────────────────────────────────────────────────────────────────

  const friendsBadge = friendsData.incoming_requests.length + friendsData.invites.length;

  return (
    <div className="App" data-theme="pixel">


      {/* ── Opponent left popup ────────────────────────────────────── */}
      {opponentLeftPopup && (
        <div className="app-modal-overlay">
          <div className="app-modal">
            <p className="app-modal-title">Match aborted</p>
            <p className="app-modal-body">Your opponent left before the game began. This lobby has been closed for both players.</p>
            <div className="app-modal-actions">
              <button className="app-modal-btn app-modal-btn--primary" onClick={() => {setOpponentLeftPopup(false);setScreen('lobby');window.history.replaceState(null,'','/')}}>Return to lobby</button>
            </div>
          </div>
        </div>
      )}

      {confirmingRejoinDismiss && (
        <div className="app-modal-overlay" role="dialog" aria-modal="true" aria-label="Resign active game">
          <div className="app-modal">
            <p className="app-modal-title">Leave active match?</p>
            <p className="app-modal-body">This game is still live. Leaving will resign your seat and award the match to your opponent.</p>
            <div className="app-modal-actions app-modal-actions--row">
              <button className="app-modal-btn app-modal-btn--secondary" onClick={() => setConfirmingRejoinDismiss(false)}>Keep playing</button>
              <button className="app-modal-btn app-modal-btn--danger" onClick={confirmDeclineRejoin}>Resign match</button>
            </div>
          </div>
        </div>
      )}

      <header className={`app-header${screen === 'game' ? ' app-header--game' : ''}`}>
        <div className="app-header-row">
          <button className="home-title-btn" onClick={handleGoHome}>World Chess</button>
          <div className="app-header-auth">
            {screen !== 'game' && <button className="header-learn-btn" onClick={openLearn} title="Learn each country's openings"><UiIcon name="book" size={16} /> Learn</button>}
            {authUser ? (
              <>
                <button
                  className="fp-toggle-btn"
                  onClick={() => showFriendsPanel ? closeFriends() : openFriends('network')}
                  title="Friends"
                >
                  <UiIcon name="friends" />
                  {friendsBadge > 0 && <span className="header-badge">{friendsBadge}</span>}
                </button>
                <button className="auth-avatar" onClick={()=>openProfile(authUser.username)} aria-label="Your profile and game history" title="Profile and game history">{authUser.username.slice(0,1).toUpperCase()}</button>
                <button className="auth-username" onClick={()=>openProfile(authUser.username)}>{authUser.username} <span className="auth-elo">{authUser.glicko_rating ? Math.round(authUser.glicko_rating) : (authUser.elo ?? 1500)}</span></button>
              </>
            ) : (
              <button className="auth-login-btn" onClick={() => setShowAuth(true)}>
                Log In
              </button>
            )}
          </div>
        </div>
      </header>

      {notification && <div className="notification-message" role="status" aria-live="polite">{notification}</div>}
      {error && <div className="error-message" role="alert">{error}</div>}
      {session && connectionState !== 'live' && (
        <div className="connection-message" role="status">
          {connectionState === 'connecting' ? 'Connecting to game…' : 'Connection interrupted — retrying safely…'}
        </div>
      )}

      {screen === 'lobby' && (() => {
        const isBanning = !!(
          session &&
          session.status === 'waiting' &&
          (session.game_type === 'ranked' || session.game_type === 'casual_random') &&
          session.white_player_id && session.black_player_id &&
          playerColor
        );
        return isBanning ? (
          <React.Suspense fallback={<div className="analysis-loading" role="status">Preparing country selection…</div>}><BanPhase
            session={session!}
            playerColor={playerColor!}
            playerId={effectivePlayerId}
          /></React.Suspense>
        ) : (
          <LobbyScreen
            session={session}
            playerId={effectivePlayerId}
            playerColor={playerColor}
            isSpectator={isSpectator}
            isLoggedIn={!!authUser}
            authLoading={!authInitialized}
            queuePlayerName={authUser?.username ?? `Guest ${guestId.slice(7, 12).toUpperCase()}`}
            queueRating={authUser?.glicko_rating ?? authUser?.elo}
            searchingQueue={searchingQueue}
            onJoinQueue={handleJoinQueue}
            onLeaveQueue={handleLeaveQueue}
            onShowLeaderboard={openLeaderboard}
            onOpenAnalysis={openStudio}
            onOpenCodex={openCodex}
            rejoinSession={rejoinSession}
            onRejoin={handleRejoin}
            onDismissRejoin={handleDeclineRejoin}
            onCreateSession={handleCreateSession}
            onCreatePublicSession={handleCreatePublicSession}
            onCreateBotGame={handleCreateBotGame}
            onJoinSession={handleJoinSession}
            onCancelSession={handleCancelSession}
            onReady={handleReady}
            onUnready={handleUnready}
          />
        );
      })()}

      {screen === 'game' && session?.game_state && (
        <React.Suspense fallback={<div className="analysis-loading" role="status">Preparing the board…</div>}><GameBoard
          session={session}
          playerColor={playerColor}
          playerId={effectivePlayerId}
          isSpectator={isSpectator}
          botColor={(session.bot_color as 'white' | 'black' | null) ?? null}
          onRematch={handleRematch}
          onDeclineRematch={handleDeclineRematch}
          onSessionUpdate={setSession}
          onGoHome={handleGoHome}
          onOpenAnalysis={openStudio}
        /></React.Suspense>
      )}

      {showLeaderboard && (
        <React.Suspense fallback={<div className="analysis-loading" role="status">Loading leaderboard…</div>}><Leaderboard currentUserId={authUser?.id} onClose={closeLeaderboard} /></React.Suspense>
      )}

      {showLearn && <React.Suspense fallback={<div className="analysis-loading" role="status">Opening Learn…</div>}><OpeningSchool onClose={closeLearn} /></React.Suspense>}
      {showCodex && <React.Suspense fallback={<div className="analysis-loading" role="status">Opening World Codex…</div>}><CountryCodex onClose={closeCodex} /></React.Suspense>}
      {showAnalysisLab && <React.Suspense fallback={<div className="analysis-loading" role="status">Preparing {(archivedReview?archivedView:(session?.game_state?.move_history?.length?'review':'studio'))==='review'?'Game Review':'Position Studio'}…</div>}><AnalysisLab key={archivedReview?`archive-${archivedReview.archive_game_id}-${archivedView}`:'live'} session={archivedReview??session} initialTab={archivedReview?archivedView:undefined} onClose={closeStudio} /></React.Suspense>}
      {profileUsername&&<React.Suspense fallback={<div className="analysis-loading" role="status">Loading player profile…</div>}><ProfilePage username={profileUsername} isMine={profileUsername.toLowerCase()===authUser?.username.toLowerCase()} onClose={closeProfile} onExplore={()=>openFriends('explore')} onLogout={handleLogout} onAnalyze={openArchivedReview} onViewProfile={openProfile}/></React.Suspense>}

      {matchReveal && (() => {
        const mine = matchReveal.color === 'white' ? matchReveal.session.white_username : matchReveal.session.black_username;
        const opponent = matchReveal.color === 'white' ? matchReveal.session.black_username : matchReveal.session.white_username;
        const myRating = matchReveal.color === 'white' ? matchReveal.session.white_glicko_rating : matchReveal.session.black_glicko_rating;
        const opponentRating = matchReveal.color === 'white' ? matchReveal.session.black_glicko_rating : matchReveal.session.white_glicko_rating;
        return <div className="match-found-reveal" role="status" aria-live="assertive">
          <div className="match-found-art" />
          <div className="match-found-title"><small>MATCH CONFIRMED</small><h2>Opponent found</h2><p>{Math.round((matchReveal.session.initial_time_seconds ?? 900)/60)}{matchReveal.session.increment_seconds ? ` + ${matchReveal.session.increment_seconds}` : ' minute'} · {matchReveal.session.game_type.replace(/_/g,' ')}</p></div>
          <div className="match-found-players"><div><span>YOUR SEAT</span><strong>{mine}</strong>{myRating&&<em>{Math.round(myRating)}</em>}</div><b>VS</b><div><span>OPPONENT</span><strong>{opponent}</strong>{opponentRating&&<em>{Math.round(opponentRating)}</em>}</div></div>
          <div className="match-found-progress"><span /></div>
        </div>;
      })()}

      {showAuth && !needsProfile && (
        <AuthScreen onAuth={handleAuth} onClose={() => setShowAuth(false)} />
      )}

      {needsProfile && authToken && (
        <UsernameScreen token={authToken} onDone={handleProfileCreated} onSignOut={handleLogout} />
      )}

      {showFriendsPanel && authUser && authToken && (
        <React.Suspense fallback={<div className="analysis-loading" role="status">Opening social network…</div>}><FriendsPanel
          authUser={authUser}
          authToken={authToken}
          friendsData={friendsData}
          view={friendsView}
          onViewChange={changeFriendsView}
          onViewProfile={(username) => { setShowFriendsPanel(false); openProfile(username); }}
          onClose={closeFriends}
          onChallengeFriend={handleChallengeFriend}
          onAcceptInvite={handleAcceptInvite}
          onDeclineInvite={handleDeclineInvite}
        /></React.Suspense>
      )}
    </div>
  );
};

export default App;

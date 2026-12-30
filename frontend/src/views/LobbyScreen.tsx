/**Lobby screen component */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useReloadWhenOutdated } from '../services/freshness';
import { createPortal } from 'react-dom';
import { GameSession } from '../models/game';
import { gameAPI } from '../services/api';
import { COUNTRY_DESCRIPTIONS } from '../models/countryDescriptions';
import UiIcon from './UiIcon';
import TimeControlPicker, { formatClock, useTimeControl } from './TimeControlPicker';
import useEscapeToClose from './useEscapeToClose';
import { BOT_LEVELS, BotLevel, DEFAULT_BOT_LEVEL, botLevelInfo, isBotLevel } from '../botLevels';
import './LobbyScreen.css';

interface LobbyEntry {
  session_id: string;
  created_at: number;
  time_seconds?: number;
  increment_seconds?: number;
}

type QueueType = 'ranked' | 'casual_random' | 'casual_choice';

// What the options panel of each online queue says before the search starts.
const QUEUE_SETUP: Record<QueueType, { kicker: string; title: string; detail: string; label: string; tone: string }> = {
  ranked: { kicker: 'RANKED MATCH', title: 'Ranked', detail: 'Rated. Each player bans one country, then both get a random country.', label: 'Ranked', tone: 'ranked' },
  casual_random: { kicker: 'CASUAL MATCH', title: 'Casual Random', detail: 'Unrated. Each player bans one country, then both get a random country.', label: 'Casual Random', tone: 'casual' },
  casual_choice: { kicker: 'CASUAL MATCH', title: 'Casual Choice', detail: 'Unrated. Both players pick their own country.', label: 'Casual Choice', tone: 'choice' },
};

/** The options panel of an online queue: the clock, then the search. */
const QueueSetup: React.FC<{ queue: QueueType; clock: ReturnType<typeof useTimeControl>; onClose: () => void; onStart: () => void }> = ({ queue, clock, onClose, onStart }) => {
  useEscapeToClose(onClose);
  const meta = QUEUE_SETUP[queue];
  return createPortal(
    <div className="arena-drawer-overlay" onMouseDown={onClose}>
      <div className="bot-setup-drawer ha-expand arena-standalone-drawer queue-setup-drawer" role="dialog" aria-label={`${meta.title} options`} onMouseDown={e => e.stopPropagation()}>
        <span className="drawer-kicker">{meta.kicker}</span>
        <h3>{meta.title}</h3>
        <p>{meta.detail}</p>
        <TimeControlPicker value={clock.timedValue} onChange={clock.choose} note="You are matched with players who chose the same clock." />
        <button className="btn btn-start" autoFocus onClick={onStart}>Find opponent · {formatClock(clock.timedSeconds, clock.timedIncrementSeconds)}</button>
      </div>
    </div>,
    document.body,
  );
};

interface LobbyScreenProps {
  session: GameSession | null;
  playerId: string;
  playerColor: 'white' | 'black' | null;
  isSpectator: boolean;
  isLoggedIn: boolean;
  authLoading: boolean;
  queuePlayerName: string;
  queueRating?: number;
  searchingQueue: 'ranked' | 'casual_random' | 'casual_choice' | null;
  onJoinQueue: (type: 'ranked' | 'casual_random' | 'casual_choice', timeSeconds?: number, incrementSeconds?: number) => void;
  onLeaveQueue: () => void;
  onShowLeaderboard: () => void;
  onOpenAnalysis: () => void;
  onOpenCodex: () => void;
  rejoinSession: { sess: GameSession; color: 'white' | 'black' } | null;
  onRejoin: () => void;
  onDismissRejoin: () => void;
  onCreateSession: (timeSeconds?: number, incrementSeconds?: number) => void;
  onCreatePublicSession: (timeSeconds?: number, incrementSeconds?: number) => void;
  onCreateBotGame: (difficulty: BotLevel, timeSeconds?: number, incrementSeconds?: number) => void;
  onJoinSession: (sessionId: string) => void;
  onCancelSession: () => void;
  onReady: (country: string) => Promise<boolean>;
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
  const [dropUp, setDropUp] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const desc = COUNTRY_DESCRIPTIONS[value];
  const toggleOpen = () => {
    if (disabled) return;
    if (!open && ref.current) {
      const rect = ref.current.getBoundingClientRect();
      const roomBelow = window.innerHeight - rect.bottom;
      setDropUp(roomBelow < 300 && rect.top > roomBelow);
    }
    setOpen(value => !value);
  };

  return (
    <div className="country-selector" ref={ref}>
      <button
        type="button"
        className="cs-btn"
        onClick={toggleOpen}
        disabled={disabled}
      >
        <span className="cs-emoji">{desc?.emoji}</span>
        <span className="cs-name">{desc?.name ?? value}</span>
        <span className="cs-arrow">{open ? '▲' : '▼'}</span>
      </button>
      {open && (
        <div className={`cs-dropdown${dropUp ? ' cs-dropdown--up' : ''}`}>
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

const BOT_LEVEL_KEY = 'worldchess_bot_level';

const LobbyScreen: React.FC<LobbyScreenProps> = ({
  session,
  playerColor,
  isSpectator,
  isLoggedIn,
  authLoading,
  queuePlayerName,
  queueRating,
  searchingQueue,
  onJoinQueue,
  onLeaveQueue,
  onShowLeaderboard, onOpenAnalysis, onOpenCodex,
  rejoinSession,
  onRejoin,
  onDismissRejoin,
  onCreateSession,
  onCreatePublicSession,
  onCreateBotGame,
  onJoinSession,
  onCancelSession,
  onReady,
  onUnready,
}) => {
  // Only the lobby checks for a new version: a game is never interrupted.
  useReloadWhenOutdated();
  const [difficulty, setDifficultyState] = useState<BotLevel>(() => {
    try {
      const saved = localStorage.getItem(BOT_LEVEL_KEY);
      return isBotLevel(saved) ? saved : DEFAULT_BOT_LEVEL;
    } catch { return DEFAULT_BOT_LEVEL; }
  });
  const setDifficulty = (value: BotLevel) => {
    setDifficultyState(value);
    try { localStorage.setItem(BOT_LEVEL_KEY, value); } catch { /* private mode */ }
  };
  const level = botLevelInfo(difficulty);
  const clock = useTimeControl();
  // Queues and public games always have a clock; only friend games may be untimed.
  const { timedSeconds: timeSeconds, timedIncrementSeconds: incrementSeconds } = clock;
  const [queueSetup, setQueueSetup] = useState<QueueType | null>(null);
  const [searchSeconds, setSearchSeconds] = useState(0);
  const [diffOpen, setDiffOpen] = useState(false);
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
  const [showHowTo, setShowHowTo] = useState(false);
  const [showBotSetup, setShowBotSetup] = useState(false);
  const [launching, setLaunching] = useState<{ label: string; tone: string } | null>(null);
  const diffRef = useRef<HTMLDivElement>(null);
  const homeActionsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (diffRef.current && !diffRef.current.contains(e.target as Node)) setDiffOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  useEffect(() => {
    if (!searchingQueue) { setSearchSeconds(0); return; }
    const started = Date.now();
    const id = window.setInterval(() => setSearchSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, [searchingQueue]);

  useEffect(() => {
    const closeHomePanels = (e: MouseEvent) => {
      // Configuration drawers live in a portal so moving arena nodes cannot
      // become their positioning context. Treat drawer clicks as internal.
      if ((e.target as Element).closest?.('.arena-standalone-drawer')) return;
      if (homeActionsRef.current && !homeActionsRef.current.contains(e.target as Node)) {
        setShowBrowse(false);
        setShowPrivate(false);
        setShowHowTo(false);
      }
      if (!(e.target as Element).closest?.('.home-primary')) setShowBotSetup(false);
    };
    document.addEventListener('mousedown', closeHomePanels);
    return () => document.removeEventListener('mousedown', closeHomePanels);
  }, []);

  const openOnly = (panel: 'browse' | 'private' | 'how') => {
    setShowBrowse(panel === 'browse' ? value => !value : false);
    setShowPrivate(panel === 'private' ? value => !value : false);
    setShowHowTo(panel === 'how' ? value => !value : false);
  };

  const launch = (label: string, tone: string, action: () => void | Promise<void>) => {
    if (launching) return;
    // Remove configuration surfaces before the cinematic layer mounts so the
    // transition is never obscured by a portal or dropdown.
    setShowBotSetup(false);
    setQueueSetup(null);
    setShowPrivate(false);
    setShowBrowse(false);
    setShowHowTo(false);
    setDiffOpen(false);
    setLaunching({ label, tone });
    window.setTimeout(async () => {
      try {
        await action();
      } finally {
        setLaunching(null);
      }
    }, window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 80 : 620);
  };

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
    // A rejected ready-up (e.g. both players picked the same country) must not
    // leave this screen claiming we are ready.
    onReady(country).then(ok => { if (!ok) setIsReady(false); });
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

  if (!session && searchingQueue) {
    const queueMeta = {
      ranked: { title: 'Ranked', eyebrow: 'RATED MATCH', detail: 'Ban one nation · Random assignment', tone: 'ranked' },
      casual_random: { title: 'Casual Random', eyebrow: 'UNRATED MATCH', detail: 'Ban one nation · Random assignment', tone: 'random' },
      casual_choice: { title: 'Casual Choice', eyebrow: 'UNRATED MATCH', detail: 'Choose your nation before play', tone: 'choice' },
    }[searchingQueue];
    return (
      <div className={`lobby queue-hunt queue-hunt--${queueMeta.tone}`}>
        <div className="queue-hunt-map" aria-hidden="true" />
        {searchingQueue === 'ranked' && (
          <div className="ranked-pairing" aria-hidden="true">
            <div className="ranked-contender ranked-contender--you"><small>YOUR SEAT</small><span>♔</span><strong>Rating verified</strong></div>
            <div className="ranked-rating-gate"><i /><b>VS</b><i /><em>CALIBRATING</em></div>
            <div className="ranked-contender ranked-contender--rival"><small>OPPONENT</small><span>?</span><strong>Finding equal strength</strong></div>
            <div className="ranked-bracket"><span /><span /><span /><span /></div>
          </div>
        )}
        {searchingQueue === 'casual_random' && (
          <div className="random-globe" aria-hidden="true">
            <span className="random-orbit random-orbit--one"><i /></span>
            <span className="random-orbit random-orbit--two"><i /></span>
            <span className="random-orbit random-orbit--three"><i /></span>
            <span className="random-earth">♞</span>
            <span className="random-flight random-flight--one" />
            <span className="random-flight random-flight--two" />
          </div>
        )}
        {searchingQueue === 'casual_choice' && (
          <div className="choice-scout" aria-hidden="true">
            <div className="choice-passport choice-passport--one"><small>AVAILABLE RULESET</small><strong>FRANCE</strong><span>Royal mobility</span></div>
            <div className="choice-passport choice-passport--two"><small>AVAILABLE RULESET</small><strong>JAPAN</strong><span>Bishop tactics</span></div>
            <div className="choice-passport choice-passport--three"><small>AVAILABLE RULESET</small><strong>INDIA</strong><span>Knight defense</span></div>
            <div className="choice-compass"><span>♕</span><small>SCOUTING TABLES</small></div>
          </div>
        )}
        <section className="queue-hunt-copy" aria-live="polite">
          <span className="queue-hunt-eyebrow">{queueMeta.eyebrow}</span>
          <h2>{queueMeta.title}</h2>
          <p>{queueMeta.detail}</p>
          <div className="queue-hunt-status"><span /> Searching the world arena</div>
          <dl className="queue-profile">
            <div><dt>Player</dt><dd>{queuePlayerName}</dd></div>
            {searchingQueue === 'ranked' && <div><dt>Rating</dt><dd>{Math.round(queueRating ?? 1500)}</dd></div>}
            <div><dt>Clock</dt><dd>{formatClock(timeSeconds, incrementSeconds)}</dd></div>
            <div><dt>Elapsed</dt><dd>{Math.floor(searchSeconds / 60)}:{String(searchSeconds % 60).padStart(2, '0')}</dd></div>
          </dl>
        </section>
        <div className="queue-hunt-footer">
          <div><small>SEARCH STATUS</small><strong>Looking for a compatible opponent</strong></div>
          <button onClick={onLeaveQueue}><UiIcon name="close" size={16} /> Cancel search</button>
        </div>
      </div>
    );
  }

  return (
    <div className="lobby">
      {launching && (
        <div className={`arena-launch arena-launch--${launching.tone}`} role="status" aria-live="polite">
          <div className="arena-launch-map" />
          <div className="arena-launch-rings"><span /><span /><span /></div>
          <div className="arena-launch-copy"><small>ROUTE CONFIRMED</small><strong>{launching.label}</strong><span>Entering the arena</span></div>
        </div>
      )}
      {!session ? (
        <div className="lobby-section">
          <div className="home-header">
            <div className="home-hero-copy">
              <span className="home-eyebrow">World Chess</span>
              <h2>World Arena</h2>
              <p className="home-tagline">Compete. Adapt. Conquer.</p>
            </div>
          </div>
          <div className="arena-core" aria-hidden="true">
            <span className="arena-orbit arena-orbit--outer" />
            <span className="arena-orbit arena-orbit--middle" />
            <span className="arena-orbit arena-orbit--inner" />
            <span className="arena-core-crown">♛</span>
            <span className="arena-core-royal">♔</span>
          </div>

          <div className="arena-route arena-route--bot" aria-hidden="true"><span /></div>
          <div className="arena-route arena-route--friend" aria-hidden="true"><span /></div>
          <button className="analysis-map-node" type="button" onClick={onOpenAnalysis}>
            <span className="qb-icon" aria-hidden="true">±</span>
            <span className="qb-content"><strong className="qb-name">Position Studio</strong><small className="qb-desc">Engine · Build · Review</small></span>
            <span className="qb-arrow" aria-hidden="true">↑</span>
          </button>

          {/* ── Active game banner ────────────────────────────────── */}
          {rejoinSession && (
            <div className="rejoin-banner">
              <div className="rejoin-banner-text">
                <span className="rejoin-banner-label">Active Game</span>
                <span className="rejoin-banner-sub">
                  {rejoinSession.sess.white_username ?? '?'} vs {rejoinSession.sess.black_username ?? '?'}
                  {' · '}playing as <strong>{rejoinSession.color}</strong>
                </span>
                {rejoinSession.sess.status === 'playing' && (
                  <span className="rejoin-banner-clock-note">Your game clock continues while you are away.</span>
                )}
              </div>
              <div className="rejoin-banner-actions">
                <button className="rejoin-btn" onClick={onRejoin}>Return</button>
                <button
                  className="rejoin-dismiss"
                  onClick={onDismissRejoin}
                  aria-label={rejoinSession.sess.status === 'playing' ? 'Resign and dismiss active game' : 'Dismiss game reminder'}
                  title={rejoinSession.sess.status === 'playing' ? 'Resign and dismiss' : 'Dismiss'}
                >✕</button>
              </div>
            </div>
          )}

          {/* ── Difficulty selector + Play vs Bot ─────────────────── */}
          <div className="home-primary">
            <button className={`arena-mode-trigger${showBotSetup ? ' is-open' : ''}`} onClick={() => setShowBotSetup(value => !value)}>
              <span className="qb-icon"><UiIcon name="bot" /></span>
              <span className="qb-content"><span className="qb-name">Bot Match</span><span className="qb-desc">Solo · Choose difficulty</span></span>
              <span className="qb-arrow">→</span>
            </button>
            {showBotSetup && createPortal(<div className="arena-drawer-overlay" onMouseDown={() => setShowBotSetup(false)}><div className="bot-setup-drawer ha-expand arena-standalone-drawer" onMouseDown={e => e.stopPropagation()}>
              <span className="drawer-kicker">PRACTICE CONFIGURATION</span>
              <h3>Challenge the machine</h3>
              <p>Choose how deeply the bot searches before entering the arena. Bot games have no clock: take your time.</p>
              <div className="diff-selector" ref={diffRef}>
              <button
                type="button"
                className="diff-selector-btn"
                onClick={() => setDiffOpen(o => !o)}
              >
                <span className={`diff-sel-icon difficulty-mark difficulty-mark--${difficulty}`} aria-hidden="true" />
                <span className="diff-sel-text">
                  <span className="diff-sel-name">
                    {level.label} Bot
                  </span>
                  <span className="diff-sel-sub">{level.desc}</span>
                </span>
                <span className="diff-sel-arrow">{diffOpen ? '▲' : '▼'}</span>
              </button>
              {diffOpen && (
                <div className="diff-dropdown">
                  {BOT_LEVELS.map(({ key, label, desc }) => (
                    <button
                      key={key}
                      type="button"
                      className={`diff-option${difficulty === key ? ' diff-option--active' : ''}`}
                      onClick={() => { setDifficulty(key); setDiffOpen(false); }}
                    >
                      <span className={`difficulty-mark difficulty-mark--${key}`} aria-hidden="true" />
                      <span className="diff-opt-name">{label}</span>
                      <span className="diff-opt-desc">{desc}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <button className="btn btn-start" onClick={() => launch(`${level.label} Bot`, 'practice', () => onCreateBotGame(difficulty))}>
              Start bot match
            </button>
            </div></div>, document.body)}
          </div>

          {/* ── Queues ───────────────────────────────────────────── */}
          <div className="queue-section">
            <div className="home-section-heading home-section-heading--online">
              <span>Play online</span>
              <h3>Find an opponent</h3>
              <p>Three formats, one global arena.</p>
            </div>
            {searchingQueue ? (
              <div className="queue-searching">
                <span className="queue-spinner" />
                <span className="queue-searching-label">
                  {searchingQueue === 'ranked' ? '⚔ Ranked' : searchingQueue === 'casual_random' ? '🎲 Casual Random' : '🌍 Casual Choice'} — Searching...
                </span>
                <button className="queue-cancel-btn" onClick={onLeaveQueue}>Cancel</button>
              </div>
            ) : (
              <div className="queue-buttons">
                <button
                  className="queue-btn queue-btn--ranked"
                  onClick={() => setQueueSetup('ranked')}
                  disabled={authLoading || !isLoggedIn}
                  title={(!authLoading && !isLoggedIn) ? 'Log in to play ranked' : undefined}
                >
                  <span className="qb-icon">⚔</span>
                  <span className="qb-content">
                    <span className="qb-name">Ranked</span>
                    <span className="qb-desc">Rated · Ban 1 · Random country</span>
                  </span>
                  {!authLoading && !isLoggedIn
                    ? <span className="qb-lock" aria-label="Login required">●</span>
                    : <span className="qb-arrow">→</span>}
                </button>
                <button className="queue-btn queue-btn--casual-random" onClick={() => setQueueSetup('casual_random')}>
                  <span className="qb-icon"><UiIcon name="dice" /></span>
                  <span className="qb-content">
                    <span className="qb-name">Casual Random</span>
                    <span className="qb-desc">Unrated · Ban 1 · Random country</span>
                  </span>
                  <span className="qb-arrow">←</span>
                </button>
                <button className="queue-btn queue-btn--casual-choice" onClick={() => setQueueSetup('casual_choice')}>
                  <span className="qb-icon">🌍</span>
                  <span className="qb-content">
                    <span className="qb-name">Casual Choice</span>
                    <span className="qb-desc">Unrated · Pick your country</span>
                  </span>
                  <span className="qb-arrow">←</span>
                </button>
                {queueSetup && <QueueSetup queue={queueSetup} clock={clock} onClose={() => setQueueSetup(null)}
                  onStart={() => { const q = queueSetup; launch(QUEUE_SETUP[q].label, QUEUE_SETUP[q].tone, () => onJoinQueue(q, timeSeconds, incrementSeconds)); }} />}
                <button className="queue-lb-btn" onClick={onShowLeaderboard}><UiIcon name="trophy" size={16} /> Leaderboard</button>
              </div>
            )}
          </div>

          <div className="home-divider">OR</div>

          {/* ── Secondary actions ─────────────────────────────────── */}
          <div className="home-secondary" ref={homeActionsRef}>
            <div className="home-secondary-intro">
              <span>More ways to play</span>
              <p>Private tables, open challenges, and the rules.</p>
            </div>
            <div className="home-action-group">
              <button className={`home-action-btn${showBrowse ? ' is-open' : ''}`} onClick={() => openOnly('browse')}>
                <span className="ha-icon"><UiIcon name="globe" /></span>
                <span className="ha-label">Browse Open Games</span>
                {lobbyList.length > 0 && <span className="browse-badge">{lobbyList.length}</span>}
                <span className="ha-arrow">{showBrowse ? '▲' : '▼'}</span>
              </button>
              {showBrowse && (
                <div className="ha-expand">
                  <TimeControlPicker value={clock.timedValue} onChange={clock.choose} />
                  <button className="btn btn-secondary browse-create-btn" onClick={() => launch('New Open Match', 'casual', () => onCreatePublicSession(timeSeconds, incrementSeconds))}>
                    + Create Public Game · {formatClock(timeSeconds, incrementSeconds)}
                  </button>
                  {lobbyList.length === 0 ? (
                    <p className="browse-empty">No open games right now</p>
                  ) : (
                    lobbyList.map(entry => (
                      <div key={entry.session_id} className="browse-entry">
                        <span className="browse-entry-id">#{entry.session_id.slice(0, 8)}</span>
                        <span className="browse-entry-status">{entry.time_seconds ? `${formatClock(entry.time_seconds, entry.increment_seconds ?? 0)} · ` : ''}Waiting for player</span>
                        <button className="btn btn-primary browse-join-btn" onClick={() => launch('Open Match', 'casual', () => onJoinSession(entry.session_id))}>
                          Join
                        </button>
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>

            <div className="home-action-group">
              <button className={`home-action-btn${showPrivate ? ' is-open' : ''}`} onClick={() => openOnly('private')}>
                <span className="qb-icon"><UiIcon name="handshake" /></span>
                <span className="qb-content"><span className="qb-name">Play a Friend</span><span className="qb-desc">Private · Invite or join</span></span>
                <span className="qb-arrow">←</span>
              </button>
              {showPrivate && createPortal(
                <div className="arena-drawer-overlay" onMouseDown={() => setShowPrivate(false)}><div className="ha-expand arena-standalone-drawer" onMouseDown={e => e.stopPropagation()}>
                  <span className="drawer-kicker">PRIVATE TABLE</span>
                  <h3>Play a friend</h3>
                  <p>Create a private table or enter an invitation code.</p>
                  <TimeControlPicker value={clock.value} onChange={clock.choose} allowUntimed note="Your friend plays with the clock you choose." />
                  <button onClick={() => launch('New Private Match', 'choice', () => onCreateSession(clock.timeSeconds, clock.incrementSeconds))} className="btn btn-secondary">
                    Create Private Game · {formatClock(clock.timeSeconds, clock.incrementSeconds)}
                  </button>
                  <div className="join-section">
                    <input
                      type="text"
                      placeholder="Paste session ID or link"
                      value={sessionIdInput}
                      onChange={e => {
                        const raw = e.target.value.trim();
                        try {
                          const url = new URL(raw);
                          const fromParam = url.searchParams.get('session');
                          setSessionIdInput(fromParam ?? raw);
                        } catch {
                          setSessionIdInput(raw);
                        }
                      }}
                      onKeyDown={e => e.key === 'Enter' && sessionIdInput && onJoinSession(sessionIdInput)}
                    />
                    <button
                      onClick={() => launch('Private Match', 'choice', () => onJoinSession(sessionIdInput))}
                      className="btn btn-secondary"
                      disabled={!sessionIdInput}
                    >
                      Join
                    </button>
                  </div>
                </div></div>, document.body
              )}
            </div>

            <div className="home-action-group">
              <button className={`home-action-btn${showHowTo ? ' is-open' : ''}`} onClick={() => openOnly('how')}>
                <span className="ha-icon"><UiIcon name="book" /></span>
                <span className="ha-label">How it works</span>
                <span className="ha-arrow">{showHowTo ? '▲' : '▼'}</span>
              </button>
              {showHowTo && (
                <div className="ha-expand">
                  <ul className="howto-list">
                    <li>The game ends when a king is <strong>captured</strong> — not on checkmate</li>
                    <li>You are <strong>allowed to move into check</strong> — your opponent must actually take your king to win</li>
                    <li>Each country has <strong>unique rules</strong> that change how pieces move, capture, or interact</li>
                  </ul>
                  <p className="how-to-play-tip">Tip: always keep an eye on your king — one unguarded move and it can be taken immediately</p>
                  <button className="btn btn-secondary" onClick={onOpenCodex}><UiIcon name="book" size={16}/> Open the World Codex</button>
                </div>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="lobby-section lobby-section--ingame">
          <div className="match-lobby-art" aria-hidden="true" />
          <div className="lobby-radar" aria-hidden="true"><span /><span /><span /></div>
          <div className="ingame-header">
            <span className="ingame-badge">GAME LOBBY · {session.bot_color || session.initial_time_seconds === 0 ? 'UNTIMED' : <>{Math.round((session.initial_time_seconds ?? 900) / 60)}{session.increment_seconds ? ` + ${session.increment_seconds}` : ' MIN'}</>}</span>
            <div className="lobby-command-actions">
              <div className="session-link-row">
                <code className="session-code">{session.session_id.slice(0, 8)}</code>
                <button
                  type="button"
                  className={`copy-link-btn${copied ? ' copy-link-btn--copied' : ''}`}
                  onClick={handleCopyLink}
                >
                  {copied ? 'Copied' : <><UiIcon name="link" size={16} /> Copy link</>}
                </button>
              </div>
              {!isSpectator && session.status === 'waiting' && (
                <button type="button" className="cancel-session-btn" onClick={onCancelSession}>
                  Leave match
                </button>
              )}
            </div>
          </div>

          {(() => {
            const now = Date.now() / 1000;
            const WARN = 60; // show warning after 1 min away
            const whiteName = session.white_username ?? (session.white_player_id ? (session.white_player_id.startsWith('player_') ? 'Guest ' + session.white_player_id.slice(7, 12).toUpperCase() : '...') : '⏳ Waiting');
            const blackName = session.black_username ?? (session.black_player_id ? (session.black_player_id.startsWith('player_') ? 'Guest ' + session.black_player_id.slice(7, 12).toUpperCase() : '...') : '⏳ Waiting');
            const whiteAway = session.white_last_active && playerColor !== 'white' && (now - session.white_last_active) > WARN;
            const blackAway = session.black_last_active && playerColor !== 'black' && (now - session.black_last_active) > WARN;
            const awayMins = (ts: number) => Math.floor((now - ts) / 60);
            return (
              <div className="players-row">
                <div className={`player-slot${playerColor === 'white' ? ' player-slot--me' : ''}${whiteAway ? ' player-slot--away' : ''}`}>
                  <span className="player-slot-color">⬜</span>
                  <span className="player-slot-name">{whiteName}</span>
                  {playerColor === 'white' && <span className="player-slot-you">YOU</span>}
                  {whiteAway && <span className="player-slot-away">away {awayMins(session.white_last_active!)}m</span>}
                </div>
                <span className="players-vs">VS</span>
                <div className={`player-slot${playerColor === 'black' ? ' player-slot--me' : ''}${blackAway ? ' player-slot--away' : ''}`}>
                  <span className="player-slot-color">⬛</span>
                  <span className="player-slot-name">{blackName}</span>
                  {playerColor === 'black' && <span className="player-slot-you">YOU</span>}
                  {blackAway && <span className="player-slot-away">away {awayMins(session.black_last_active!)}m</span>}
                </div>
              </div>
            );
          })()}

          {isSpectator && <p className="spectating-label"><UiIcon name="eye" size={16} /> Spectating</p>}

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
                          <UiIcon name="dice" />
                        </button>
                      )}
                    </div>
                    {!isReady && (
                      <button
                        className="btn random-toggle-btn"
                        onClick={handleToggleRandom}
                      >
                        <UiIcon name="dice" size={16} /> Go random (secret until start)
                      </button>
                    )}
                  </>
                ) : (
                  <>
                    <div className="random-chosen">
                      <span className="random-lock-icon"><UiIcon name="dice" /></span>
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
                  <p className="pick-waiting">Waiting for opponent to join…</p>
                ) : session.bot_color ? (
                  <p className="opponent-ready"><UiIcon name="bot" size={16} /> Bot · chooses when ready</p>
                ) : opponentReady ? (
                  <p className="opponent-ready">Ready</p>
                ) : (
                  <p className="pick-waiting">Choosing…</p>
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
                      I’m ready
                    </button>
                  ) : (
                    <div className="ready-state">
                      <span className="ready-label">You’re ready</span>
                      <button className="btn btn-secondary unready-btn" onClick={handleUnready}>
                        Change my choice
                      </button>
                    </div>
                  )}
                  {isReady && !opponentReady && (
                    <p className="pick-waiting" style={{ marginTop: '8px' }}>
                      Waiting for opponent to ready up…
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          {isSpectator && (
            <div className="spectator-status">
              <p className="waiting-text"><UiIcon name="eye" size={16} /> Spectating · waiting for players to start</p>
              <div className="spectator-players">
                {(['white', 'black'] as const).map(color => {
                  const choice = color === 'white' ? session.white_country_choice : session.black_country_choice;
                  const ready = color === 'white' ? session.white_ready : session.black_ready;
                  const desc = choice && COUNTRY_DESCRIPTIONS[choice];
                  return (
                    <div key={color} className="spectator-player-row">
                      <span>{color === 'white' ? '⬜' : '⬛'}</span>
                      {ready && desc
                        ? <span className="sp-country">{desc.emoji} {desc.name} — Ready</span>
                        : ready
                        ? <span className="sp-country">Ready</span>
                        : <span className="sp-waiting">Choosing...</span>}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default LobbyScreen;

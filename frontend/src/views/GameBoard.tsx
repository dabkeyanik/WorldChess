/**Game board component */

import { leadLabel, materialLost } from '../engine/pieceValues';
import React, { useState, useEffect, useLayoutEffect, useRef } from 'react';

// Simplified Glicko-2 projected change (single-game, Glicko-1 scale in/out)
function _g2project(r: number, rd: number, rOpp: number, rdOpp: number, score: number): number {
  const SCALE = 173.7178;
  const mu = (r - 1500) / SCALE, phi = rd / SCALE;
  const mj = (rOpp - 1500) / SCALE, pj = rdOpp / SCALE;
  const g  = 1 / Math.sqrt(1 + 3 * pj * pj / (Math.PI * Math.PI));
  const E  = 1 / (1 + Math.exp(-g * (mu - mj)));
  const v  = 1 / (g * g * E * (1 - E));
  const phiNew = 1 / Math.sqrt(1 / (phi * phi) + 1 / v);
  const muNew  = mu + phiNew * phiNew * g * (score - E);
  return Math.round(SCALE * muNew + 1500 - r);
}
import { GameSession, GameState, GamePiece, HistoryEntry, Premove } from '../models/game';
import GameClock from './GameClock';
import AbandonmentWarning from './AbandonmentWarning';
import { gameAPI } from '../services/api';
import { notationToCoordinates, coordinatesToNotation, BLACK_PAWN } from '../models/chess';
import { COUNTRY_DESCRIPTIONS } from '../models/countryDescriptions';
import UiIcon from './UiIcon';
import useEscapeToClose from './useEscapeToClose';
import { piecesThatTravelled, slidePieces } from './boardMotion';
import { effectsOfMove, playEffects } from './boardEffects';
import { afterBlast, Blast, BlastGhost, playExplosion, predictBlast } from './boardExplosion';
import BoardMarks, { BoardMark, markColor, toggleMark } from './BoardMarks';
import { isSoundMuted, playBoardSound, setSoundMuted } from '../services/boardSounds';
import './GameBoard.css';

/** How long the result waits after a game ends by a move, so the move can be seen. */
const END_REVEAL_MS = 1500;

/** The result overlay: closes on Escape or a click outside the card. */
function EndModalFrame({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  useEscapeToClose(onClose);
  return (
    <div className="game-end-modal" onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="game-end-content result-modal" role="dialog" aria-modal="true" aria-label="Game result">
        {children}
      </div>
    </div>
  );
}

/** The board as it will be once the player's queued premoves are played. */
function withPremoves(pieces: GamePiece[], premoves: Premove[], color: 'white' | 'black' | null): GamePiece[] {
  let board = pieces;
  for (const premove of premoves) {
    const mover = board.find(p => p.position === premove.from && p.color === color);
    if (!mover) continue;
    const promoted = premove.promotion ? { type: premove.promotion as GamePiece['type'] } : {};
    board = [
      ...board.filter(p => p.position !== premove.from && p.position !== premove.to),
      { ...mover, ...promoted, position: premove.to, has_moved: true },
    ];
  }
  return board;
}

interface GameBoardProps {
  session: GameSession;
  playerColor: 'white' | 'black' | null;
  playerId: string;
  isSpectator: boolean;
  botColor: 'white' | 'black' | null;
  onRematch: () => void;
  onDeclineRematch: () => void;
  onSessionUpdate: (updated: GameSession) => void;
  onGoHome: () => void;
  onOpenAnalysis: () => void;
}

const GameBoard: React.FC<GameBoardProps> = ({ session, playerColor, playerId, isSpectator, botColor, onRematch, onDeclineRematch, onSessionUpdate, onGoHome, onOpenAnalysis }) => {
  const [gameState, setGameState] = useState<GameState | null>(session.game_state);
  const [selectedSquare, setSelectedSquare] = useState<string | null>(null);
  const [legalMoves, setLegalMoves] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [gameEnded, setGameEnded] = useState(false);
  // Pending promotion: holds from/to squares while waiting for piece selection
  const [promotionPending, setPromotionPending] = useState<{ from: string; to: string } | null>(null);
  // null = live, number = index into gameState.move_history being reviewed
  const [viewingIndex, setViewingIndex] = useState<number | null>(null);
  const [bossBannerMsg, setBossBannerMsg] = useState<string | null>(null);
  const [resignConfirming, setResignConfirming] = useState(false);
  const [botThinking, setBotThinking] = useState(false);
  const botThinkingRef = useRef(false);
  const botRetryCountRef = useRef(0);
  const [botRetryNonce, setBotRetryNonce] = useState(0);
  // The result appears a moment after the game ends, so the final move can be
  // seen; it can be closed to study the board and opened again.
  const [showEndModal, setShowEndModal] = useState(false);
  const endRevealRef = useRef<'waiting' | 'shown' | null>(null);
  const endedOnArrivalRef = useRef(session.game_state?.game_over ?? false);
  const [showRules, setShowRules] = useState(false);
  const [draggingSquare, setDraggingSquare] = useState<string | null>(null);
  const [dragGhost, setDragGhost] = useState<{ src: string; size: number; x: number; y: number } | null>(null);
  const dragGhostRef = useRef<HTMLImageElement>(null);
  const dragStartRef = useRef<{
    x: number; y: number; from: string; src: string; size: number; activated: boolean;
  } | null>(null);
  const dragMovesRef = useRef<Promise<string[]>>(Promise.resolve([]));
  const legalMoveRequestsRef = useRef<Map<string, Promise<string[]>>>(new Map());
  const positionRevisionRef = useRef(session.game_state?.move_count ?? 0);
  const suppressClickRef = useRef(false);
  const boardRef = useRef<HTMLDivElement>(null);
  // Motion and sound follow the displayed placement (live or reviewed).
  const placementRef = useRef<GamePiece[] | null>(null);
  // A piece the player just dropped is already where it belongs: no slide.
  const droppedOnRef = useRef<string | null>(null);
  const soundedMoveRef = useRef(session.game_state?.move_count ?? 0);
  // The last move whose explosion (if any) has been shown, and the move last viewed in history.
  const blastShownRef = useRef(session.game_state?.move_count ?? 0);
  // The last move whose country-rule effects were played. Separate from blastShownRef:
  // a move of ours shows at once as a preview, before the server says what its rules
  // did, so its effects wait for the server's record of the move.
  const effectsShownRef = useRef(session.game_state?.move_count ?? 0);
  const viewedRef = useRef<number | null>(null);
  const [soundMuted, setSoundMutedState] = useState(isSoundMuted);
  // Right-click arrows and highlights (this browser only).
  const [marks, setMarks] = useState<BoardMark[]>([]);
  const [markPreview, setMarkPreview] = useState<BoardMark | null>(null);
  const markStartRef = useRef<{ from: string; color: BoardMark['color'] } | null>(null);
  // Moves queued during the opponent's turn; the server plays them.
  const [premoves, setPremoves] = useState<Premove[]>(session.my_premoves ?? []);
  const premoveRequestsRef = useRef(0);
  // The move request in flight, if any; it resolves to whether the server
  // accepted the move. Only one move is ever sent at a time.
  const moveInFlightRef = useRef<Promise<boolean> | null>(null);
  const [moveInFlight, setMoveInFlight] = useState(false);
  const cancelPremovesRef = useRef<() => boolean>(() => false);

  // The server's list is the truth, except while our own request is in flight.
  useEffect(() => {
    if (session.my_premoves && premoveRequestsRef.current === 0) setPremoves(session.my_premoves);
  }, [session.my_premoves]);

  // On our turn every premove has either been played or cancelled.
  useEffect(() => {
    if (gameState && playerColor && (gameState.current_player === playerColor || gameState.game_over)) {
      setPremoves(previous => (previous.length ? [] : previous));
    }
  }, [gameState?.current_player, gameState?.move_count, gameState?.game_over, playerColor]);

  // Sync game state when parent session updates (App.tsx owns the poll)
  useEffect(() => {
    if (session.game_state) {
      setGameState(previous => (
        !previous || session.game_state!.move_count >= previous.move_count
          ? session.game_state
          : previous
      ));
      if (session.game_state.game_over) setGameEnded(true);
    }
  }, [session.game_state]);

  const isOver = gameEnded || !!gameState?.game_over;
  const endedBy = gameState?.termination_reason;
  useEffect(() => {
    if (!isOver) {
      // A rematch on this board: the next result waits for its own ending.
      endRevealRef.current = null;
      endedOnArrivalRef.current = false;
      setShowEndModal(false);
      return;
    }
    if (endRevealRef.current) return;
    endRevealRef.current = 'waiting';
    // A game already over when the page opened shows its result at once. One
    // that just ended by a move waits long enough to see that move (and any
    // explosion); a resignation, timeout or agreed draw needs only a moment.
    const byMove = !endedBy || ['royal_capture', 'royal_destroyed', 'self_destruction',
      'draw_repetition', 'no_legal_moves'].includes(endedBy);
    const wait = endedOnArrivalRef.current ? 0 : byMove ? END_REVEAL_MS : 450;
    const timer = window.setTimeout(() => {
      endRevealRef.current = 'shown';
      setShowEndModal(true);
    }, wait);
    return () => {
      window.clearTimeout(timer);
      if (endRevealRef.current === 'waiting') endRevealRef.current = null;
    };
  }, [isOver, endedBy]);

  useEffect(() => {
    // Legal moves are immutable for one board revision. Discard them only
    // when an authoritative move advances the position.
    legalMoveRequestsRef.current.clear();
    positionRevisionRef.current = session.game_state?.move_count ?? 0;
  }, [session.game_state?.move_count]);


  // Trigger bot move when it's the bot's turn
  useEffect(() => {
    if (!botColor || !gameState || gameState.game_over) return;
    if (gameState.current_player !== botColor) return;
    if (moveInFlight) return;  // the player's move is shown but not yet accepted
    if (botThinkingRef.current) return;
    let cancelled = false;
    let retryTimer: number | undefined;
    botThinkingRef.current = true;
    setBotThinking(true);
    gameAPI.botMove(session.session_id, botColor)
      .then(updated => {
        if (cancelled) return;
        botRetryCountRef.current = 0;
        setGameState(updated);
        onSessionUpdate({
          ...session,
          status: updated.game_over ? 'finished' : session.status,
          game_state: updated,
        });
        setError('');
        if (updated.game_over) setGameEnded(true);
      })
      .catch(async err => {
        if (cancelled) return;
        console.error('Bot move failed:', err);
        setError('The bot connection paused. Reconnecting…');
        try {
          const authoritative = await gameAPI.getSession(session.session_id, playerId);
          if (cancelled) return;
          onSessionUpdate(authoritative);
          if (authoritative.game_state) setGameState(authoritative.game_state);
          if (authoritative.game_state?.current_player !== botColor || authoritative.game_state?.game_over) {
            botRetryCountRef.current = 0;
            return;
          }
        } catch (syncError) {
          console.error('Bot turn resync failed:', syncError);
        }
        const attempt = ++botRetryCountRef.current;
        retryTimer = window.setTimeout(
          () => setBotRetryNonce(value => value + 1),
          Math.min(1500 * attempt, 10000),
        );
      })
      .finally(() => {
        if (!cancelled) {
          botThinkingRef.current = false;
          setBotThinking(false);
        }
      });
    return () => {
      cancelled = true;
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      botThinkingRef.current = false;
      // A poll can deliver the bot's move before this request answers, which
      // cancels it; clear the indicator here too or it stays on forever.
      setBotThinking(false);
    };
  }, [botColor, gameState?.current_player, gameState?.move_count, gameState?.game_over, botRetryNonce, session.session_id, moveInFlight]);

  // Auto-clear errors after 3 seconds
  useEffect(() => {
    if (!error) return;
    const t = setTimeout(() => setError(''), 3000);
    return () => clearTimeout(t);
  }, [error]);

  // Arrow-key navigation through move history
  useEffect(() => {
    const histLen = gameState?.move_history?.length ?? 0;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        cancelPremovesRef.current();
      } else if (e.key === 'ArrowLeft') {
        setViewingIndex(prev => {
          const current = prev ?? histLen;
          return Math.max(0, current - 1);
        });
      } else if (e.key === 'ArrowRight') {
        setViewingIndex(prev => {
          if (prev === null) return null;
          const next = prev + 1;
          return next >= histLen ? null : next;
        });
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [gameState?.move_history?.length]);

  const isRussiaPlayer =
    (playerColor === 'white' && gameState?.white_country === 'RUSSIA') ||
    (playerColor === 'black' && gameState?.black_country === 'RUSSIA');

  const isColombiaPlayer =
    (playerColor === 'white' && gameState?.white_country === 'COLOMBIA') ||
    (playerColor === 'black' && gameState?.black_country === 'COLOMBIA');

  const myCartelBoss = playerColor === 'white' ? gameState?.white_cartel_boss : gameState?.black_cartel_boss;
  const myCartelBossDead = playerColor === 'white' ? gameState?.white_cartel_boss_dead : gameState?.black_cartel_boss_dead;
  const myCartelBossSelected = playerColor === 'white' ? (gameState?.white_cartel_boss_selected ?? true) : (gameState?.black_cartel_boss_selected ?? true);
  const opponentCartelBossDead = playerColor === 'white' ? gameState?.black_cartel_boss_dead : gameState?.white_cartel_boss_dead;
  const myCartelBossTarget = playerColor === 'white' ? gameState?.white_cartel_boss_target : gameState?.black_cartel_boss_target;

  const needsCartelBossSelection = isColombiaPlayer && !myCartelBossSelected;

  // Show notification on boss capture events (must be after variable declarations)
  useEffect(() => {
    if (!myCartelBossDead) return;
    setBossBannerMsg('☠ Your El Dorado was captured! It can no longer become a queen.');
    const t = setTimeout(() => setBossBannerMsg(null), 5000);
    return () => clearTimeout(t);
  }, [myCartelBossDead]);

  useEffect(() => {
    if (!opponentCartelBossDead) return;
    setBossBannerMsg('💀 You captured the opponent\'s El Dorado! It can no longer become a queen.');
    const t = setTimeout(() => setBossBannerMsg(null), 5000);
    return () => clearTimeout(t);
  }, [opponentCartelBossDead]);

  const BACK_RANK = ['rook', 'knight', 'bishop', 'queen', 'king', 'bishop', 'knight', 'rook'];
  const FILES = 'abcdefgh';
  const getStartingPiece = (file: number, rank: number): string | null => {
    if (playerColor === 'white') {
      if (rank === 0) return BACK_RANK[file];
      if (rank === 1) return 'pawn';
    } else {
      if (rank === 7) return BACK_RANK[file];
      if (rank === 6) return 'pawn';
    }
    return null;
  };

  const getPieceSpecialClass = (piece: GamePiece): string => {
    if (!gameState) return '';
    const country = piece.color === 'white' ? gameState.white_country : gameState.black_country;
    if (country === 'USA'          && piece.type === 'rook')   return 'px-tank';
    if (country === 'FRANCE'       && piece.type === 'king')   return 'px-napoleon';
    if (country === 'RUSSIA'       && piece.type === 'queen')  return 'px-russia-king';
    if (country === 'VATICAN_CITY' && piece.type === 'king')   return 'px-pope';
    if (country === 'UK'           && piece.type === 'king')   return 'px-uk-king';
    if (country === 'GERMANY'      && piece.type === 'knight') return 'px-explosion';
    if (country === 'SAUDI_ARABIA' && piece.type === 'bishop') return 'px-desert-blast';
    if (country === 'JAPAN'        && piece.type === 'bishop') return 'px-sakura-blast';
    if (country === 'JEFF'         && piece.type === 'queen')  return 'px-nuclear';
    if (country === 'AUSTRALIA'    && piece.type === 'bishop') return 'px-poison';
    if (country === 'INDIA'        && piece.type === 'knight') return 'px-shielded';
    if (country === 'NDONGO'       && piece.type === 'queen')  return 'px-ndongo-queen';
    if (country === 'MEXICO' && piece.type === 'pawn') {
      const wallRank = piece.color === 'white' ? '4' : '5';
      if (piece.position.endsWith(wallRank)) return 'px-wall';
    }
    return '';
  };

  const getPiecePower = (piece: GamePiece, visibleCartelBoss: boolean): string | null => {
    if (!gameState) return null;
    const country = piece.color === 'white' ? gameState.white_country : gameState.black_country;
    if (visibleCartelBoss) return 'cartel';
    if ((country === 'GERMANY' && piece.type === 'knight') ||
        (country === 'SAUDI_ARABIA' && piece.type === 'bishop') ||
        (country === 'JAPAN' && piece.type === 'bishop') ||
        (country === 'JEFF' && piece.type === 'queen')) return 'blast';
    if ((country === 'USA' && piece.type === 'rook') ||
        (country === 'INDIA' && piece.type === 'knight') ||
        (country === 'MEXICO' && piece.type === 'pawn' && piece.position.endsWith(piece.color === 'white' ? '4' : '5'))) return 'fortified';
    if (country === 'AUSTRALIA' && piece.type === 'bishop') return 'poison';
    if (country === 'RUSSIA' && piece.type === 'queen') return 'respawn';
    if ((country === 'FRANCE' && piece.type === 'king') ||
        (country === 'UK' && piece.type === 'king') ||
        (country === 'VATICAN_CITY' && piece.type === 'king') ||
        (country === 'NDONGO' && piece.type === 'queen')) return 'royal';
    return null;
  };

  const medallionLabels: Record<string, string> = {
    blast: 'Area blast',
    fortified: 'Extra defense',
    poison: 'Poisoned',
    respawn: 'Respawns',
    royal: 'Royal power',
    cartel: 'Secret boss',
  };

  const visibleMedallions = Array.from(new Set((gameState?.pieces ?? []).flatMap(piece => {
    const bossSquare = piece.color === 'white' ? gameState?.white_cartel_boss : gameState?.black_cartel_boss;
    const isOwnedBoss = playerColor === piece.color && piece.position === bossSquare;
    const power = getPiecePower(piece, isOwnedBoss);
    return power ? [power] : [];
  })));

  const medallionIntel = visibleMedallions.length > 0 && (
    <section className="medallion-intel" aria-label="Medallions on the board">
      <h4>Medallions</h4>
      <div className="medallion-intel-list">
        {visibleMedallions.map(power => (
          <div className="medallion-intel-item" key={power}>
            <img src={`/assets/power-badges/${power}.png`} alt="" />
            <span>{medallionLabels[power]}</span>
          </div>
        ))}
      </div>
    </section>
  );

  const getPieceImage = (piece: GamePiece): string => {
    if (!gameState) return `/assets/pieces/generated/${piece.color}-${piece.type}.png`;
    const country = piece.color === 'white' ? gameState.white_country : gameState.black_country;
    const special: Record<string, string | undefined> = {
      USA: piece.type === 'rook' ? 'tank-rook' : undefined,
      FRANCE: piece.type === 'king' ? 'napoleon-king' : undefined,
      RUSSIA: piece.type === 'queen' ? 'russia-king' : undefined,
      VATICAN_CITY: piece.type === 'king' ? 'pope-king' : undefined,
      UK: piece.type === 'king' ? 'uk-king' : undefined,
      GERMANY: piece.type === 'knight' ? 'explosive-knight' : undefined,
      SAUDI_ARABIA: piece.type === 'bishop' ? 'desert-bishop' : undefined,
      JAPAN: piece.type === 'bishop' ? 'sakura-bishop' : undefined,
      JEFF: piece.type === 'queen' ? 'nuclear-queen' : undefined,
      AUSTRALIA: piece.type === 'bishop' ? 'poison-bishop' : undefined,
      INDIA: piece.type === 'knight' ? 'shield-knight' : undefined,
      NDONGO: piece.type === 'queen' ? 'ndongo-queen' : undefined,
      MEXICO: piece.type === 'pawn' && piece.position.endsWith(piece.color === 'white' ? '4' : '5') ? 'wall-pawn' : undefined,
    };
    return `/assets/pieces/generated/${piece.color}-${special[country] ?? piece.type}.png`;
  };

  const getPieceCountry = (piece: GamePiece): string => (
    piece.color === 'white' ? gameState?.white_country : gameState?.black_country
  ) ?? 'NORMAL';

  const handleCartelBossSelect = async (pos: string) => {
    if (!playerColor) return;
    try {
      const updated = await gameAPI.setCartelBoss(session.session_id, playerColor, pos, playerId);
      setGameState(updated);
      onSessionUpdate({ ...session, game_state: updated });
    } catch {
      setError('Failed to choose El Dorado');
    }
  };

  /**
   * Show an exploding capture: the destroyed pieces (from the position before
   * the move) fly apart over the board, with the explosion's sound.
   */
  const showBlast = (blast: Blast, piecesBefore: GamePiece[], from: string | undefined,
                     travelFrom: string | undefined, withSound = true) => {
    const ghosts: BlastGhost[] = [];
    const mover = from ? piecesBefore.find(p => p.position === from) : undefined;
    if (mover) ghosts.push({ square: blast.center, src: getPieceImage(mover) });
    for (const square of blast.squares) {
      const piece = piecesBefore.find(p => p.position === square);
      if (piece) ghosts.push({ square, src: getPieceImage(piece) });
    }
    const travel = mover && travelFrom ? travelFrom : undefined;
    playExplosion(boardRef.current, blast, ghosts, playerColor === 'black', travel);
    if (withSound) playBoardSound(blast.radius > 1 ? 'big-explosion' : 'explosion', travel ? 0.11 : 0);
  };

  const commitMove = async (from: string, to: string, optimistic = false) => {
    if (!gameState) return;
    const stateBeforeMove = gameState;
    const movingPiece = gameState.pieces.find((p) => p.position === from);
    const targetPiece = gameState.pieces.find((p) => p.position === to);
    const australiaWhite = gameState.white_country === 'AUSTRALIA';
    const australiaBlack = gameState.black_country === 'AUSTRALIA';
    const isPromotion = movingPiece?.type === 'pawn' &&
      ((movingPiece.color === 'white' && to.endsWith(australiaWhite ? '1' : '8')) ||
       (movingPiece.color === 'black' && to.endsWith(australiaBlack ? '8' : '1')));

    if (isPromotion) {
      const isBossReachingTarget = isColombiaPlayer && myCartelBoss === from && to === myCartelBossTarget;
      if (!isBossReachingTarget) {
        setPromotionPending({ from, to });
        setSelectedSquare(null);
        setLegalMoves([]);
        return;
      }
    }

    // Give drag-and-drop immediate visual feedback. The authoritative response
    // replaces this simple position update, including all country side effects.
    const mexicanInPlaceCapture = movingPiece?.type === 'pawn' && targetPiece &&
      (movingPiece.color === 'white' ? gameState.white_country : gameState.black_country) === 'MEXICO';
    // One move at a time: a second one before the server answers would be
    // refused, and its rollback could undo the first move's real result.
    if (moveInFlightRef.current) return;
    let settle: (accepted: boolean) => void = () => {};
    moveInFlightRef.current = new Promise<boolean>(resolve => { settle = resolve; });
    setMoveInFlight(true);
    let accepted = false;
    let shown: GameState | null = null;
    if (optimistic && movingPiece && !isPromotion && !mexicanInPlaceCapture) {
      positionRevisionRef.current = gameState.move_count + 1;
      // An exploding capture clears its blast at once, instead of after the
      // server answers; the server's position then confirms (or corrects) it.
      const moverCountry = movingPiece.color === 'white' ? gameState.white_country : gameState.black_country;
      const blast = predictBlast(gameState.pieces, movingPiece, to, moverCountry);
      // Every move passes the turn, so show it passed: further touches become
      // premoves, and the position counts as one move newer, so a late update
      // from before this move cannot replace it.
      shown = {
        ...gameState,
        pieces: blast ? afterBlast(gameState.pieces, from, blast) : [
          ...gameState.pieces.filter(piece => piece.position !== from && piece.position !== to),
          { ...movingPiece, position: to, has_moved: true },
        ],
        current_player: movingPiece.color === 'white' ? 'black' : 'white',
        move_count: gameState.move_count + 1,
        legal_moves: {},
        premove_moves: {},
      };
      setGameState(shown);
      setSelectedSquare(null);
      setLegalMoves([]);
      legalMoveRequestsRef.current.clear();
      soundedMoveRef.current = gameState.move_count + 1;
      blastShownRef.current = gameState.move_count + 1;
      if (blast) {
        const dropped = droppedOnRef.current === to;
        showBlast(blast, gameState.pieces, from, dropped ? undefined : from);
      } else {
        playBoardSound(targetPiece ? 'capture' : 'move');
      }
    }

    try {
      const newGameState = await gameAPI.makeMove(
        session.session_id,
        from,
        to,
        isPromotion ? 'queen' : undefined,
        playerId
      );
      accepted = true;
      // The opponent's reply can arrive by the live stream first: keep the newer.
      setGameState(previous => (
        previous && previous.move_count > newGameState.move_count ? previous : newGameState
      ));
      // Keep App's session and this board on the same authoritative revision.
      // Without this, the first-mounted board advanced locally while the
      // parent retained the pre-move position until SSE (or a full rejoin).
      // The next legal-move request could then be made from a split state.
      onSessionUpdate({
        ...session,
        status: newGameState.game_over ? 'finished' : session.status,
        game_state: newGameState,
      });
      setSelectedSquare(null);
      setLegalMoves([]);
      setError('');
      if (newGameState.game_over) setGameEnded(true);
    } catch (err: any) {
      if (shown) {
        // Undo only our own preview, never a newer position from the server.
        const preview = shown;
        setGameState(previous => {
          if (previous !== preview) return previous;
          positionRevisionRef.current = stateBeforeMove.move_count;
          return stateBeforeMove;
        });
      }
      const detail = err?.response?.data?.detail;
      const requestId = err?.response?.headers?.['x-request-id'];
      const opponentCountry = playerColor === 'white' ? gameState.black_country : gameState.white_country;
      if (targetPiece && targetPiece.color !== playerColor && opponentCountry === 'INDIA') {
        setError("India's 2-attacker rule: you need a second piece also attacking that square to capture it.");
      } else {
        const fallback = isPromotion ? 'Failed to promote' : 'Failed to make move';
        setError(`${detail || fallback}${requestId ? ` · Ref ${requestId}` : ''}`);
      }
      console.error('Move rejected', { detail, requestId, error: err });
    } finally {
      moveInFlightRef.current = null;
      setMoveInFlight(false);
      settle(accepted);
    }
  };

  const canPremove = (): boolean => (
    !!gameState && !!playerColor && !isSpectator && viewingIndex === null && !gameState.game_over &&
    session.status === 'playing' && gameState.current_player !== playerColor && !needsCartelBossSelection
  );

  const queuePremove = async (from: string, to: string) => {
    if (!gameState || !playerColor) return;
    setSelectedSquare(null);
    setLegalMoves([]);
    // One premove at a time: a new one replaces the queued one (the server
    // does the same).
    const mover = gameState.pieces.find(p => p.position === from);
    const country = playerColor === 'white' ? gameState.white_country : gameState.black_country;
    const lastRank = (playerColor === 'white') !== (country === 'AUSTRALIA') ? '8' : '1';
    const premove: Premove = {
      from, to, promotion: mover?.type === 'pawn' && to.endsWith(lastRank) ? 'queen' : null,
    };
    setPremoves([premove]);
    premoveRequestsRef.current += 1;
    try {
      // Premoved while our own move is still on its way: send the premove once
      // the move is accepted, or drop it if the move was refused.
      if (moveInFlightRef.current && !(await moveInFlightRef.current)) {
        setPremoves([]);
        return;
      }
      setPremoves(await gameAPI.addPremove(session.session_id, from, to, premove.promotion, playerId));
      setError('');
    } catch (err: any) {
      setPremoves(previous => previous.filter(p => p !== premove));
      const detail = err?.response?.data?.detail;
      if (err?.response?.status === 409 && typeof detail === 'string' && detail.startsWith('It is your turn')) {
        // The opponent moved while we were premoving: just play it.
        premoveRequestsRef.current -= 1;
        await commitMove(from, to, true);
        return;
      }
      setError(detail ? `Couldn't queue premove: ${detail}` : 'Couldn’t queue the premove.');
    } finally {
      if (premoveRequestsRef.current > 0) premoveRequestsRef.current -= 1;
    }
  };

  const cancelPremoves = (): boolean => {
    if (premoves.length === 0) return false;
    setPremoves([]);
    setSelectedSquare(null);
    gameAPI.clearPremoves(session.session_id, playerId).catch(err => console.error('Premove cancel failed', err));
    return true;
  };
  cancelPremovesRef.current = cancelPremoves;

  // Where the piece could go in the current position: a guide only. Other
  // squares can still be premoved (a capture may become possible once the
  // opponent moves); the server checks the premove when it plays it.
  const premoveTargets = (square: string): string[] => gameState?.premove_moves?.[square] ?? [];

  const handlePremoveClick = (square: string) => {
    // Touching the board with a premove queued takes it back first, so the
    // next one is planned from the real position.
    if (cancelPremoves()) return;
    const piece = gameState!.pieces.find(p => p.position === square);
    const ownPiece = piece && piece.color === playerColor;
    if (selectedSquare === square) {
      setSelectedSquare(null);
    } else if (ownPiece) {
      setSelectedSquare(square);
      setLegalMoves(premoveTargets(square));
    } else if (selectedSquare) {
      void queuePremove(selectedSquare, square);
    }
  };

  const loadLegalMoves = (from: string): Promise<string[]> => {
    if (!gameState) return Promise.resolve([]);
    // Servers send every destination with the position: no request needed.
    if (gameState.legal_moves) return Promise.resolve(gameState.legal_moves[from] ?? []);
    const key = `${gameState.move_count}:${from}`;
    const cached = legalMoveRequestsRef.current.get(key);
    if (cached) return cached;
    const request = gameAPI.getLegalMoves(session.session_id, from).catch((error) => {
      legalMoveRequestsRef.current.delete(key);
      throw error;
    });
    legalMoveRequestsRef.current.set(key, request);
    return request;
  };

  const handleSquareClick = async (square: string) => {
    if (!gameState || needsCartelBossSelection) return;
    if (isSpectator) return;
    if (viewingIndex !== null) {
      setError('Return to live to make moves (click "Live" or press →)');
      return;
    }
    if (canPremove()) {
      handlePremoveClick(square);
      return;
    }

    try {
      const piece = gameState?.pieces.find((p) => p.position === square);

      // Deselect if clicking the same square
      if (selectedSquare === square) {
        setSelectedSquare(null);
        setLegalMoves([]);
        return;
      }

      // If a square is selected and target is a legal move, make the move
      if (selectedSquare && legalMoves.includes(square)) {
        // Show the move at once, as a drop does; the server's answer
        // replaces it (or rolls it back if refused).
        await commitMove(selectedSquare, square, true);
        return;
      }

      // Try to select a piece
      if (piece) {
        if (!playerColor) return;  // should not reach here (spectators exit early above)

        if (piece.color !== playerColor) {
          setError(`That's the opponent's piece! (You: ${playerColor}, Piece: ${piece.color})`);
          return;
        }

        if (piece.color !== gameState?.current_player) {
          setError(`It's not your turn! Current player: ${gameState?.current_player}`);
          return;
        }

        // Select the piece and get its legal moves
        setSelectedSquare(square);
        try {
          const moves = await loadLegalMoves(square);
          setLegalMoves(moves);
          setError('');
        } catch (err: any) {
          const detail = err?.response?.data?.detail;
          // A rejected piece that the live board says belongs to us means the
          // browser and authoritative game diverged.  Repair the board now
          // instead of leaving ghost pieces selectable until a reload.
          if (detail === 'Not your piece' || detail === 'No piece at position') {
            try {
              const authoritative = await gameAPI.getSession(session.session_id, playerId);
              onSessionUpdate(authoritative);
              if (authoritative.game_state) setGameState(authoritative.game_state);
              setSelectedSquare(null);
              setLegalMoves([]);
              setError('The board changed on the server. Position restored.');
              return;
            } catch (syncError) {
              console.error('Board resync failed', syncError);
            }
          }
          setError(detail ? `Couldn't show moves: ${detail}` : 'Couldn’t reach the game server. Tap the piece again.');
          console.error(err);
        }
      } else {
        // Clicked empty square: deselect if a piece was selected, otherwise do nothing
        if (selectedSquare) {
          setSelectedSquare(null);
          setLegalMoves([]);
        }
      }
    } catch (err) {
      setError('Error processing click');
      console.error(err);
    }
  };

  const handlePiecePointerDown = (event: React.PointerEvent<HTMLSpanElement>, piece: GamePiece) => {
    if (!gameState || needsCartelBossSelection || isSpectator || viewingIndex !== null) return;
    if (!playerColor || piece.color !== playerColor) return;
    if (piece.color !== gameState.current_player && !canPremove()) return;
    if (event.button !== 0) return;
    if (canPremove() && cancelPremoves()) return;  // take back the queued premove first

    event.currentTarget.setPointerCapture(event.pointerId);
    const square = event.currentTarget.closest('.square') as HTMLElement | null;
    const size = square?.getBoundingClientRect().width ?? 64;
    dragStartRef.current = {
      x: event.clientX,
      y: event.clientY,
      from: piece.position,
      src: getPieceImage(piece),
      size,
      activated: false,
    };
    // Start the only legal-move lookup at pointer-down rather than after the
    // drag threshold. Most of its latency is hidden inside the user's gesture.
    dragMovesRef.current = loadLegalMoves(piece.position).catch(() => []);
  };

  const activatePieceDrag = (dragStart: NonNullable<typeof dragStartRef.current>, x: number, y: number) => {
    dragStart.activated = true;
    suppressClickRef.current = true;
    setDraggingSquare(dragStart.from);
    setDragGhost({ src: dragStart.src, size: dragStart.size, x, y });
    if (canPremove()) {
      // No destinations to show: a premove is checked when it is played.
      setSelectedSquare(dragStart.from);
      setLegalMoves(premoveTargets(dragStart.from));
      dragMovesRef.current = Promise.resolve([]);
      return;
    }
    if (selectedSquare === dragStart.from && legalMoves.length > 0) {
      // Re-grabbing the currently selected piece should not blink its legal
      // destinations away or repeat a network request.
      dragMovesRef.current = Promise.resolve(legalMoves);
      return;
    }
    setSelectedSquare(dragStart.from);
    setLegalMoves([]);
    const requestedRevision = gameState?.move_count ?? -1;
    dragMovesRef.current = loadLegalMoves(dragStart.from)
      .then((moves) => {
        if (positionRevisionRef.current === requestedRevision) {
          setLegalMoves(moves);
          setError('');
        }
        return moves;
      })
      .catch(async (err: any) => {
        const detail = err?.response?.data?.detail;
        if (detail === 'Not your piece' || detail === 'No piece at position') {
          try {
            const authoritative = await gameAPI.getSession(session.session_id, playerId);
            onSessionUpdate(authoritative);
            if (authoritative.game_state) setGameState(authoritative.game_state);
            setSelectedSquare(null);
            setLegalMoves([]);
            setError('The board changed on the server. Position restored.');
            return [];
          } catch (syncError) {
            console.error('Drag board resync failed', syncError);
          }
        }
        setError(detail ? `Couldn't show moves: ${detail}` : 'Couldn’t reach the game server. Try the piece again.');
        console.error(err);
        return [];
      });
  };

  const handlePiecePointerMove = (event: React.PointerEvent<HTMLSpanElement>) => {
    const dragStart = dragStartRef.current;
    if (!dragStart) return;
    const distance = Math.hypot(event.clientX - dragStart.x, event.clientY - dragStart.y);
    if (!dragStart.activated) {
      if (distance < 4) return;
      activatePieceDrag(dragStart, event.clientX, event.clientY);
    }
    event.preventDefault();
    if (dragGhostRef.current) {
      dragGhostRef.current.style.transform = `translate3d(${event.clientX}px, ${event.clientY}px, 0) translate(-50%, -50%) scale(1.04)`;
    }
  };

  const handlePiecePointerUp = async (event: React.PointerEvent<HTMLSpanElement>) => {
    const dragStart = dragStartRef.current;
    if (!dragStart) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);

    if (!dragStart.activated) {
      dragStartRef.current = null;
      return;
    }
    event.preventDefault();
    event.stopPropagation();

    const target = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>('.square');
    const targetSquare = target?.dataset.square;

    // Always end the visual drag before doing any network work. Previously an
    // awaited legal-move request left the ghost attached to the cursor.
    dragStartRef.current = null;
    setDraggingSquare(null);
    setDragGhost(null);
    window.setTimeout(() => { suppressClickRef.current = false; }, 0);

    // Dropping back on the source is a no-op, not a deselection. Keep the same
    // piece and its destination markers selected.
    if (!targetSquare || targetSquare === dragStart.from) return;

    // Do not hold the dropped piece hostage to a separate legal-moves request.
    // The move endpoint is authoritative and validates every country rule;
    // optimistic rendering is rolled back if the server rejects the square.
    droppedOnRef.current = targetSquare;
    if (canPremove()) {
      await queuePremove(dragStart.from, targetSquare);
      return;
    }
    await commitMove(dragStart.from, targetSquare, true);
  };

  const handlePiecePointerCancel = (event: React.PointerEvent<HTMLSpanElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
    dragStartRef.current = null;
    setDraggingSquare(null);
    setDragGhost(null);
    window.setTimeout(() => { suppressClickRef.current = false; }, 0);
  };

  const handlePromotion = async (piece: string) => {
    if (!promotionPending) return;
    try {
      const newGameState = await gameAPI.makeMove(
        session.session_id,
        promotionPending.from,
        promotionPending.to,
        piece,
        playerId
      );
      setGameState(newGameState);
      setPromotionPending(null);
      setError('');
      if (newGameState.game_over) setGameEnded(true);
    } catch (err) {
      setError('Failed to promote pawn');
      setPromotionPending(null);
      console.error(err);
    }
  };

  const handleResign = () => {
    if (!playerColor) return;
    setResignConfirming(true);
  };

  const confirmResign = async () => {
    setResignConfirming(false);
    if (!playerColor) return;
    try {
      const newGameState = await gameAPI.resign(session.session_id, playerColor, playerId);
      setGameState(newGameState);
      setGameEnded(true);
    } catch (err) {
      setError('Failed to resign');
      console.error(err);
    }
  };

  const handleDrawAction = async (action: 'offer' | 'accept' | 'decline') => {
    if (!playerColor) return;
    try {
      const updated = await gameAPI.drawAction(session.session_id, playerColor, action, playerId);
      onSessionUpdate(updated);
      if (updated.game_state) setGameState(updated.game_state);
      // The bot answers an offer immediately. Without a message a declined
      // offer looked like the button did nothing.
      setError(action === 'offer' && botColor && !updated.game_state?.game_over
        ? 'The bot declined your draw offer.' : '');
      if (updated.game_state?.game_over) {
        setGameState(updated.game_state);
        setGameEnded(true);
      }
    } catch (err) {
      setError('Draw action failed');
      console.error(err);
    }
  };

  // Country rules that change the board beyond the move (boardEffects): a poisoned piece
  // dying, France's queen leaving, Russia's nesting doll, promotions, USA's in-place capture.
  const showEffects = (index: number) => {
    const history = gameState?.move_history ?? [];
    const entry = history[index], previous = history[index - 1];
    if (!gameState || !entry || !previous) return;
    playEffects(boardRef.current,
                effectsOfMove(previous.pieces, entry.pieces, entry,
                              { white: gameState.white_country, black: gameState.black_country }, entry.blast?.squares),
                getPieceImage, playerColor === 'black');
  };
  const placement: GamePiece[] = !gameState ? [] : viewingIndex !== null
    ? (gameState.move_history?.[viewingIndex]?.pieces ?? gameState.pieces)
    : withPremoves(gameState.pieces, premoves, playerColor);
  const placementKey = placement.map(p => `${p.position}:${p.color}:${p.type}`).sort().join(',');
  useLayoutEffect(() => {
    const before = placementRef.current;
    placementRef.current = placement;
    const viewedBefore = viewedRef.current;
    viewedRef.current = viewingIndex;
    if (!before || !gameState) return;
    const dropped = droppedOnRef.current;
    droppedOnRef.current = null;
    const travels = piecesThatTravelled(before, placement).filter(t => t.to !== dropped);
    slidePieces(boardRef.current, travels, playerColor === 'black');
    // An explosion in a move that just arrived (the opponent's, a bot's, a
    // premove's), or one stepped onto in the move list.
    let exploded = false;
    const history = gameState.move_history ?? [];
    if (viewingIndex === null && gameState.move_count > blastShownRef.current) {
      const fresh = gameState.move_count - blastShownRef.current;
      blastShownRef.current = gameState.move_count;
      if (fresh <= 2) {   // a longer jump is a resync, not moves to watch
        for (let i = gameState.move_count; i > gameState.move_count - fresh; i--) {
          const entry = history[i];
          if (entry?.blast && history[i - 1]) {
            showBlast(entry.blast, history[i - 1].pieces, entry.from, entry.from, gameState.move_count > soundedMoveRef.current);
            exploded = true;
            break;
          }
        }
      }
    } else if (viewingIndex !== null && viewedBefore !== null && viewingIndex === viewedBefore + 1) {
      showEffects(viewingIndex);
      const entry = history[viewingIndex];
      if (entry?.blast && history[viewingIndex - 1]) {
        showBlast(entry.blast, history[viewingIndex - 1].pieces, entry.from, entry.from, false);
      }
    }
    // Effects of moves now in the server's record (ours included, once it confirms them).
    const recorded = history.length - 1;
    if (viewingIndex === null && recorded > effectsShownRef.current) {
      if (recorded - effectsShownRef.current <= 2) {
        for (let i = effectsShownRef.current + 1; i <= recorded; i++) showEffects(i);
      }
      effectsShownRef.current = recorded;
    }
    if (viewingIndex === null && gameState.move_count > soundedMoveRef.current) {
      soundedMoveRef.current = gameState.move_count;
      if (!exploded || gameState.game_over) {
        playBoardSound(gameState.game_over ? 'end' : placement.length < before.length ? 'capture' : 'move',
                       exploded ? 0.45 : 0);
      }
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placementKey, gameState?.move_history?.length]);

  const squareUnder = (event: React.PointerEvent): string | null =>
    document.elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>('.square')?.dataset.square ?? null;

  const handleBoardPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button === 2 && cancelPremoves()) {
      event.preventDefault();  // a right-click first cancels queued premoves
      return;
    }
    if (event.button === 2) {
      const from = squareUnder(event);
      if (!from) return;
      event.preventDefault();
      markStartRef.current = { from, color: markColor(event) };
      try {
        event.currentTarget.setPointerCapture(event.pointerId);  // keep the drag if it leaves the board
      } catch { /* pointer already gone */ }
    } else if (event.button === 0 && marks.length > 0) {
      setMarks([]);  // any left click clears the drawing
    }
  };

  const handleBoardPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const start = markStartRef.current;
    if (!start) return;
    const to = squareUnder(event);
    setMarkPreview(to && to !== start.from ? { kind: 'arrow', from: start.from, to, color: start.color } : null);
  };

  const handleBoardPointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    const start = markStartRef.current;
    if (!start || event.button !== 2) return;
    markStartRef.current = null;
    setMarkPreview(null);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    const to = squareUnder(event);
    if (!to) return;
    setMarks(current => toggleMark(current, to === start.from
      ? { kind: 'square', at: to, color: start.color }
      : { kind: 'arrow', from: start.from, to, color: start.color }));
  };

  const toggleSound = () => {
    setSoundMuted(!soundMuted);
    setSoundMutedState(!soundMuted);
  };

  if (!gameState) {
    return <div className="game-board">Loading game...</div>;
  }

  const isFlipped = playerColor === 'black';
  const displayedPieces: GamePiece[] = placement;

  const getDisplayedPieceAt = (file: number, rank: number): GamePiece | undefined => {
    const notation = coordinatesToNotation(file, rank);
    return displayedPieces.find((p) => p.position === notation);
  };

  // Captured/removed pieces: initial snapshot vs currently displayed board
  const initialPieces = gameState.move_history[0]?.pieces ?? [];
  const PIECE_ORDER = ['queen', 'rook', 'bishop', 'knight', 'pawn'];

  const getMissing = (color: 'white' | 'black') => {
    const init: Record<string, number> = {};
    const now: Record<string, number> = {};
    for (const p of initialPieces) if (p.color === color) init[p.type] = (init[p.type] ?? 0) + 1;
    for (const p of displayedPieces) if (p.color === color) now[p.type] = (now[p.type] ?? 0) + 1;
    const result: Array<{ type: string; color: 'white' | 'black' }> = [];
    for (const type of PIECE_ORDER) {
      const diff = (init[type] ?? 0) - (now[type] ?? 0);
      for (let i = 0; i < Math.max(0, diff); i++) result.push({ type, color });
    }
    return result;
  };

  // Top bar = pieces the top-side player captured (opponent's losses).
  // White is at the bottom by default; board flips when playerColor === 'black'.
  const topBar    = isFlipped ? getMissing('black') : getMissing('white');
  const bottomBar = isFlipped ? getMissing('white') : getMissing('black');
  // The side ahead on material shows "+N" beside what it has taken: the value of the
  // other side's losses minus its own, each piece at its own country's value.
  const lost = (color: 'white' | 'black') => materialLost(initialPieces, displayedPieces, color,
    color === 'white' ? gameState.white_country : gameState.black_country);
  const whiteLead = lost('black') - lost('white');
  const leadOf = (color: 'white' | 'black') => leadLabel(color === 'white' ? whiteLead : -whiteLead);

  const isActive = !gameState.game_over;
  // Bot games have no clock for either side.
  const untimed = Boolean(botColor || gameState.untimed);
  const clockSeconds = (color: 'white' | 'black') =>
    (color === 'white' ? session.game_state?.white_time : session.game_state?.black_time) ?? 900;
  const topActive    = isActive && (isFlipped ? gameState.current_player === 'white' : gameState.current_player === 'black');
  const bottomActive = isActive && (isFlipped ? gameState.current_player === 'black' : gameState.current_player === 'white');
  const topColor: 'white' | 'black' = isFlipped ? 'white' : 'black';
  const bottomColor: 'white' | 'black' = isFlipped ? 'black' : 'white';
  const playerMeta = (color: 'white' | 'black') => {
    const country = color === 'white' ? gameState.white_country : gameState.black_country;
    const username = color === 'white' ? session.white_username : session.black_username;
    return { username: username ?? color, country: COUNTRY_DESCRIPTIONS[country], color };
  };

  const countryCode = (country: string): string => ({
    USA: 'US', UK: 'GB', FRANCE: 'FR', GERMANY: 'DE', RUSSIA: 'RU', INDIA: 'IN',
    VATICAN_CITY: 'VA', SAUDI_ARABIA: 'SA', JEFF: 'JF', NDONGO: 'ND', JAPAN: 'JP',
    AUSTRALIA: 'AU', MEXICO: 'MX', COLOMBIA: 'CO', NORMAL: '—',
  }[country] ?? country.slice(0, 2).toUpperCase());

  const squares = [];
  for (let rank = 7; rank >= 0; rank--) {
    for (let file = 0; file < 8; file++) {
      const notation = coordinatesToNotation(file, rank);
      const piece = getDisplayedPieceAt(file, rank);
      const isSelected = viewingIndex === null && selectedSquare === notation;
      const isPremove = viewingIndex === null && premoves.some(p => p.from === notation || p.to === notation);
      const isLegal = viewingIndex === null && legalMoves.includes(notation);
      // a1 is dark in a regulation chessboard; therefore a8 is light.
      const isLight = (file + rank) % 2 === 1;
      // Target square — only visible to the owning Colombia player
      const isTarget = isColombiaPlayer && notation === myCartelBossTarget;
      const isPoisoned = piece !== undefined && (gameState.poisoned_squares ?? []).includes(notation);
      // Only show the El Dorado piece highlight to the owning player
      const isCartelBoss = piece !== undefined && playerColor !== null && piece.color === playerColor && notation === myCartelBoss;
      const power = piece ? getPiecePower(piece, isCartelBoss) : null;

      // Show rank number on the leftmost visible column, file letter on the bottom visible row
      const showRank = isFlipped ? file === 7 : file === 0;
      const showFile = isFlipped ? rank === 7 : rank === 0;

      squares.push(
        <button
          type="button"
          key={notation}
          data-square={notation}
          className={`square ${isLight ? 'light' : 'dark'} ${isSelected ? 'selected' : ''} ${
            isLegal ? 'legal-move' : ''
          } ${isPoisoned ? 'poisoned-piece' : ''} ${isCartelBoss ? 'cartel-boss' : ''} ${isTarget ? 'target-square' : ''} ${isPremove ? 'premove-square' : ''}`}
          onClick={() => {
            if (suppressClickRef.current) {
              suppressClickRef.current = false;
              return;
            }
            handleSquareClick(notation);
          }}
          aria-label={`${notation}${piece ? `, ${piece.color} ${piece.type}` : ', empty'}${isLegal ? ', legal destination' : ''}`}
          aria-pressed={isSelected}
        >
          {showRank && <span className="coord-rank">{rank + 1}</span>}
          {showFile && <span className="coord-file">{'abcdefgh'[file]}</span>}
          {piece && (
            <span
              className={`piece piece-generated piece-${piece.color} ${getPieceSpecialClass(piece)}${draggingSquare === notation ? ' piece-is-dragging' : ''}`}
              data-piece={`${piece.color}-${piece.type}`}
              data-country={getPieceCountry(piece)}
              onPointerDown={(event) => handlePiecePointerDown(event, piece)}
              onPointerMove={handlePiecePointerMove}
              onPointerUp={handlePiecePointerUp}
              onPointerCancel={handlePiecePointerCancel}
              onLostPointerCapture={handlePiecePointerCancel}
            >
              <img
                className="piece-img piece-img--generated"
                src={getPieceImage(piece)}
                alt=""
                draggable={false}
              />
            </span>
          )}
          {power && <img className="piece-power-badge" src={`/assets/power-badges/${power}.png`} alt={`${power} ability`} />}
          {isLegal && <div className="legal-indicator" />}
        </button>
      );
    }
  }

  const isCurrentPlayer = playerColor === gameState.current_player;
  const opponentLastActive = playerColor === 'white' ? session.black_last_active : session.white_last_active;
  const endingLabel: Record<string, string> = {
    royal_capture: 'The losing side’s royal piece was captured.',
    royal_destroyed: 'The losing side’s royal piece was destroyed by a country ability.',
    self_destruction: 'A country ability destroyed the moving side’s royal piece.',
    timeout: 'The clock ran out.',
    resignation: 'The game ended by resignation.',
    abandonment: 'The absent player forfeited the game.',
    draw_agreement: 'Both sides agreed to a draw.',
    draw_repetition: 'The same position occurred three times.',
    no_legal_moves: 'No legal moves remained.',
  };

  return (
    <div className="game-container">
      {dragGhost && (
        <img
          ref={dragGhostRef}
          className="piece-drag-ghost"
          src={dragGhost.src}
          alt=""
          style={{
            width: dragGhost.size,
            height: dragGhost.size,
            transform: `translate3d(${dragGhost.x}px, ${dragGhost.y}px, 0) translate(-50%, -50%) scale(1.04)`,
          }}
        />
      )}
      {resignConfirming && (
        <div className="game-end-modal promotion-pending">
          <div className="game-end-content resign-confirm-modal">
            <h2>RESIGN?</h2>
            <p className="resign-confirm-text">Are you sure you want to give up?</p>
            <div className="resign-confirm-btns">
              <button className="play-again-btn decline-btn" onClick={confirmResign}>
                <UiIcon name="flag" size={17} /> Confirm resignation
              </button>
              <button className="play-again-btn" onClick={() => setResignConfirming(false)}>
                <UiIcon name="close" size={17} /> Keep playing
              </button>
            </div>
          </div>
        </div>
      )}
      {promotionPending && (
        <div className="game-end-modal">
          <div className="game-end-content">
            <h2>Promote Pawn</h2>
            <p>Choose a piece to promote to:</p>
            <div className="promotion-options">
              {['queen', 'rook', 'bishop', 'knight'].map((p) => (
                <button key={p} className="play-again-btn" onClick={() => handlePromotion(p)}>
                  <img className="promotion-piece-img" src={`/assets/pieces/generated/${playerColor ?? 'white'}-${p}.png`} alt="" />
                  {p.charAt(0).toUpperCase() + p.slice(1)}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {needsCartelBossSelection && gameState && (
        <div className="game-end-modal">
          <div className="game-end-content gulag-picker-modal">
            <h2>Choose Your El Dorado</h2>
            {myCartelBossTarget && (
              <p className="gulag-instructions">
                Your secret target square is <strong>{myCartelBossTarget}</strong>. If El Dorado
                reaches it, it becomes a queen. Pick which piece will be El Dorado.
              </p>
            )}
            <div className="cartel-boss-picker">
              {gameState.pieces
                .filter(p => p.color === playerColor && p.type !== 'queen' && p.type !== 'king')
                .sort((a, b) => a.position.localeCompare(b.position))
                .map(p => (
                  <button
                    key={p.position}
                    className="cartel-boss-pawn-btn"
                    onClick={() => handleCartelBossSelect(p.position)}
                    title={`${p.type} at ${p.position}`}
                  >
                    <img className="cartel-boss-piece-img" src={getPieceImage(p)} alt="" />
                    <span className="cartel-boss-pawn-label">{p.position}</span>
                  </button>
                ))}
            </div>
            <p className="gulag-hint">Your opponent cannot see which piece you pick or the target square.</p>
          </div>
        </div>
      )}

      {bossBannerMsg && (
        <div className="boss-captured-banner">
          <span className="boss-captured-text">{bossBannerMsg}</span>
        </div>
      )}

      {showEndModal && isOver && gameState && (
        <EndModalFrame onClose={() => setShowEndModal(false)}>
            <button type="button" className="result-close" onClick={() => setShowEndModal(false)}
                    aria-label="Close and view the board" title="View the board (Esc)">
              <UiIcon name="close" size={18} />
            </button>
            <span className="modal-eyebrow">Final position</span>
            <h2>Game complete</h2>
            {gameState.winner ? (
              <>
                <p className="winner-announcement">{gameState.winner.toUpperCase()} WINS!</p>
                <p className="result-message">
                  {playerColor === gameState.winner ? (
                    <span className="you-won">YOU WON!</span>
                  ) : (
                    <span className="you-lost">You lost.</span>
                  )}
                </p>
              </>
            ) : (
              <>
                <p className="winner-announcement">DRAW</p>
                <p className="result-message">
                  <span className="you-draw">The game ended in a draw.</span>
                </p>
              </>
            )}
            {gameState.termination_reason && (
              <p className="result-message">{endingLabel[gameState.termination_reason] ?? 'The game has ended.'}</p>
            )}
            {/* Rating change for ranked games */}
            {playerColor && session.game_type === 'ranked' && (() => {
              const change = playerColor === 'white' ? session.white_elo_change : session.black_elo_change;
              if (change === null || change === undefined) return null;
              return (
                <p className={`gs-rating-result ${change >= 0 ? 'gs-rating-result--pos' : 'gs-rating-result--neg'}`}>
                  {change >= 0 ? `+${change}` : `${change}`} rating
                </p>
              );
            })()}
            {!isSpectator && (
              <div className="rematch-area">
                {session.rematch_declined ? (
                  <p className="rematch-status">Rematch declined.</p>
                ) : session.rematch_requested_by === playerColor ? (
                  <div className="rematch-state rematch-state--waiting"><UiIcon name="refresh" size={18} /><div><strong>Rematch signal sent</strong><span>Waiting for your opponent to accept</span></div></div>
                ) : session.rematch_requested_by ? (
                  <div className="rematch-request-popup">
                    <div className="rematch-state rematch-state--incoming"><UiIcon name="refresh" size={18} /><div><strong>Rematch requested</strong><span>Your opponent is ready for another game</span></div></div>
                    <div style={{ display: 'flex', gap: '10px', justifyContent: 'center' }}>
                      <button onClick={onRematch} className="play-again-btn rematch-btn"><UiIcon name="check" size={17} /> Accept</button>
                      <button onClick={onDeclineRematch} className="play-again-btn decline-btn"><UiIcon name="close" size={17} /> Decline</button>
                    </div>
                  </div>
                ) : (
                  <button onClick={onRematch} className="play-again-btn rematch-btn"><UiIcon name="refresh" size={17} /> Rematch</button>
                )}
              </div>
            )}
            <button
              className="play-again-btn review-btn"
              style={{ marginTop: '8px' }}
              onClick={onOpenAnalysis}
            >
              <UiIcon name="search" size={17} /> Open in Game Review
            </button>
            <button
              className="play-again-btn"
              style={{ marginTop: '8px' }}
              onClick={() => setShowEndModal(false)}
            >
              <UiIcon name="eye" size={17} /> View board
            </button>
            <button
              onClick={onGoHome}
              className="play-again-btn"
              style={{ marginTop: '8px' }}
            >
              New Game
            </button>
        </EndModalFrame>
      )}
      <div className="game-info">
        <div className="game-status">
          <div className="game-status-header">
            <h2>Match</h2>
          </div>

          {/* Player rows */}
          {(['white', 'black'] as const).map(color => {
            const country = color === 'white' ? gameState.white_country : gameState.black_country;
            const username = color === 'white' ? session.white_username : session.black_username;
            const desc = COUNTRY_DESCRIPTIONS[country];
            const isActive = gameState.current_player === color && !gameState.game_over;
            return (
              <div key={color} className={`gs-player-row${isActive ? ' gs-player-row--active' : ''}`}>
                <span className="gs-color-dot" style={{ background: color === 'white' ? '#e8eaff' : '#1a1c2c', border: '2px solid #5b6fff' }} />
                <span className="gs-player-name">{username ?? (color === 'white' ? 'White' : 'Black')}</span>
                <button className="gs-country gs-country-link" onClick={() => setShowRules(true)} title={`View ${desc?.name ?? country} abilities`}>
                  <span className="country-code-mark">{countryCode(country)}</span> {desc?.name ?? country}
                </button>
              </div>
            );
          })}

          <p className="gs-move-count">Move #{gameState.move_count}</p>

          {/* Glicko-2 projection — only for ranked games with rating data */}
          {!isSpectator && playerColor && session.game_type === 'ranked' &&
           session.white_glicko_rating && session.black_glicko_rating && (
            (() => {
              const myR   = playerColor === 'white' ? session.white_glicko_rating! : session.black_glicko_rating!;
              const myRD  = playerColor === 'white' ? (session.white_glicko_rd ?? 350) : (session.black_glicko_rd ?? 350);
              const oppR  = playerColor === 'white' ? session.black_glicko_rating! : session.white_glicko_rating!;
              const oppRD = playerColor === 'white' ? (session.black_glicko_rd ?? 350) : (session.white_glicko_rd ?? 350);
              const winDelta  = _g2project(myR, myRD, oppR, oppRD, 1.0);
              const lossDelta = _g2project(myR, myRD, oppR, oppRD, 0.0);
              return (
                <div className="gs-rating-projection">
                  <span className="gs-proj-win">+{winDelta} win</span>
                  <span className="gs-proj-sep">/</span>
                  <span className="gs-proj-loss">{lossDelta} loss</span>
                </div>
              );
            })()
          )}

          {isSpectator
            ? <p className="spectating-label">👁 Spectating</p>
            : <p>You are: <strong>{playerColor?.toUpperCase() || 'Unknown'}</strong></p>
          }
          {viewingIndex !== null ? (
            <div className="viewing-banner">
              <span>
                {viewingIndex === 0
                  ? 'Start position'
                  : `After move ${viewingIndex}`}
              </span>
              {gameState.game_over ? (
                <button className="live-btn" onClick={() => setShowEndModal(true)}>
                  Show result
                </button>
              ) : (
                <button className="live-btn" onClick={() => setViewingIndex(null)}>
                  ▶ Live
                </button>
              )}
            </div>
          ) : gameState.game_over ? (
            <div className="game-over-status" role="status">
              <span>
                {!gameState.winner ? 'Draw'
                  : playerColor === gameState.winner ? 'You won'
                  : playerColor ? 'You lost'
                  : `${gameState.winner === 'white' ? 'White' : 'Black'} won`}
              </span>
              {!showEndModal && endRevealRef.current === 'shown' && (
                <button className="live-btn" onClick={() => setShowEndModal(true)}>Show result</button>
              )}
            </div>
          ) : isSpectator ? (
            !gameState.game_over && (
              <p className="waiting">
                {gameState.current_player === 'white' ? '⬜ White' : '⬛ Black'}'s turn
              </p>
            )
          ) : botThinking && gameState.current_player === botColor ? (
            <p className="waiting">🤖 Bot is thinking...</p>
          ) : isCurrentPlayer ? (
            <p className="your-turn">Your turn!</p>
          ) : (
            <p className="waiting">Waiting for opponent...</p>
          )}
          {error && <p className="error">{error}</p>}
          {premoves.length > 0 && !gameState.game_over && (
            <p className="premove-hint" role="status">Premove set · right-click or press Esc to cancel</p>
          )}
          {!isSpectator && !botColor && !gameState.game_over && (
            <AbandonmentWarning opponentLastActive={opponentLastActive} />
          )}
          {!isSpectator && !gameState.game_over && (
            <div className="in-game-actions">
              {session.draw_offered_by && session.draw_offered_by !== playerColor ? (
                <div className="draw-offer-incoming">
                  <div className="draw-offer-heading"><span className="draw-offer-seal"><UiIcon name="handshake" size={19} /></span><div><small>Diplomatic channel</small><p className="draw-offer-text">Opponent proposes peace</p></div></div>
                  <p className="draw-offer-detail">End the match at the current position?</p>
                  <div className="draw-offer-btns">
                    <button className="btn-accept-draw" onClick={() => handleDrawAction('accept')}><UiIcon name="check" size={15} /> Accept</button>
                    <button className="btn-decline-draw" onClick={() => handleDrawAction('decline')}><UiIcon name="close" size={15} /> Decline</button>
                  </div>
                </div>
              ) : session.draw_offered_by === playerColor ? (
                <div className="draw-waiting"><span className="draw-waiting-pulse" /><span>Peace offer awaiting response</span></div>
              ) : (
                <button className="btn-offer-draw" onClick={() => handleDrawAction('offer')}><UiIcon name="handshake" size={16} /> Offer draw</button>
              )}
              <button className="btn-resign" onClick={handleResign}><UiIcon name="flag" size={16} /> Resign</button>
              <button className="btn-sound" onClick={toggleSound} aria-pressed={!soundMuted}
                      title={soundMuted ? 'Turn move sounds on' : 'Turn move sounds off'}>
                <UiIcon name={soundMuted ? 'mute' : 'sound'} size={16} /> {soundMuted ? 'Sound off' : 'Sound on'}
              </button>
            </div>
          )}
          {isColombiaPlayer && myCartelBossTarget && (
            <p style={{ marginTop: '8px' }}>
              Target: <strong>{myCartelBossTarget}</strong>
            </p>
          )}
          {isColombiaPlayer && myCartelBoss && !myCartelBossDead && (
            <p style={{ marginTop: '4px' }}>
              El Dorado: <strong>{myCartelBoss}</strong>
            </p>
          )}
          {isColombiaPlayer && myCartelBossDead && (
            <p className="error" style={{ marginTop: '8px' }}>
              ☠ El Dorado captured
            </p>
          )}
        </div>

        {/* Move history list */}
        {gameState.move_history && gameState.move_history.length > 1 && (
          <div className="move-history-panel">
            <h3>Moves</h3>
            <div className="move-history-list">
              {/* Group into pairs: white move + black move per row */}
              {Array.from(
                { length: Math.ceil((gameState.move_history.length - 1) / 2) },
                (_, pairIdx) => {
                  const whiteEntry: HistoryEntry | undefined = gameState.move_history[pairIdx * 2 + 1];
                  const blackEntry: HistoryEntry | undefined = gameState.move_history[pairIdx * 2 + 2];
                  const whiteIdx = pairIdx * 2 + 1;
                  const blackIdx = pairIdx * 2 + 2;
                  return (
                    <div key={pairIdx} className="move-row">
                      <span className="move-num">{pairIdx + 1}.</span>
                      {whiteEntry && (
                        <button
                          className={`move-btn${viewingIndex === whiteIdx ? ' active' : ''}`}
                          onClick={() => setViewingIndex(whiteIdx)}
                        >
                          {whiteEntry.notation}
                        </button>
                      )}
                      {blackEntry ? (
                        <button
                          className={`move-btn${viewingIndex === blackIdx ? ' active' : ''}`}
                          onClick={() => setViewingIndex(blackIdx)}
                        >
                          {blackEntry.notation}
                        </button>
                      ) : (
                        <span className="move-btn-placeholder" />
                      )}
                    </div>
                  );
                }
              )}
            </div>
          </div>
        )}
      </div>

      <div className="board-col" data-piece-theme="pixel">
        <div className={`captured-bar${topActive ? ' captured-bar--active' : ''}`}>
          <div className="player-bar-identity">
            <span className={`player-avatar player-avatar--${topColor}`}>{topColor === 'white' ? '♙' : BLACK_PAWN}</span>
            <span><strong>{playerMeta(topColor).username}</strong><small><b className="country-code-mark">{countryCode(topColor === 'white' ? gameState.white_country : gameState.black_country)}</b> {playerMeta(topColor).country?.name}</small></span>
          </div>
          <div className="cap-pieces">
            {topBar.map((p, i) => (
              <img key={i} className="cap-piece-img" src={`/assets/pieces/generated/${p.color}-${p.type}.png`} alt={`${p.color} ${p.type} captured`} />
            ))}
          </div>
          {leadOf(topColor) && <span className="cap-lead" title="Material ahead, in pawns (each piece at its country's value)">{leadOf(topColor)}</span>}
          <GameClock key={topColor} serverSeconds={clockSeconds(topColor)} running={topActive}
                     active={topActive} untimed={untimed} />
        </div>
        <div
          ref={boardRef}
          className={`board ${isFlipped ? 'flipped' : ''}`}
          onContextMenu={(event) => event.preventDefault()}
          onPointerDown={handleBoardPointerDown}
          onPointerMove={handleBoardPointerMove}
          onPointerUp={handleBoardPointerUp}
        >
          {squares}
          <BoardMarks marks={marks} preview={markPreview} />
        </div>
        <div className={`captured-bar${bottomActive ? ' captured-bar--active' : ''}`}>
          <div className="player-bar-identity">
            <span className={`player-avatar player-avatar--${bottomColor}`}>{bottomColor === 'white' ? '♙' : BLACK_PAWN}</span>
            <span><strong>{playerMeta(bottomColor).username}</strong><small><b className="country-code-mark">{countryCode(bottomColor === 'white' ? gameState.white_country : gameState.black_country)}</b> {playerMeta(bottomColor).country?.name}</small></span>
          </div>
          <div className="cap-pieces">
            {bottomBar.map((p, i) => (
              <img key={i} className="cap-piece-img" src={`/assets/pieces/generated/${p.color}-${p.type}.png`} alt={`${p.color} ${p.type} captured`} />
            ))}
          </div>
          {leadOf(bottomColor) && <span className="cap-lead" title="Material ahead, in pawns (each piece at its country's value)">{leadOf(bottomColor)}</span>}
          <GameClock key={bottomColor} serverSeconds={clockSeconds(bottomColor)} running={bottomActive}
                     active={bottomActive} untimed={untimed} />
        </div>
      </div>

      <aside className="match-rules-rail" aria-label="Match country rules">
        <header>
          <span>COUNTRY INTELLIGENCE</span>
          <h3>Rules in play</h3>
        </header>
        {(['white', 'black'] as const).map(color => {
          const key = color === 'white' ? gameState.white_country : gameState.black_country;
          const description = COUNTRY_DESCRIPTIONS[key];
          return description ? (
            <section className={`match-rule-set match-rule-set--${color}`} key={color}>
              <button onClick={() => setShowRules(true)}>
                <span className="country-code-mark">{countryCode(key)}</span>
                <span><small>{color}</small><strong>{description.name}</strong></span>
              </button>
              <ul>{description.rules.map(rule => <li key={rule}>{rule}</li>)}</ul>
            </section>
          ) : null;
        })}
        {medallionIntel}
      </aside>

      {showRules && (
        <div className="rules-scrim" onMouseDown={() => setShowRules(false)}>
          <aside className="info-panel info-panel--open" onMouseDown={e => e.stopPropagation()} aria-label="Country intelligence">
            <div className="rules-panel-header">
              <div><span>LIVE MATCHUP</span><h3>Country intelligence</h3></div>
              <button onClick={() => setShowRules(false)} aria-label="Close country intelligence">×</button>
            </div>
            {(['white', 'black'] as const).map(color => {
              const key = color === 'white' ? gameState.white_country : gameState.black_country;
              const description = COUNTRY_DESCRIPTIONS[key];
              return description ? <section className={`rules-card rules-card--${color}`} key={color}>
                <div className="rules-card-title"><span className="country-code-mark">{countryCode(key)}</span><div><small>{color} force</small><strong>{description.name}</strong></div></div>
                <ul>{description.rules.map(rule => <li key={rule}>{rule}</li>)}</ul>
              </section> : null;
            })}
            {medallionIntel}
          </aside>
        </div>
      )}

    </div>
  );
};

export default GameBoard;

/**Game board component */

import React, { useState, useEffect } from 'react';
import { GameSession, GameState, GamePiece } from '../types/game';
import { gameAPI } from '../utils/api';
import { notationToCoordinates, coordinatesToNotation, getPieceSymbol } from '../utils/chess';
import { COUNTRY_DESCRIPTIONS } from '../utils/countryDescriptions';
import './GameBoard.css';

interface GameBoardProps {
  session: GameSession;
  playerColor: 'white' | 'black' | null;
}

const GameBoard: React.FC<GameBoardProps> = ({ session, playerColor }) => {
  const [gameState, setGameState] = useState<GameState | null>(session.game_state);
  const [selectedSquare, setSelectedSquare] = useState<string | null>(null);
  const [legalMoves, setLegalMoves] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [gameEnded, setGameEnded] = useState(false);
  // Pending promotion: holds from/to squares while waiting for piece selection
  const [promotionPending, setPromotionPending] = useState<{ from: string; to: string } | null>(null);
  // Gulag mode: when true, next piece click sets that piece as the gulag prisoner
  const [gulagMode, setGulagMode] = useState(false);

  // Sync game state when parent session updates (App.tsx owns the poll)
  useEffect(() => {
    if (session.game_state) {
      setGameState(session.game_state);
      if (session.game_state.game_over) setGameEnded(true);
    }
  }, [session.game_state?.move_count, session.game_state?.game_over]);

  // Auto-clear errors after 3 seconds
  useEffect(() => {
    if (!error) return;
    const t = setTimeout(() => setError(''), 3000);
    return () => clearTimeout(t);
  }, [error]);


  const isRussiaPlayer =
    (playerColor === 'white' && gameState?.white_country === 'RUSSIA') ||
    (playerColor === 'black' && gameState?.black_country === 'RUSSIA');

  const myGulag = playerColor === 'white' ? gameState?.white_gulag : gameState?.black_gulag;

  const handleSetGulag = async (square: string) => {
    if (!playerColor) return;
    try {
      const updated = await gameAPI.setGulag(session.session_id, playerColor, square);
      setGameState(updated);
      setGulagMode(false);
    } catch (err) {
      setError('Failed to set gulag piece');
      setGulagMode(false);
    }
  };

  const handleSquareClick = async (square: string) => {
    if (!gameState) return;

    // Gulag selection mode: clicking any own piece sends it to gulag
    if (gulagMode) {
      const piece = gameState.pieces.find((p) => p.position === square);
      if (piece && piece.color === playerColor) {
        await handleSetGulag(square);
      } else {
        setGulagMode(false);
      }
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
        // Detect pawn promotion before committing the move
        const movingPiece = gameState?.pieces.find((p) => p.position === selectedSquare);
        const isPromotion =
          movingPiece?.type === 'pawn' &&
          ((movingPiece.color === 'white' && square.endsWith('8')) ||
            (movingPiece.color === 'black' && square.endsWith('1')));

        if (isPromotion) {
          setPromotionPending({ from: selectedSquare, to: square });
          setSelectedSquare(null);
          setLegalMoves([]);
          return;
        }

        try {
          const newGameState = await gameAPI.makeMove(session.session_id, selectedSquare, square);
          setGameState(newGameState);
          setSelectedSquare(null);
          setLegalMoves([]);
          setError('');

          if (newGameState.game_over) {
            setGameEnded(true);
          }
          return;
        } catch (err) {
          setError('Failed to make move');
          console.error(err);
          return;
        }
      }

      // Try to select a piece
      if (piece) {
        // Debug log
        console.log('Clicked piece:', piece.color, 'You are:', playerColor);

        if (!playerColor) {
          setError(`ERROR: Your color is not set! (playerColor is null)`);
          return;
        }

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
          const moves = await gameAPI.getLegalMoves(session.session_id, square);
          setLegalMoves(moves);
          setError('');
        } catch (err) {
          setError('Failed to get legal moves');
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

  const handlePromotion = async (piece: string) => {
    if (!promotionPending) return;
    try {
      const newGameState = await gameAPI.makeMove(
        session.session_id,
        promotionPending.from,
        promotionPending.to,
        piece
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

  if (!gameState) {
    return <div className="game-board">Loading game...</div>;
  }

  const getPieceAt = (file: number, rank: number): GamePiece | undefined => {
    const notation = coordinatesToNotation(file, rank);
    return gameState.pieces.find((p) => p.position === notation);
  };

  const squares = [];
  for (let rank = 7; rank >= 0; rank--) {
    for (let file = 0; file < 8; file++) {
      const notation = coordinatesToNotation(file, rank);
      const piece = getPieceAt(file, rank);
      const isSelected = selectedSquare === notation;
      const isLegal = legalMoves.includes(notation);
      const isLight = (file + rank) % 2 === 0;
      const isGulag =
        (notation === gameState.white_gulag) || (notation === gameState.black_gulag);

      squares.push(
        <div
          key={notation}
          className={`square ${isLight ? 'light' : 'dark'} ${isSelected ? 'selected' : ''} ${
            isLegal ? 'legal-move' : ''
          } ${isGulag ? 'gulag-piece' : ''}`}
          onClick={() => handleSquareClick(notation)}
        >
          {piece && (
            <span className={`piece piece-${piece.color}`}>
              {getPieceSymbol(piece.type, piece.color)}
            </span>
          )}
          {isLegal && <div className="legal-indicator" />}
        </div>
      );
    }
  }

  const isCurrentPlayer = playerColor === gameState.current_player;

  return (
    <div className="game-container">
      {promotionPending && (
        <div className="game-end-modal">
          <div className="game-end-content">
            <h2>Promote Pawn</h2>
            <p>Choose a piece to promote to:</p>
            <div style={{ display: 'flex', gap: '12px', justifyContent: 'center', marginTop: '12px' }}>
              {['queen', 'rook', 'bishop', 'knight'].map((p) => (
                <button key={p} className="play-again-btn" onClick={() => handlePromotion(p)}>
                  {p.charAt(0).toUpperCase() + p.slice(1)}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {gameEnded && gameState && (
        <div className="game-end-modal">
          <div className="game-end-content">
            <h2>🎮 GAME OVER 🎮</h2>
            <p className="winner-announcement">
              {gameState.winner?.toUpperCase()} WINS!
            </p>
            <p className="result-message">
              {playerColor === gameState.winner ? (
                <span className="you-won">🎉 YOU WON! Congratulations! 🎉</span>
              ) : (
                <span className="you-lost">😢 You lost. Better luck next time!</span>
              )}
            </p>
            <button onClick={() => window.location.reload()} className="play-again-btn">
              Play Again
            </button>
          </div>
        </div>
      )}
      <div className="game-info">
        <h2>World Chess Game</h2>
        <p>White: {gameState.white_country}</p>
        <p>Black: {gameState.black_country}</p>
        <p>Current Player: {gameState.current_player.toUpperCase()}</p>
        <p>Move #{gameState.move_count}</p>
        <p>📍 You are: <strong>{playerColor?.toUpperCase() || 'Unknown'}</strong></p>
        {isCurrentPlayer ? (
          <p className="your-turn">Your turn!</p>
        ) : (
          <p className="waiting">Waiting for opponent...</p>
        )}
        {error && <p className="error">{error}</p>}

        {isRussiaPlayer && (
          <div style={{ marginTop: '8px' }}>
            <p>Gulag: <strong>{myGulag ?? 'none'}</strong></p>
            <button
              className="play-again-btn"
              style={{ fontSize: '0.8rem', padding: '4px 8px' }}
              onClick={() => setGulagMode((m) => !m)}
            >
              {gulagMode ? 'Cancel' : 'Pick Gulag Piece'}
            </button>
            {gulagMode && (
              <p style={{ fontSize: '0.75rem', marginTop: '4px' }}>
                Click one of your pieces to send it to the gulag.
              </p>
            )}
          </div>
        )}
      </div>

      <div className={`board ${playerColor === 'black' ? 'flipped' : ''}`}>{squares}</div>

      <div className="info-panel">
        <h3>Rules</h3>
        {[
          { label: 'White', country: gameState.white_country },
          { label: 'Black', country: gameState.black_country },
        ].map(({ label, country }) => {
          const desc = COUNTRY_DESCRIPTIONS[country];
          if (!desc) return null;
          return (
            <div key={label} className="rules-card">
              <strong>{desc.emoji} {label}: {desc.name}</strong>
              <ul>
                {desc.rules.map((rule, i) => (
                  <li key={i}>{rule}</li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default GameBoard;

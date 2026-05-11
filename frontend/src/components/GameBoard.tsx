/**Game board component */

import React, { useState, useEffect } from 'react';
import { GameSession, GameState, GamePiece } from '../types/game';
import { gameAPI } from '../utils/api';
import { notationToCoordinates, coordinatesToNotation, getPieceSymbol } from '../utils/chess';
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

  // Poll for game state updates
  useEffect(() => {
    const interval = setInterval(async () => {
      try {
        const updated = await gameAPI.getSession(session.session_id);
        if (updated.game_state) {
          setGameState(updated.game_state);
        }
      } catch (err) {
        console.error('Failed to refresh game state:', err);
      }
    }, 500); // Poll every 500ms

    return () => clearInterval(interval);
  }, [session.session_id]);

  useEffect(() => {
    if (session.game_state) {
      setGameState(session.game_state);
    }
  }, [session]);

  const handleSquareClick = async (square: string) => {
    try {
      const piece = gameState?.pieces.find((p) => p.position === square);

      if (selectedSquare === square) {
        setSelectedSquare(null);
        setLegalMoves([]);
        return;
      }

      if (piece && piece.color === playerColor && piece.color === gameState?.current_player) {
        setSelectedSquare(square);
        const moves = await gameAPI.getLegalMoves(session.session_id, square);
        setLegalMoves(moves);
      } else if (selectedSquare && legalMoves.includes(square)) {
        // Make move
        const newGameState = await gameAPI.makeMove(session.session_id, selectedSquare, square);
        setGameState(newGameState);
        setSelectedSquare(null);
        setLegalMoves([]);
        setError('');

        if (newGameState.game_over) {
          setError(`Game Over! ${newGameState.winner} wins!`);
        }
      }
    } catch (err) {
      setError('Failed to process move');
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

      squares.push(
        <div
          key={notation}
          className={`square ${isLight ? 'light' : 'dark'} ${isSelected ? 'selected' : ''} ${
            isLegal ? 'legal-move' : ''
          }`}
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
      <div className="game-info">
        <h2>World Chess Game</h2>
        <p>
          White ({gameState.white_country}): {gameState.white_country || 'Loading...'}
        </p>
        <p>
          Black ({gameState.black_country}): {gameState.black_country || 'Loading...'}
        </p>
        <p>Current Player: {gameState.current_player.toUpperCase()}</p>
        <p>Move #{gameState.move_count}</p>
        {isCurrentPlayer ? (
          <p className="your-turn">Your turn!</p>
        ) : (
          <p className="waiting">Waiting for opponent...</p>
        )}
        {error && <p className="error">{error}</p>}
      </div>

      <div className="board">{squares}</div>

      <div className="info-panel">
        <h3>Selected: {selectedSquare || 'None'}</h3>
        <div className="legal-moves-list">
          <strong>Legal Moves:</strong>
          <p>{legalMoves.join(', ') || 'None'}</p>
        </div>
      </div>
    </div>
  );
};

export default GameBoard;

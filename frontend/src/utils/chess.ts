/**Utility functions for chess board operations */

export function fileToIndex(file: string): number {
  return file.charCodeAt(0) - 'a'.charCodeAt(0);
}

export function rankToIndex(rank: string): number {
  return parseInt(rank) - 1;
}

export function indexToFile(index: number): string {
  return String.fromCharCode('a'.charCodeAt(0) + index);
}

export function indexToRank(index: number): string {
  return String(index + 1);
}

export function notationToCoordinates(notation: string): [number, number] {
  const file = fileToIndex(notation[0]);
  const rank = rankToIndex(notation[1]);
  return [file, rank];
}

export function coordinatesToNotation(file: number, rank: number): string {
  return `${indexToFile(file)}${indexToRank(rank)}`;
}

export function getPieceSymbol(type: string, color: string): string {
  const symbols: Record<string, Record<string, string>> = {
    white: {
      pawn: '♙',
      rook: '♖',
      knight: '♘',
      bishop: '♗',
      queen: '♕',
      king: '♔',
    },
    black: {
      pawn: '♟',
      rook: '♜',
      knight: '♞',
      bishop: '♝',
      queen: '♛',
      king: '♚',
    },
  };
  return symbols[color]?.[type] || '?';
}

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

/** Black pawn forced to text presentation. A bare U+265F renders as a black emoji on
 * macOS/iOS/Android, ignoring CSS colour (invisible on dark backgrounds). */
export const BLACK_PAWN = '\u265F\uFE0E';

export type PieceTheme = 'pixel' | 'retro' | 'classic' | '3d' | 'images';

const SYMBOLS: Record<PieceTheme, Record<string, Record<string, string>>> = {
  pixel: {
    white: { pawn: '♙', rook: '♖', knight: '♘', bishop: '♗', queen: '♕', king: '♔' },
    black: { pawn: BLACK_PAWN, rook: '♜', knight: '♞', bishop: '♝', queen: '♛', king: '♚' },
  },
  retro: {
    white: { pawn: '♙', rook: '♖', knight: '♘', bishop: '♗', queen: '♕', king: '♔' },
    black: { pawn: BLACK_PAWN, rook: '♜', knight: '♞', bishop: '♝', queen: '♛', king: '♚' },
  },
  classic: {
    white: { pawn: '♙', rook: '♖', knight: '♘', bishop: '♗', queen: '♕', king: '♔' },
    black: { pawn: BLACK_PAWN, rook: '♜', knight: '♞', bishop: '♝', queen: '♛', king: '♚' },
  },
  '3d': {
    white: { pawn: '♙', rook: '♖', knight: '♘', bishop: '♗', queen: '♕', king: '♔' },
    black: { pawn: BLACK_PAWN, rook: '♜', knight: '♞', bishop: '♝', queen: '♛', king: '♚' },
  },
  images: {
    white: { pawn: '♙', rook: '♖', knight: '♘', bishop: '♗', queen: '♕', king: '♔' },
    black: { pawn: BLACK_PAWN, rook: '♜', knight: '♞', bishop: '♝', queen: '♛', king: '♚' },
  },
};

export function getPieceSymbol(type: string, color: string, theme: PieceTheme = 'pixel'): string {
  return SYMBOLS[theme]?.[color]?.[type] ?? SYMBOLS.pixel[color]?.[type] ?? '?';
}

// 'images' theme: pieces are rendered from PNGs in public/pieces/, named
// e.g. white-king.png, black-pawn.png. Drop your own files there to use them.
export function getPieceImageSrc(type: string, color: string): string {
  return `/pieces/${color}-${type}.png`;
}

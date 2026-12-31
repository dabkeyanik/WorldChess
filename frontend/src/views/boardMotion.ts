/** Sliding pieces between positions, so a move can be followed by eye. */
import { GamePiece } from '../models/game';

export interface PieceTravel { from: string; to: string }

const key = (p: GamePiece) => `${p.color}:${p.type}`;
const distance = (a: string, b: string) =>
  Math.abs(a.charCodeAt(0) - b.charCodeAt(0)) + Math.abs(Number(a[1]) - Number(b[1]));

/**
 * The pieces that travelled between two placements: a piece of the same colour
 * and type that left one square and arrived on another. Promotions, captures
 * and country effects that create or remove pieces simply do not slide.
 */
export function piecesThatTravelled(before: GamePiece[], after: GamePiece[]): PieceTravel[] {
  const beforeAt = new Map(before.map(p => [p.position, key(p)]));
  const afterAt = new Map(after.map(p => [p.position, key(p)]));
  const left = before.filter(p => afterAt.get(p.position) !== key(p));
  const arrived = after.filter(p => beforeAt.get(p.position) !== key(p));
  // A jump in the move list (or a resync) is not one move: don't animate it.
  if (arrived.length === 0 || arrived.length > 3) return [];
  const travels: PieceTravel[] = [];
  for (const piece of arrived) {
    const candidates = left.filter(p => key(p) === key(piece));
    if (candidates.length === 0) continue;
    const origin = candidates.reduce((best, p) =>
      distance(p.position, piece.position) < distance(best.position, piece.position) ? p : best);
    left.splice(left.indexOf(origin), 1);
    travels.push({ from: origin.position, to: piece.position });
  }
  return travels;
}

const prefersReducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Where a board keeps its squares (`[data-square]`) and, inside each, the elements that
 *  make up a piece. The game board's classes are the default. */
export interface BoardParts { square: string; piece: string }
export const GAME_BOARD: BoardParts = { square: '.square', piece: '.piece' };

/** Animate each travelling piece from its old square to its new one. */
export function slidePieces(board: HTMLElement | null, travels: PieceTravel[], flipped: boolean,
                            durationMs = 170, parts: BoardParts = GAME_BOARD): void {
  if (!board || travels.length === 0 || prefersReducedMotion()) return;
  for (const { from, to } of travels) {
    const fromSquare = board.querySelector<HTMLElement>(`${parts.square}[data-square="${from}"]`);
    const toSquare = board.querySelector<HTMLElement>(`${parts.square}[data-square="${to}"]`);
    if (!fromSquare || !toSquare) continue;
    const a = fromSquare.getBoundingClientRect();
    const b = toSquare.getBoundingClientRect();
    // The flipped game board is rotated half a turn, so its pieces' own x and y
    // run opposite to the screen's (and each piece is turned back upright).
    const sign = flipped ? -1 : 1;
    const dx = sign * (a.left - b.left);
    const dy = sign * (a.top - b.top);
    const upright = flipped ? ' rotate(180deg)' : '';
    toSquare.querySelectorAll<HTMLElement>(parts.piece).forEach(piece => {
      if (typeof piece.animate !== 'function') return;
      piece.animate(
        [{ transform: `translate(${dx}px, ${dy}px)${upright}` }, { transform: `translate(0, 0)${upright}` }],
        { duration: durationMs, easing: 'cubic-bezier(.25,.8,.25,1)' },
      );
    });
  }
}

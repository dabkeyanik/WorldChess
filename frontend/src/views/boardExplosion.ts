/**
 * Exploding captures: which squares a blast clears, and the blast itself drawn
 * over the board (flash, shockwave, flying pieces and debris, a short shake).
 *
 * Everything is drawn imperatively in an overlay with the Web Animations API,
 * so React does not re-render during the effect and the board stays usable.
 */
import { GamePiece } from '../models/game';

export interface Blast { center: string; radius: number; squares: string[] }

const FILES = 'abcdefgh';
const fileOf = (sq: string) => FILES.indexOf(sq[0]);
const rankOf = (sq: string) => Number(sq[1]) - 1;

/**
 * The blast a capture would set off, from the rules each country's pieces
 * follow (see backend/app/models/rules.py), or null for an ordinary capture.
 * The server's answer is authoritative; this only lets the board react at once.
 */
export function predictBlast(pieces: GamePiece[], mover: GamePiece, to: string, country: string): Blast | null {
  const target = pieces.find(p => p.position === to);
  if (!target || target.color === mover.color) return null;
  const exploder =
    (country === 'GERMANY' && mover.type === 'knight') ||
    ((country === 'SAUDI_ARABIA' || country === 'JAPAN') && mover.type === 'bishop') ||
    (country === 'JEFF' && mover.type === 'queen');
  if (!exploder) return null;
  const radius = country === 'JEFF' ? 2 : 1;
  const ownToo = country === 'JEFF';   // Jeff's blast spares no one
  const f0 = fileOf(to), r0 = rankOf(to);
  const squares = pieces
    .filter(p => p.position !== mover.position)
    .filter(p => Math.abs(fileOf(p.position) - f0) <= radius && Math.abs(rankOf(p.position) - r0) <= radius)
    .filter(p => ownToo || p.color !== mover.color)
    .map(p => p.position);
  return { center: to, radius, squares };
}

/** The pieces left after a blast: the exploding piece and everything it destroyed are gone. */
export function afterBlast(pieces: GamePiece[], from: string, blast: Blast): GamePiece[] {
  const gone = new Set([from, ...blast.squares]);
  return pieces.filter(p => !gone.has(p.position));
}

const prefersReducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

export interface BlastGhost { square: string; src: string }

/**
 * Draw a blast over the board. `ghosts` are the destroyed pieces (the exploding
 * piece included, on the centre square), drawn so they can be seen flying apart.
 * `travelFrom` slides the exploding piece in first, for a move made by click
 * or by the opponent; a dropped piece is already there.
 */
export function playExplosion(board: HTMLElement | null, blast: Blast, ghosts: BlastGhost[],
                              flipped: boolean, travelFrom?: string): void {
  if (!board || typeof board.animate !== 'function') return;
  const reduced = prefersReducedMotion();
  const overlay = document.createElement('div');
  overlay.className = 'blast-layer';
  overlay.setAttribute('aria-hidden', 'true');
  board.appendChild(overlay);

  const cell = 12.5;  // one square, in percent of the board
  const at = (sq: string) => ({ left: fileOf(sq) * cell, top: (7 - rankOf(sq)) * cell });
  const upright = flipped ? ' rotate(180deg)' : '';
  const centre = at(blast.center);
  const travel = travelFrom && !reduced ? 110 : 0;
  const span = (blast.radius * 2 + 1) * cell;
  const big = blast.radius > 1;

  const box = (left: number, top: number, size: number, cls: string) => {
    const el = document.createElement('div');
    el.className = cls;
    Object.assign(el.style, { left: `${left}%`, top: `${top}%`, width: `${size}%`, height: `${size}%` });
    overlay.appendChild(el);
    return el;
  };

  // The exploding piece and its victims, still drawn until the blast takes them.
  for (const ghost of ghosts) {
    const p = at(ghost.square);
    const holder = box(p.left, p.top, cell, 'blast-ghost');
    const img = document.createElement('img');
    img.src = ghost.src;
    img.alt = '';
    img.draggable = false;
    holder.appendChild(img);
    const isMover = ghost.square === blast.center && travelFrom !== undefined;
    if (isMover && travel) {
      const s = at(travelFrom!);
      holder.animate([
        { transform: `translate(${(s.left - p.left) * 8}%, ${(s.top - p.top) * 8}%)${upright}` },
        { transform: `translate(0, 0)${upright}` },
      ], { duration: travel, easing: 'cubic-bezier(.3,.7,.4,1)', fill: 'backwards' });
    }
    if (reduced) {
      holder.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 180, fill: 'forwards' });
      continue;
    }
    // Fly outward from the centre, spinning, while burning out.
    const dx = fileOf(ghost.square) - fileOf(blast.center);
    const dy = rankOf(blast.center) - rankOf(ghost.square);
    const len = Math.hypot(dx, dy) || 1;
    const push = ghost.square === blast.center ? 0 : (big ? 85 : 65);
    const spin = (Math.random() * 2 - 1) * 70;
    holder.animate([
      { transform: `translate(0, 0) scale(1)${upright}`, opacity: 1, filter: 'brightness(1)' },
      { transform: `translate(0, 0) scale(1.12)${upright}`, opacity: 1, filter: 'brightness(2.6) saturate(.4)', offset: .18 },
      { transform: `translate(${dx / len * push}%, ${dy / len * push}%) rotate(${spin}deg) scale(.25)${upright}`,
        opacity: 0, filter: 'brightness(1.4)' },
    ], { duration: 460, delay: travel, easing: 'cubic-bezier(.2,.6,.3,1)', fill: 'both' });
  }

  // Flash: a hot core that swells over the blast area and fades.
  const flash = box(centre.left + cell / 2 - span / 2, centre.top + cell / 2 - span / 2, span, 'blast-flash');
  flash.animate(reduced
    ? [{ opacity: .7 }, { opacity: 0 }]
    : [{ transform: 'scale(.15)', opacity: 1 }, { transform: 'scale(1.05)', opacity: .9, offset: .35 },
       { transform: 'scale(1.25)', opacity: 0 }],
  { duration: reduced ? 220 : 420, delay: travel, easing: 'ease-out', fill: 'both' });

  // The blast area itself, briefly marked so the reach is clear.
  const zone = box(centre.left + cell / 2 - span / 2, centre.top + cell / 2 - span / 2, span, 'blast-zone');
  zone.animate([{ opacity: 0 }, { opacity: 1, offset: .15 }, { opacity: 0 }],
    { duration: reduced ? 260 : 520, delay: travel, easing: 'ease-out', fill: 'both' });

  if (!reduced) {
    // Shockwave ring.
    const ringSize = span * 1.5;
    const ring = box(centre.left + cell / 2 - ringSize / 2, centre.top + cell / 2 - ringSize / 2, ringSize, 'blast-ring');
    ring.animate([{ transform: 'scale(.1)', opacity: .95 }, { transform: 'scale(1)', opacity: 0 }],
      { duration: 480, delay: travel, easing: 'cubic-bezier(.1,.7,.3,1)', fill: 'both' });

    // Debris: square sparks, in keeping with the pixel pieces.
    const sparks = big ? 22 : 14;
    for (let i = 0; i < sparks; i++) {
      const size = 1.1 + Math.random() * 1.3;
      const spark = box(centre.left + cell / 2 - size / 2, centre.top + cell / 2 - size / 2, size, 'blast-spark');
      spark.style.background = ['#fff4c2', '#ffc94a', '#ff8a2a', '#e5482a', '#6b6b6b'][i % 5];
      const angle = (i / sparks) * Math.PI * 2 + Math.random() * .5;
      const dist = (big ? 1900 : 1300) * (.55 + Math.random() * .6);   // percent of the spark's own size
      spark.animate([
        { transform: 'translate(0, 0) rotate(0deg)', opacity: 1 },
        { transform: `translate(${Math.cos(angle) * dist}%, ${Math.sin(angle) * dist + 300}%) rotate(${Math.random() * 360}deg)`,
          opacity: 0 },
      ], { duration: 520 + Math.random() * 220, delay: travel, easing: 'cubic-bezier(.15,.7,.35,1)', fill: 'both' });
    }

    // A short shake of the board's frame (not the board, which may be rotated).
    const frame = board.parentElement;
    if (frame && typeof frame.animate === 'function') {
      const k = big ? 5 : 3;
      frame.animate([
        { transform: 'translate(0, 0)' }, { transform: `translate(${-k}px, ${k / 2}px)` },
        { transform: `translate(${k}px, ${-k / 2}px)` }, { transform: `translate(${-k / 2}px, ${-k / 3}px)` },
        { transform: `translate(${k / 3}px, ${k / 3}px)` }, { transform: 'translate(0, 0)' },
      ], { duration: big ? 300 : 230, delay: travel, easing: 'ease-out' });
    }
  }

  window.setTimeout(() => overlay.remove(), travel + 800);
}

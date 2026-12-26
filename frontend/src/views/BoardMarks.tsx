/**
 * Arrows and square highlights the player draws with the right mouse button.
 * They live only in this browser: the opponent never sees them.
 *
 * Drawn in board coordinates (a1 bottom-left) inside the board element, so a
 * flipped board turns them with its squares.
 */
import React from 'react';

export type MarkColor = 'amber' | 'green' | 'red' | 'blue';
export type BoardMark =
  | { kind: 'arrow'; from: string; to: string; color: MarkColor }
  | { kind: 'square'; at: string; color: MarkColor };

export const MARK_COLORS: Record<MarkColor, string> = {
  amber: '#f0b429',
  green: '#3fbf7f',
  red: '#e5484d',
  blue: '#3e8ee8',
};

/** Shift green, Ctrl/Cmd red, Alt blue; no modifier amber. */
export function markColor(event: { shiftKey: boolean; ctrlKey: boolean; metaKey: boolean; altKey: boolean }): MarkColor {
  if (event.shiftKey) return 'green';
  if (event.ctrlKey || event.metaKey) return 'red';
  if (event.altKey) return 'blue';
  return 'amber';
}

const sameSpot = (a: BoardMark, b: BoardMark) =>
  a.kind === 'arrow' && b.kind === 'arrow' ? a.from === b.from && a.to === b.to
    : a.kind === 'square' && b.kind === 'square' ? a.at === b.at : false;

/**
 * Drawing the same mark again removes it; drawing it in another colour
 * recolours it.
 */
export function toggleMark(marks: BoardMark[], mark: BoardMark): BoardMark[] {
  const existing = marks.find(m => sameSpot(m, mark));
  if (!existing) return [...marks, mark];
  const rest = marks.filter(m => m !== existing);
  return existing.color === mark.color ? rest : [...rest, mark];
}

const centre = (square: string) => ({
  x: square.charCodeAt(0) - 97 + 0.5,
  y: 8 - Number(square[1]) + 0.5,
});

function arrowPath(from: string, to: string): string {
  const a = centre(from);
  const b = centre(to);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  // Knight moves bend once, long leg first, so the arrow reads as a jump.
  if ((Math.abs(dx) === 1 && Math.abs(dy) === 2) || (Math.abs(dx) === 2 && Math.abs(dy) === 1)) {
    const corner = Math.abs(dy) > Math.abs(dx) ? { x: a.x, y: b.y } : { x: b.x, y: a.y };
    const start = shorten(corner, a, 0.28);
    const end = shorten(corner, b, 0.3);
    return `M${start.x} ${start.y} L${corner.x} ${corner.y} L${end.x} ${end.y}`;
  }
  const start = shorten(b, a, 0.28);
  const end = shorten(a, b, 0.3);
  return `M${start.x} ${start.y} L${end.x} ${end.y}`;
}

/** The point ``by`` squares short of ``to`` on the way from ``from``. */
function shorten(from: { x: number; y: number }, to: { x: number; y: number }, by: number) {
  const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
  return { x: to.x - ((to.x - from.x) / length) * by, y: to.y - ((to.y - from.y) / length) * by };
}

const BoardMarks: React.FC<{ marks: BoardMark[]; preview?: BoardMark | null }> = ({ marks, preview }) => {
  const shown = preview ? [...marks.filter(m => !sameSpot(m, preview)), preview] : marks;
  if (shown.length === 0) return null;
  return (
    <svg className="board-marks" viewBox="0 0 8 8" aria-hidden="true">
      <defs>
        {(Object.keys(MARK_COLORS) as MarkColor[]).map(color => (
          <marker key={color} id={`mark-head-${color}`} viewBox="0 0 10 10" refX="5" refY="5"
                  markerWidth="2.6" markerHeight="2.6" orient="auto-start-reverse">
            <path d="M0 0 L10 5 L0 10 z" fill={MARK_COLORS[color]} />
          </marker>
        ))}
      </defs>
      {shown.filter(m => m.kind === 'square').map(m => {
        const at = m.kind === 'square' ? centre(m.at) : { x: 0, y: 0 };
        return (
          <rect key={`s-${m.kind === 'square' ? m.at : ''}`} x={at.x - 0.5} y={at.y - 0.5} width="1" height="1"
                fill={MARK_COLORS[m.color]} opacity="0.5" />
        );
      })}
      {shown.filter(m => m.kind === 'arrow').map(m => m.kind === 'arrow' && (
        <path key={`a-${m.from}-${m.to}`} d={arrowPath(m.from, m.to)} fill="none"
              stroke={MARK_COLORS[m.color]} strokeWidth="0.17" strokeLinecap="round" strokeLinejoin="round"
              opacity={m === preview ? 0.55 : 0.82} markerEnd={`url(#mark-head-${m.color})`} />
      ))}
    </svg>
  );
};

export default BoardMarks;

/**
 * What each piece is worth, in centipawns, for its country: Game Review's fitted values
 * (JUDGE_VALUES in backend/app/services/analysis_engine.py; a backend test checks the
 * two agree). Pieces not listed are worth the standard value. Kings count nothing here:
 * taking one ends the game.
 */
const STANDARD: Record<string, number> = { pawn: 100, knight: 320, bishop: 335, rook: 510, queen: 930, king: 0 };

export const PIECE_VALUES: Record<string, Partial<Record<string, number>>> = {
  USA: { pawn: 223, bishop: 348, rook: 666, queen: 911 },
  UK: { pawn: 196, knight: 289, bishop: 367, rook: 782 },
  FRANCE: { pawn: 121, knight: 149, bishop: 246, rook: 636, queen: 665 },
  GERMANY: { pawn: 140, bishop: 286, rook: 488, queen: 992 },
  RUSSIA: { pawn: 116, knight: 343, bishop: 246, rook: 378, queen: 1302 },
  INDIA: { pawn: 118, knight: 451, rook: 443, queen: 942 },
  VATICAN_CITY: { pawn: 221, bishop: 165, rook: 623, queen: 947 },
  SAUDI_ARABIA: { pawn: 74, knight: 358, bishop: 459, queen: 995 },
  JEFF: { knight: 371, bishop: 304, queen: 969 },
  JAPAN: { pawn: 157, bishop: 414, queen: 975 },
  NDONGO: { pawn: 130, bishop: 276, rook: 370, queen: 831 },
  AUSTRALIA: { knight: 273, bishop: 360, rook: 543, queen: 1009 },
  MEXICO: { pawn: 34, knight: 357, bishop: 406, rook: 607, queen: 1126 },
  COLOMBIA: { pawn: 129, knight: 252, bishop: 238, rook: 383, queen: 963 },
};

export const pieceValue = (country: string, type: string): number =>
  type === 'king' ? 0 : PIECE_VALUES[country]?.[type] ?? STANDARD[type] ?? 0;

/** The material a side has lost since the start (negative if it has gained, as by promotion). */
export function materialLost(start: { type: string; color: string }[], now: { type: string; color: string }[],
                             color: string, country: string): number {
  const sum = (pieces: { type: string; color: string }[]) =>
    pieces.filter(p => p.color === color).reduce((total, p) => total + pieceValue(country, p.type), 0);
  return sum(start) - sum(now);
}

/** "+2.4" for a lead of 240 centipawns, rounded to one decimal; empty when it rounds to nothing. */
export function leadLabel(centipawns: number): string {
  const pawns = Math.round(centipawns / 10) / 10;
  return pawns > 0 ? `+${pawns.toFixed(1)}` : '';
}

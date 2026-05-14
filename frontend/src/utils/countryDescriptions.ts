/** Per-country rule summaries shown in the lobby picker and the in-game rules panel. */

export interface CountryDescription {
  name: string;
  emoji: string;
  rules: string[];
}

export const COUNTRY_DESCRIPTIONS: Record<string, CountryDescription> = {
  USA: {
    name: 'USA',
    emoji: '🇺🇸',
    rules: [
      'No rooks',
      'Pawns attack in place — capture diagonally without moving forward',
    ],
  },
  UK: {
    name: 'UK',
    emoji: '🇬🇧',
    rules: [
      'No queen',
      'King moves like a queen (slides any distance in all 8 directions)',
      'Pawns can also capture directly forward',
    ],
  },
  FRANCE: {
    name: 'France',
    emoji: '🇫🇷',
    rules: [
      'Pawns can always perform en passant — the window never closes',
      "France's own queen is removed from the board on France's 15th move",
    ],
  },
  GERMANY: {
    name: 'Germany',
    emoji: '🇩🇪',
    rules: [
      'Starts without one bishop (the one on the opposite color from the king)',
      'Knights explode on capture — knight is sacrificed and destroys everything in a 1-tile (3×3) radius',
    ],
  },
  RUSSIA: {
    name: 'Russia',
    emoji: '🇷🇺',
    rules: [
      'Pawns can retreat any number of squares along their file',
      'Designate one piece as the Gulag prisoner — it cannot move',
      'Capturing an opponent piece whose type matches the Gulag piece releases it back to its original square',
    ],
  },
  INDIA: {
    name: 'India',
    emoji: '🇮🇳',
    rules: [
      'Bishops replaced with pawns',
      'Knights require at least 2 attacking pieces to be captured',
      'The same knight cannot move two turns in a row',
    ],
  },
  VATICAN_CITY: {
    name: 'Vatican City',
    emoji: '🇻🇦',
    rules: [
      'Knights replaced with bishops; the pawns in front of them are removed',
      'The King is a Pope — can move 1 or 2 squares in any direction (cannot jump)',
    ],
  },
  SAUDI_ARABIA: {
    name: 'Saudi Arabia',
    emoji: '🇸🇦',
    rules: [
      'Rooks replaced with knights',
      'Bishops explode on capture — bishop is sacrificed and destroys everything in a 1-tile (3×3) radius',
    ],
  },
  JEFF: {
    name: 'Jeff',
    emoji: '👨',
    rules: [
      'Rooks replaced with bishops',
      'Queen moves like a rook (straight lines only)',
      'Queen explodes on capture — sacrificed, destroys everything in a 2-tile (5×5) radius',
    ],
  },
  NDONGO: {
    name: 'Ndongo',
    emoji: '👑',
    rules: [
      'King replaced with a second queen; knights replaced with pawns',
      'Both queens move freely — the game ends when neither queen survives',
      'When the first queen is captured the other converts to a king (restricted movement)',
    ],
  },
  JAPAN: {
    name: 'Japan',
    emoji: '🇯🇵',
    rules: [
      'Rooks and knights replaced with bishops (6 bishops total)',
      'All bishops explode on capture — sacrificed, 1-tile (3×3) radius blast',
      'Pawns promote one rank early and can only become bishops',
    ],
  },
  AUSTRALIA: {
    name: 'Australia',
    emoji: '🇦🇺',
    rules: [
      'Pawns start on the 5th rank and move backwards (one square at a time, no double-step)',
      'Pawns promote when they reach their own back rank (rank 1 for white, rank 8 for black)',
      'Any piece that captures an Australian bishop is poisoned — removed after 2 turns unless it returns home (pawn to 2nd rank, any other piece to 1st rank)',
      'Beyond move 20 the poison window shrinks to 1 turn',
    ],
  },
  MEXICO: {
    name: 'Mexico',
    emoji: '🇲🇽',
    rules: [
      'Rooks, bishops, and queens can slide through your own pawns',
      'Mexican pawns cannot promote',
      'Mexican pawns on the 4th rank form a wall — enemy pieces cannot jump over them',
    ],
  },
  COLOMBIA: {
    name: 'Colombia',
    emoji: '🇨🇴',
    rules: [
      'Secretly designate one pawn as the Cartel Boss at the start of the game',
      'The Cartel Boss moves like a normal pawn but may move sideways 1 square once per game',
      'If the Cartel Boss reaches the enemy back rank, it promotes to a queen and revives one captured pawn',
      'If the Cartel Boss is captured, Colombia permanently loses the ability to promote any pawn',
    ],
  },
};

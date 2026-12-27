import { BLACK_PAWN } from './chess';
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
      'No rooks; knights replaced with Tanks 🛡 at b1/g1',
      'Tanks slide up to 5 squares in any direction (like a short-range rook)',
      'Tanks require 2 attacking pieces simultaneously to be captured — a lone attacker cannot take one',
      'Pawns capture in place — when a pawn takes a piece diagonally, it stays on its current square instead of moving forward',
    ],
  },
  UK: {
    name: 'UK',
    emoji: '🇬🇧',
    rules: [
      'Starts with no queen',
      'King slides any distance in all 8 directions (like a queen), but cannot castle',
      'Pawns can also capture the piece directly in front of them, not just diagonally',
    ],
  },
  FRANCE: {
    name: 'France',
    emoji: '🇫🇷',
    rules: [
      'The King is Napoléon — moves like a normal king (1 square any direction) AND can jump like a knight (L-shape, leaps over pieces)',
      'En passant never expires — after an opponent pawn advances 2 squares, you can capture it "in passing" on any future turn, not just immediately after',
      "France's queen is automatically removed from the board after France completes their 15th move",
    ],
  },
  GERMANY: {
    name: 'Germany',
    emoji: '🇩🇪',
    rules: [
      'Starts with one bishop removed (the one on the opposite color square from the king)',
      'When a German knight captures a piece: the knight is sacrificed and every opponent piece in the surrounding 3×3 area is also destroyed',
    ],
  },
  RUSSIA: {
    name: 'Russia',
    emoji: '🇷🇺',
    rules: [
      'Pawns can move backward along their file any number of squares (cannot capture backward)',
      'Nesting doll queen: when your queen is captured it respawns as a rook on her starting square (d1/d8), or the nearest empty square if that one is taken. Capture that rook and it respawns the same way as a bishop, then a knight, then a pawn',
    ],
  },
  INDIA: {
    name: 'India',
    emoji: '🇮🇳',
    rules: [
      'Bishops replaced with extra pawns at the start',
      'Indian knights are protected — the opponent needs at least 2 of their pieces attacking the same square simultaneously to capture one; a lone attacker cannot take it',
    ],
  },
  VATICAN_CITY: {
    name: 'Vatican City',
    emoji: '🇻🇦',
    rules: [
      'Knights replaced with bishops; the pawns in front of those starting squares are also removed',
      'King (the Pope) can move 1 or 2 squares in any direction, but cannot jump over pieces — the path to a 2-square destination must be clear',
    ],
  },
  SAUDI_ARABIA: {
    name: 'Saudi Arabia',
    emoji: '🇸🇦',
    rules: [
      'Rooks replaced with knights',
      'When a Saudi bishop captures a piece: the bishop is sacrificed and every opponent piece in the surrounding 3×3 area is also destroyed',
    ],
  },
  JEFF: {
    name: 'Jeff',
    emoji: '👨',
    rules: [
      'Starts with the standard army (rooks, knights and bishops in their usual places)',
      'Queen can only move in straight lines (up, down, left, right) — it cannot move diagonally',
      'When the queen captures a piece: the queen is sacrificed and every piece in the surrounding 5×5 area is destroyed — both yours AND the opponent\'s (nuclear bomb)',
    ],
  },
  NDONGO: {
    name: 'Ndongo',
    emoji: '👑',
    rules: [
      'King replaced with a second queen on e1/e8; the rest of the army (rooks, knights, bishops, 8 pawns) is standard',
      'The game does not end when one queen is captured — both must be taken to win',
      'When your first queen is captured, your second queen converts into a king (moves 1 square in any direction); protect both',
    ],
  },
  JAPAN: {
    name: 'Japan',
    emoji: '🇯🇵',
    rules: [
      'Rooks and knights replaced with bishops (6 bishops total)',
      'When a Japanese bishop captures a piece: the bishop is sacrificed and every opponent piece in the surrounding 3×3 area is also destroyed',
      'Pawns promote one rank early and can only become bishops',
    ],
  },
  AUSTRALIA: {
    name: 'Australia',
    emoji: '🇦🇺',
    rules: [
      'Pawns start on the 5th rank and move backward toward your own side (1 square at a time, no double-step)',
      'Pawns promote when they reach your own back rank (rank 1 for white, rank 8 for black)',
      'When any piece captures one of your bishops: that piece is poisoned and will die after 2 full turns. The only cure is to move the poisoned piece back to its home rank before time runs out. After move 20 the window shrinks to 1 turn',
    ],
  },
  MEXICO: {
    name: 'Mexico',
    emoji: '🇲🇽',
    rules: [
      'Your rooks, bishops, and queens can slide through your own pawns as if they are not there',
      'Your pawns can never promote — they stay as pawns for the entire game',
      'Mexican pawns on the 4th rank form a wall — opponent pieces cannot jump over any file where one of your pawns stands on rank 4',
    ],
  },
  NORMAL: {
    name: 'Normal',
    emoji: BLACK_PAWN,
    rules: [
      'Standard chess pieces and movement — no special rules',
    ],
  },
  COLOMBIA: {
    name: 'Colombia',
    emoji: '🇨🇴',
    rules: [
      'At game start, a random target square on the enemy\'s back rank is secretly assigned to you',
      'You then pick any piece (except your queen and king) as the secret Cartel Boss',
      'If the Boss reaches the target square it immediately becomes a queen',
      'Both the target square and the Boss\'s identity are hidden from your opponent',
      'If the Boss is captured before reaching the target, the cartel mechanic is permanently disabled for the rest of the game',
    ],
  },
};

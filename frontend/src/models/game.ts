/**Game type definitions for frontend */

export interface GamePiece {
  type: 'pawn' | 'rook' | 'knight' | 'bishop' | 'queen' | 'king';
  color: 'white' | 'black';
  position: string;
  has_moved: boolean;
}

export interface HistoryEntry {
  notation: string | null;
  pieces: GamePiece[];
  move_number: number;
  player: 'white' | 'black' | null;
  /** The move's squares (absent from older servers and the starting entry). */
  from?: string;
  to?: string;
  /** Set when the move was an exploding capture: what the blast cleared. */
  blast?: { center: string; radius: number; squares: string[] };
}

export interface GameState {
  white_country: string;
  black_country: string;
  pieces: GamePiece[];
  current_player: 'white' | 'black';
  move_count: number;
  game_over: boolean;
  winner: string | null;
  termination_reason?: 'royal_capture' | 'royal_destroyed' | 'self_destruction' | 'timeout' |
    'resignation' | 'abandonment' | 'draw_agreement' | 'draw_repetition' | 'no_legal_moves' | null;
  white_cartel_boss: string | null;
  black_cartel_boss: string | null;
  white_cartel_boss_dead: boolean;
  black_cartel_boss_dead: boolean;
  white_cartel_boss_selected: boolean;
  black_cartel_boss_selected: boolean;
  white_cartel_boss_target: string | null;
  black_cartel_boss_target: string | null;
  poisoned_squares: string[];
  move_history: HistoryEntry[];
  white_time: number;
  untimed?: boolean;
  black_time: number;
  /** Destinations for each piece of the side to move (absent from older servers). */
  legal_moves?: Record<string, string[]>;
  /** The waiting side's moves in the current position: a guide for premoves. */
  premove_moves?: Record<string, string[]>;
}

/** A move queued during the opponent's turn (see the premove endpoints). */
export interface Premove { from: string; to: string; promotion: string | null }

export interface GameSession {
  archive_game_id?: number;
  /** This viewer's own queued premoves; never includes the opponent's. */
  my_premoves?: Premove[];
  session_id: string;
  white_player_id: string | null;
  black_player_id: string | null;
  status: 'waiting' | 'playing' | 'finished';
  game_state: GameState | null;
  rematch_session_id: string | null;
  rematch_requested_by: string | null;
  rematch_declined: boolean;
  white_country_choice: string | null;
  black_country_choice: string | null;
  white_ready: boolean;
  black_ready: boolean;
  draw_offered_by: string | null;
  bot_color: string | null;
  white_username: string | null;
  black_username: string | null;
  white_last_active: number | null;
  black_last_active: number | null;
  game_type: 'ranked' | 'casual_random' | 'casual_choice';
  white_ban: string | null;
  black_ban: string | null;
  white_elo_change: number | null;
  black_elo_change: number | null;
  white_glicko_rating: number | null;
  white_glicko_rd: number | null;
  black_glicko_rating: number | null;
  black_glicko_rd: number | null;
  initial_time_seconds?: number;
  increment_seconds?: number;
}

export enum Square {
  A1, B1, C1, D1, E1, F1, G1, H1,
  A2, B2, C2, D2, E2, F2, G2, H2,
  A3, B3, C3, D3, E3, F3, G3, H3,
  A4, B4, C4, D4, E4, F4, G4, H4,
  A5, B5, C5, D5, E5, F5, G5, H5,
  A6, B6, C6, D6, E6, F6, G6, H6,
  A7, B7, C7, D7, E7, F7, G7, H7,
  A8, B8, C8, D8, E8, F8, G8, H8
}

export const SQUARE_NAMES: Record<Square, string> = {
  [Square.A1]: 'a1', [Square.B1]: 'b1', [Square.C1]: 'c1', [Square.D1]: 'd1',
  [Square.E1]: 'e1', [Square.F1]: 'f1', [Square.G1]: 'g1', [Square.H1]: 'h1',
  [Square.A2]: 'a2', [Square.B2]: 'b2', [Square.C2]: 'c2', [Square.D2]: 'd2',
  [Square.E2]: 'e2', [Square.F2]: 'f2', [Square.G2]: 'g2', [Square.H2]: 'h2',
  [Square.A3]: 'a3', [Square.B3]: 'b3', [Square.C3]: 'c3', [Square.D3]: 'd3',
  [Square.E3]: 'e3', [Square.F3]: 'f3', [Square.G3]: 'g3', [Square.H3]: 'h3',
  [Square.A4]: 'a4', [Square.B4]: 'b4', [Square.C4]: 'c4', [Square.D4]: 'd4',
  [Square.E4]: 'e4', [Square.F4]: 'f4', [Square.G4]: 'g4', [Square.H4]: 'h4',
  [Square.A5]: 'a5', [Square.B5]: 'b5', [Square.C5]: 'c5', [Square.D5]: 'd5',
  [Square.E5]: 'e5', [Square.F5]: 'f5', [Square.G5]: 'g5', [Square.H5]: 'h5',
  [Square.A6]: 'a6', [Square.B6]: 'b6', [Square.C6]: 'c6', [Square.D6]: 'd6',
  [Square.E6]: 'e6', [Square.F6]: 'f6', [Square.G6]: 'g6', [Square.H6]: 'h6',
  [Square.A7]: 'a7', [Square.B7]: 'b7', [Square.C7]: 'c7', [Square.D7]: 'd7',
  [Square.E7]: 'e7', [Square.F7]: 'f7', [Square.G7]: 'g7', [Square.H7]: 'h7',
  [Square.A8]: 'a8', [Square.B8]: 'b8', [Square.C8]: 'c8', [Square.D8]: 'd8',
  [Square.E8]: 'e8', [Square.F8]: 'f8', [Square.G8]: 'g8', [Square.H8]: 'h8',
};

import React from 'react';
import ReactDOM from 'react-dom/client';
import './views/App.css';
import GameBoard from './views/GameBoard';
import { GamePiece, GameSession, HistoryEntry } from './models/game';

const back = ['rook','knight','bishop','queen','king','bishop','knight','rook'] as const;
const files = 'abcdefgh';
const pieces: GamePiece[] = [];
for (let file = 0; file < 8; file++) {
  pieces.push({ type: back[file], color: 'white', position: `${files[file]}1`, has_moved: false });
  pieces.push({ type: 'pawn', color: 'white', position: `${files[file]}2`, has_moved: false });
  pieces.push({ type: 'pawn', color: 'black', position: `${files[file]}7`, has_moved: false });
  pieces.push({ type: back[file], color: 'black', position: `${files[file]}8`, has_moved: false });
}
const history: HistoryEntry[] = [
  { notation: null, pieces, move_number: 0, player: null },
  { notation: 'e4', pieces, move_number: 1, player: 'white' },
  { notation: 'Nf6', pieces, move_number: 2, player: 'black' },
];
const session: GameSession = {
  session_id: 'design-preview', white_player_id: 'preview-white', black_player_id: 'preview-black',
  status: 'playing', rematch_session_id: null, rematch_requested_by: null, rematch_declined: false,
  white_country_choice: 'FRANCE', black_country_choice: 'INDIA', white_ready: true, black_ready: true,
  draw_offered_by: null, bot_color: 'black', white_username: 'Abhi', black_username: 'Bot · Medium',
  white_last_active: Date.now() / 1000, black_last_active: Date.now() / 1000,
  game_type: 'casual_choice', white_ban: null, black_ban: null,
  white_elo_change: null, black_elo_change: null, white_glicko_rating: 1512, white_glicko_rd: 80,
  black_glicko_rating: 1500, black_glicko_rd: 80,
  game_state: {
    white_country: 'FRANCE', black_country: 'INDIA', pieces, current_player: 'white', move_count: 16,
    game_over: false, winner: null, white_cartel_boss: null, black_cartel_boss: null,
    white_cartel_boss_dead: false, black_cartel_boss_dead: false,
    white_cartel_boss_selected: true, black_cartel_boss_selected: true,
    white_cartel_boss_target: null, black_cartel_boss_target: null,
    poisoned_squares: [], move_history: history, white_time: 866, black_time: 843,
  },
};

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <div className="App design-preview" data-theme="pixel">
      <header className="app-header app-header--game"><div className="app-header-row"><button className="home-title-btn">World Chess</button><span className="preview-connected">● Connected</span></div></header>
      <GameBoard session={session} playerColor="white" playerId="preview-white" isSpectator={false} botColor="black" onRematch={() => {}} onDeclineRematch={() => {}} onSessionUpdate={() => {}} onGoHome={() => {}} onOpenAnalysis={() => {}} />
    </div>
  </React.StrictMode>,
);

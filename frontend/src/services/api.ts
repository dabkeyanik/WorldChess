/**API utility functions */

import axios, { AxiosInstance } from 'axios';
import { GameState, GameSession, Premove } from '../models/game';
import { BotLevel, DEFAULT_BOT_LEVEL } from '../botLevels';

const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';
const seatTokenKey = (sessionId: string) => `worldchess_seat_token_${sessionId}`;

export type ReviewPlan = {
  profile: string;
  config: (string | number)[];
  /** The settings of the browser's deeper second pass, in the same form as `config`. */
  refined_config?: (string | number)[];
  /** The third pass, over only the moves whose second-pass grade is in `final_grades`
   *  or whose first-pass grade was Mistake or Blunder. */
  final_config?: (string | number)[];
  final_grades?: string[];
  review_version: number;
  calibration: string;
  positions: { position: string; add: string[]; remove: string[] }[];
  plies: { move: string; book: boolean; recapture: boolean; attacked: boolean }[];
};

export function getSeatToken(sessionId: string): string | null {
  return localStorage.getItem(seatTokenKey(sessionId));
}

export function setSeatToken(sessionId: string, token?: string): void {
  if (token) localStorage.setItem(seatTokenKey(sessionId), token);
}

class GameAPI {
  private api: AxiosInstance;

  constructor() {
    this.api = axios.create({
      baseURL: API_BASE_URL,
      headers: {
        'Content-Type': 'application/json',
      },
    });
    this.api.interceptors.request.use(config => {
      const match = config.url?.match(/\/session\/([^/?]+)/);
      if (match) {
        const token = getSeatToken(match[1]);
        if (token) config.headers.set('X-Player-Token', token);
      }
      return config;
    });
    this.api.interceptors.response.use(response => response, error => {
      const requestId = error?.response?.headers?.['x-request-id'];
      const detail = error?.response?.data?.detail;
      if (requestId && typeof detail === 'string' && !detail.includes('Reference:')) {
        error.response.data.detail = `${detail} (Reference: ${requestId})`;
      }
      console.error('worldchess_api_error', {
        request_id: requestId,
        status: error?.response?.status,
        method: error?.config?.method,
        path: error?.config?.url,
      });
      return Promise.reject(error);
    });
  }

  async getCountries(): Promise<string[]> {
    const response = await this.api.get('/countries');
    return response.data.countries;
  }

  async analyzeSession(sessionId: string, depth = 3, ply?: number, signal?: AbortSignal): Promise<{
    score: number; score_pawns: number; depth: number; side_to_move: string;
    engine: string; best_move: { from: string; to: string; promotion?: string | null } | null;
    principal_variation: { from: string; to: string; promotion?: string | null }[];
    top_lines?: { score_pawns: number; move: { from: string; to: string; promotion?: string | null }; principal_variation: { from: string; to: string; promotion?: string | null }[] }[];
  }> {
    const response = await this.api.get(`/session/${sessionId}/analysis`, { params: { depth, ply }, signal });
    return response.data;
  }

  async analyzeArchivedGame(gameId: number, depth = 3, ply?: number, signal?: AbortSignal) {
    const response = await this.api.get(`/auth/games/${gameId}/analysis`, { params: { depth, ply }, signal });
    return response.data;
  }

  async reviewSession(sessionId: string) {
    const response = await this.api.get(`/session/${sessionId}/review`);
    return response.data as { analyses: unknown[]; calibration: string };
  }

  /** What the browser needs to review a finished game itself (engine/browserReview.ts). */
  async reviewPlan(sessionId: string) {
    const response = await this.api.get(`/session/${sessionId}/review-plan`);
    return response.data as ReviewPlan;
  }

  async archivedReviewPlan(gameId: number) {
    const response = await this.api.get(`/auth/games/${gameId}/review-plan`);
    return response.data as ReviewPlan;
  }

  /** A Studio position in the browser core's form, with the judge's settings (no search). */
  async labPosition(position: {
    white_country: string; black_country: string; side_to_move: 'white' | 'black';
    pieces: { type: string; color: string; position: string; has_moved?: boolean }[]; engine_state?: Record<string,unknown>|null;
  }) {
    const response = await this.api.post('/analysis/lab-position', position);
    return response.data as { position: string; history: string[]; profile: string; config: (string | number)[] };
  }

  /** The full game state at a recorded ply, to branch from it in Studio. */
  async positionState(sessionId: string, ply: number) {
    const response = await this.api.get(`/session/${sessionId}/position-state`, { params: { ply } });
    return response.data.engine_state as Record<string, unknown>;
  }

  async archivedPositionState(gameId: number, ply: number) {
    const response = await this.api.get(`/auth/games/${gameId}/position-state`, { params: { ply } });
    return response.data.engine_state as Record<string, unknown>;
  }

  /** Positional reasons for move `ply` (1-based) of a finished game: read off the board, no search. */
  async moveNotes(sessionId: string, ply: number) {
    const response = await this.api.get(`/session/${sessionId}/move-notes`, { params: { ply } });
    return response.data.reasons as string[];
  }

  async archivedMoveNotes(gameId: number, ply: number) {
    const response = await this.api.get(`/auth/games/${gameId}/move-notes`, { params: { ply } });
    return response.data.reasons as string[];
  }

  async reviewArchivedGame(gameId: number) {
    const response = await this.api.get(`/auth/games/${gameId}/review`);
    return response.data as { analyses: unknown[]; calibration: string };
  }

  async analyzeLab(position: {
    white_country: string; black_country: string; side_to_move: 'white' | 'black';
    pieces: { type: string; color: string; position: string; has_moved?: boolean }[]; depth?: number; engine_state?: Record<string,unknown>|null; analysis_key?:string;
  }, signal?:AbortSignal) {
    const response = await this.api.post('/analysis/lab', position, {signal});
    return response.data;
  }

  async playAnalysisMove(position: {
    white_country: string; black_country: string; side_to_move: 'white'|'black';
    pieces: { type: string; color: string; position: string; has_moved?: boolean }[];
    engine_state?: Record<string,unknown>|null; from_square: string; to_square: string; promotion?: string|null;
  }): Promise<{game_state: import('../models/game').GameState;engine_state:Record<string,unknown>}> {
    const response = await this.api.post('/analysis/move', {...position, depth: 1});
    return response.data;
  }

  async getAnalysisLegalMoves(position: {
    white_country:string;black_country:string;side_to_move:'white'|'black';
    pieces:{type:string;color:string;position:string;has_moved?:boolean}[];
    engine_state?:Record<string,unknown>|null;from_square:string;
  }):Promise<string[]> {
    const response=await this.api.post('/analysis/legal-moves',{...position,depth:1});
    return response.data.moves;
  }

  async getAnalysisSetup(whiteCountry: string, blackCountry: string): Promise<{ pieces: import('../models/game').GamePiece[] }> {
    const response = await this.api.get('/analysis/setup', { params: { white_country: whiteCountry, black_country: blackCountry } });
    return response.data;
  }

  async createSession(timeSeconds = 900, incrementSeconds = 0): Promise<string> {
    const response = await this.api.post('/session', { time_seconds: timeSeconds, increment_seconds: incrementSeconds });
    return response.data.session_id;
  }

  async createPublicSession(timeSeconds = 900, incrementSeconds = 0): Promise<string> {
    const response = await this.api.post('/session', { public: true, time_seconds: timeSeconds, increment_seconds: incrementSeconds });
    return response.data.session_id;
  }

  async getLobby(): Promise<{ session_id: string; created_at: number }[]> {
    const response = await this.api.get('/lobby');
    return response.data.sessions;
  }

  async heartbeat(sessionId: string, playerId: string): Promise<void> {
    await this.api.post(`/session/${sessionId}/heartbeat`, { player_id: playerId });
  }

  async cancelSession(sessionId: string, playerId: string): Promise<void> {
    await this.api.delete(`/session/${sessionId}`, { params: { player_id: playerId } });
  }

  async getSession(sessionId: string, playerId?: string): Promise<GameSession> {
    const params = playerId ? { player_id: playerId } : {};
    const response = await this.api.get(`/session/${sessionId}`, { params });
    return response.data;
  }

  async getSessionStreamTicket(sessionId: string, playerId: string): Promise<string> {
    const response = await this.api.post(`/session/${sessionId}/stream-ticket`, { player_id: playerId });
    return response.data.ticket;
  }

  async joinSession(sessionId: string, playerId: string, username?: string, issuedToken?: string, previousSessionId?: string): Promise<{ player_color: string; player_token?: string }> {
    // Matchmaking reserves seats server-side and returns the private seat
    // credential with its result. Persist it before /join so the reservation
    // can be claimed by this browser.
    setSeatToken(sessionId, issuedToken);
    const existingToken = getSeatToken(sessionId);
    // A rematch seat is claimed by proving we held a seat in the finished game.
    const previousToken = previousSessionId ? getSeatToken(previousSessionId) : null;
    const response = await this.api.post(`/session/${sessionId}/join`, {
      player_id: playerId,
      ...(username ? { username } : {}),
      ...(existingToken ? { player_token: existingToken } : {}),
      ...(previousToken ? { previous_player_token: previousToken } : {}),
    });
    if (response.data.player_token) {
      localStorage.setItem(seatTokenKey(sessionId), response.data.player_token);
    }
    return response.data;
  }

  async addPremove(sessionId: string, from: string, to: string, promotion: string | null,
                   playerId: string): Promise<Premove[]> {
    const response = await this.api.post(`/session/${sessionId}/premove`,
      { from, to, promotion_to: promotion, player_id: playerId });
    return response.data.premoves;
  }

  async clearPremoves(sessionId: string, playerId: string): Promise<Premove[]> {
    const response = await this.api.delete(`/session/${sessionId}/premove`, { params: { player_id: playerId } });
    return response.data.premoves;
  }

  async makeMove(
    sessionId: string,
    from: string,
    to: string,
    promotionTo?: string,
    playerId?: string
  ): Promise<GameState> {
    const body: Record<string, string> = { from, to };
    if (promotionTo) body.promotion_to = promotionTo;
    if (playerId) body.player_id = playerId;
    try {
      const response = await this.api.post(`/session/${sessionId}/move`, body);
      return response.data;
    } catch (err: any) {
      // 409 "already processing" means the server never applied the move (it
      // could not take the game lock), so retrying is safe. Retry quietly a
      // few times before showing the player anything.
      let lastError = err;
      for (const wait of [150, 400, 900]) {
        const detail = lastError?.response?.data?.detail;
        if (lastError?.response?.status !== 409 || typeof detail !== 'string' || !detail.startsWith('Another game action')) throw lastError;
        await new Promise(resolve => setTimeout(resolve, wait));
        try {
          const response = await this.api.post(`/session/${sessionId}/move`, body);
          return response.data;
        } catch (retryError) {
          lastError = retryError;
        }
      }
      throw lastError;
    }
  }

  async setCartelBoss(sessionId: string, playerColor: string, position: string, playerId: string): Promise<GameState> {
    const response = await this.api.post(`/session/${sessionId}/cartel-boss`, {
      player_color: playerColor,
      position,
      player_id: playerId,
    });
    return response.data;
  }

  async getLegalMoves(sessionId: string, position: string): Promise<string[]> {
    const response = await this.api.get(`/session/${sessionId}/legal-moves/${position}`);
    return response.data.legal_moves;
  }

  async setCountryChoice(sessionId: string, playerColor: string, country: string, playerId: string): Promise<void> {
    await this.api.post(`/session/${sessionId}/country`, { player_color: playerColor, country, player_id: playerId });
  }

  async setReady(sessionId: string, playerColor: string, country: string, playerId: string): Promise<GameSession> {
    const response = await this.api.post(`/session/${sessionId}/ready`, { player_color: playerColor, country, player_id: playerId });
    return response.data;
  }

  async setUnready(sessionId: string, playerColor: string, playerId: string): Promise<void> {
    await this.api.post(`/session/${sessionId}/unready`, { player_color: playerColor, player_id: playerId });
  }

  async requestRematch(sessionId: string, playerColor: string, playerId: string): Promise<{ rematch_session_id: string | null; rematch_requested_by: string | null }> {
    const response = await this.api.post(`/session/${sessionId}/rematch`, { player_color: playerColor, player_id: playerId });
    return response.data;
  }

  async declineRematch(sessionId: string, playerColor: string, playerId: string): Promise<void> {
    await this.api.post(`/session/${sessionId}/rematch/decline`, { player_color: playerColor, player_id: playerId });
  }

  async resign(sessionId: string, playerColor: string, playerId: string): Promise<GameState> {
    const response = await this.api.post(`/session/${sessionId}/resign`, { player_color: playerColor, player_id: playerId });
    return response.data;
  }

  async drawAction(sessionId: string, playerColor: string, action: 'offer' | 'accept' | 'decline', playerId: string): Promise<GameSession> {
    const response = await this.api.post(`/session/${sessionId}/draw`, { player_color: playerColor, action, player_id: playerId });
    return response.data;
  }

  async joinQueue(queueType: string, playerId: string, username?: string, token?: string, timeSeconds = 900, incrementSeconds = 0): Promise<{ matched: boolean; session_id?: string; player_color?: string; player_token?: string }> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await this.api.post(`/queue/${queueType}`, { player_id: playerId, username, time_seconds: timeSeconds, increment_seconds: incrementSeconds }, { headers });
    return res.data;
  }

  async queueStatus(queueType: string, playerId: string, token?: string): Promise<{ in_queue: boolean; matched: boolean; session_id?: string; player_color?: string; player_token?: string }> {
    const headers = token ? { Authorization: `Bearer ${token}` } : undefined;
    const res = await this.api.get(`/queue/${queueType}/status`, { params: { player_id: playerId }, headers });
    return res.data;
  }

  async leaveQueue(queueType: string, playerId: string, token?: string): Promise<void> {
    const headers = token ? { Authorization: `Bearer ${token}` } : undefined;
    await this.api.delete(`/queue/${queueType}`, { params: { player_id: playerId }, headers });
  }

  async submitBan(sessionId: string, playerColor: string, country: string, playerId: string): Promise<void> {
    await this.api.post(`/session/${sessionId}/ban`, { player_color: playerColor, country, player_id: playerId });
  }

  async getLeaderboard(): Promise<{ rank: number; id: string; username: string; rating: number; rd: number }[]> {
    const res = await this.api.get('/leaderboard');
    return res.data.leaderboard;
  }

  async joinBot(sessionId: string, difficulty: BotLevel = DEFAULT_BOT_LEVEL): Promise<{ bot_color: string }> {
    const response = await this.api.post(`/session/${sessionId}/join-bot`, { difficulty });
    return response.data;
  }

  async botMove(sessionId: string, botColor: string): Promise<GameState> {
    const response = await this.api.post(`/session/${sessionId}/bot-move`, { bot_color: botColor }, { timeout: 20000 });
    return response.data;
  }
}

export const gameAPI = new GameAPI();

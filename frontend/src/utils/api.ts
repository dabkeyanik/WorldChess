/**API utility functions */

import axios, { AxiosInstance } from 'axios';
import { GameState, GameSession } from '../types/game';

const API_BASE_URL = import.meta.env.VITE_API_URL || '/api';

class GameAPI {
  private api: AxiosInstance;

  constructor() {
    this.api = axios.create({
      baseURL: API_BASE_URL,
      headers: {
        'Content-Type': 'application/json',
      },
    });
  }

  async getCountries(): Promise<string[]> {
    const response = await this.api.get('/countries');
    return response.data.countries;
  }

  async createSession(): Promise<string> {
    const response = await this.api.post('/session');
    return response.data.session_id;
  }

  async createPublicSession(): Promise<string> {
    const response = await this.api.post('/session', { public: true });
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

  async joinSession(sessionId: string, playerId: string, username?: string): Promise<{ player_color: string }> {
    const response = await this.api.post(`/session/${sessionId}/join`, {
      player_id: playerId,
      ...(username ? { username } : {}),
    });
    return response.data;
  }

  async startGame(
    sessionId: string,
    whiteCountry: string,
    blackCountry: string,
  ): Promise<GameSession> {
    const response = await this.api.post(`/session/${sessionId}/start`, {
      white_country: whiteCountry,
      black_country: blackCountry,
    });
    return response.data;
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
    const response = await this.api.post(`/session/${sessionId}/move`, body);
    return response.data;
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

  async joinQueue(queueType: string, playerId: string, username?: string, token?: string): Promise<{ matched: boolean; session_id?: string; player_color?: string }> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await this.api.post(`/queue/${queueType}`, { player_id: playerId, username }, { headers });
    return res.data;
  }

  async queueStatus(queueType: string, playerId: string): Promise<{ in_queue: boolean; matched: boolean; session_id?: string; player_color?: string }> {
    const res = await this.api.get(`/queue/${queueType}/status`, { params: { player_id: playerId } });
    return res.data;
  }

  async leaveQueue(queueType: string, playerId: string): Promise<void> {
    await this.api.delete(`/queue/${queueType}`, { params: { player_id: playerId } });
  }

  async submitBan(sessionId: string, playerColor: string, country: string, playerId: string): Promise<void> {
    await this.api.post(`/session/${sessionId}/ban`, { player_color: playerColor, country, player_id: playerId });
  }

  async getLeaderboard(): Promise<{ rank: number; id: string; username: string; rating: number; rd: number }[]> {
    const res = await this.api.get('/leaderboard');
    return res.data.leaderboard;
  }

  async joinBot(sessionId: string, difficulty: 'easy' | 'medium' | 'hard' = 'medium'): Promise<{ bot_color: string }> {
    const response = await this.api.post(`/session/${sessionId}/join-bot`, { difficulty });
    return response.data;
  }

  async botMove(sessionId: string, botColor: string): Promise<GameState> {
    const response = await this.api.post(`/session/${sessionId}/bot-move`, { bot_color: botColor });
    return response.data;
  }
}

export const gameAPI = new GameAPI();

import axios from 'axios';
import { supabase } from './supabase';
import { User } from '../models/user';
import { GameSession } from '../models/game';

const API_BASE = import.meta.env.VITE_API_URL || '/api';
const api = axios.create({ baseURL: API_BASE, headers: { 'Content-Type': 'application/json' } });

export const authApi = {
  async register(username: string, email: string, password: string): Promise<{ token: string; user: User }> {
    const { data, error } = await supabase.auth.signUp({ email, password });
    if (error) throw new Error(error.message);
    const token = data.session?.access_token;
    if (!token) throw new Error('Check your email to confirm your account, then log in.');
    const res = await api.post('/auth/profile', { username }, { headers: { Authorization: `Bearer ${token}` } });
    return { token, user: res.data };
  },

  async login(email: string, password: string): Promise<{ token: string; user: User }> {
    const { data, error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) throw new Error(error.message);
    const token = data.session!.access_token;
    const res = await api.get('/auth/me', { headers: { Authorization: `Bearer ${token}` } });
    return { token, user: res.data };
  },

  async me(token: string): Promise<User> {
    const res = await api.get('/auth/me', { headers: { Authorization: `Bearer ${token}` } });
    return res.data;
  },

  async heartbeat(token: string): Promise<void> {
    await api.post('/auth/heartbeat', {}, { headers: { Authorization: `Bearer ${token}` } });
  },

  async signInWithGoogle(): Promise<void> {
    const { error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: { redirectTo: window.location.origin },
    });
    if (error) throw new Error(error.message);
  },

  async createProfile(username: string, token: string): Promise<User> {
    const res = await api.post('/auth/profile', { username }, { headers: { Authorization: `Bearer ${token}` } });
    return res.data;
  },

  async getMyGames(token: string): Promise<GameHistoryEntry[]> {
    const res = await api.get('/auth/me/games', { headers: { Authorization: `Bearer ${token}` } });
    return res.data.games;
  },

  async getPublicProfile(username: string): Promise<PublicProfile> {
    const res = await api.get(`/auth/users/${encodeURIComponent(username)}`);
    return res.data;
  },
  async getArchivedGame(gameId: number): Promise<GameSession> {
    const res = await api.get(`/auth/games/${gameId}`);
    return res.data;
  },

  async getSseTicket(token: string): Promise<string> {
    const res = await api.post('/friends/sse-ticket', {}, { headers: { Authorization: `Bearer ${token}` } });
    return res.data.ticket;
  },

  async logout(): Promise<void> {
    await supabase.auth.signOut();
  },
};

export interface GameHistoryEntry {
  id: number;
  opponent: string;
  outcome: 'win' | 'loss' | 'draw';
  rating_before: number | null;
  rating_after: number | null;
  change: number | null;
  played_at: number;
  color: 'white' | 'black';
  session_id?: string | null;
  game_type: 'ranked' | 'casual_random' | 'casual_choice' | 'bot';
  /** This player's country and the opponent's, when the game's moves were saved. */
  country?: string | null;
  opponent_country?: string | null;
  /** False for older games saved before their moves were kept. */
  has_moves?: boolean;
}

export interface PublicProfile {
  username: string; rating: number; rating_deviation: number; last_seen: number;
  games_played: number; wins: number; draws: number; losses: number;
  games: GameHistoryEntry[];
}

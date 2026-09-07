import axios from 'axios';
import { User } from '../models/user';

const API_BASE = import.meta.env.VITE_API_URL || '/api';
const api = axios.create({ baseURL: API_BASE, headers: { 'Content-Type': 'application/json' } });

const auth = (token: string) => ({ headers: { Authorization: `Bearer ${token}` } });

export const friendsApi = {
  async search(q: string, token: string): Promise<User[]> {
    const res = await api.get('/friends/search', { params: { q }, ...auth(token) });
    return res.data.users;
  },

  async sendRequest(targetId: string, token: string): Promise<void> {
    await api.post('/friends/request', { target_id: targetId }, auth(token));
  },

  async acceptRequest(reqId: number, token: string): Promise<void> {
    await api.post(`/friends/request/${reqId}/accept`, {}, auth(token));
  },

  async declineRequest(reqId: number, token: string): Promise<void> {
    await api.post(`/friends/request/${reqId}/decline`, {}, auth(token));
  },

  async cancelRequest(reqId: number, token: string): Promise<void> {
    await api.delete(`/friends/request/${reqId}`, auth(token));
  },

  async removeFriend(otherId: string, token: string): Promise<void> {
    await api.delete(`/friends/friend/${otherId}`, auth(token));
  },

  async sendInvite(toId: string, sessionId: string, token: string): Promise<void> {
    await api.post('/friends/invite', { to_id: toId, session_id: sessionId }, auth(token));
  },

  async respondInvite(inviteId: number, status: 'accepted' | 'declined', token: string): Promise<{ session_id: string }> {
    const res = await api.post(`/friends/invite/${inviteId}/respond`, { status }, auth(token));
    return res.data;
  },
};

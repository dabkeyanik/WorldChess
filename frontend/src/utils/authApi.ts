import axios from 'axios';
import { User } from '../types/user';

const API_BASE = import.meta.env.VITE_API_URL || '/api';
const api = axios.create({ baseURL: API_BASE, headers: { 'Content-Type': 'application/json' } });

export const authApi = {
  async register(username: string, email: string, password: string): Promise<{ token: string; user: User }> {
    const res = await api.post('/auth/register', { username, email, password });
    return res.data;
  },

  async login(email: string, password: string): Promise<{ token: string; user: User }> {
    const res = await api.post('/auth/login', { email, password });
    return res.data;
  },

  async me(token: string): Promise<User> {
    const res = await api.get('/auth/me', { headers: { Authorization: `Bearer ${token}` } });
    return res.data;
  },

  async heartbeat(token: string): Promise<void> {
    await api.post('/auth/heartbeat', {}, { headers: { Authorization: `Bearer ${token}` } });
  },
};

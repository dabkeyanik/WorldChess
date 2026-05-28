import React, { useState } from 'react';
import { authApi } from '../utils/authApi';
import { User } from '../types/user';
import './AuthScreen.css';

interface AuthScreenProps {
  onAuth: (user: User, token: string) => void;
  onClose: () => void;
}

const AuthScreen: React.FC<AuthScreenProps> = ({ onAuth, onClose }) => {
  const [tab, setTab] = useState<'login' | 'register'>('login');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const [loading, setLoading] = useState(false);

  const switchTab = (t: 'login' | 'register') => {
    setTab(t);
    setError('');
    setInfo('');
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setInfo('');
    setLoading(true);
    try {
      let result;
      if (tab === 'register') {
        result = await authApi.register(username.trim(), email.trim(), password);
      } else {
        result = await authApi.login(email.trim(), password);
      }
      onAuth(result.user, result.token);
    } catch (err: any) {
      const msg: string = err?.message ?? 'Something went wrong. Try again.';
      if (msg.toLowerCase().includes('check your email')) {
        setInfo(msg);
      } else {
        setError(msg);
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-overlay" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="auth-modal">
        <button className="auth-close" onClick={onClose} aria-label="Close">✕</button>
        <h2 className="auth-title">World Chess</h2>

        <div className="auth-tabs">
          <button
            className={`auth-tab${tab === 'login' ? ' active' : ''}`}
            onClick={() => switchTab('login')}
          >
            Log In
          </button>
          <button
            className={`auth-tab${tab === 'register' ? ' active' : ''}`}
            onClick={() => switchTab('register')}
          >
            Register
          </button>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {tab === 'register' && (
            <input
              type="text"
              placeholder="Username (letters, numbers, _ -)"
              value={username}
              onChange={e => setUsername(e.target.value)}
              required
              autoFocus
              autoComplete="username"
            />
          )}
          <input
            type="email"
            placeholder="Email"
            value={email}
            onChange={e => setEmail(e.target.value)}
            required
            autoFocus={tab === 'login'}
            autoComplete="email"
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={e => setPassword(e.target.value)}
            required
            autoComplete={tab === 'register' ? 'new-password' : 'current-password'}
          />
          {error && <p className="auth-error">{error}</p>}
          {info && <p className="auth-info">{info}</p>}
          {!info && (
            <button type="submit" className="auth-submit" disabled={loading}>
              {loading ? '...' : tab === 'register' ? 'Create Account' : 'Log In'}
            </button>
          )}
        </form>

        <p className="auth-guest-note">You can also play as a guest — no account needed.</p>
      </div>
    </div>
  );
};

export default AuthScreen;

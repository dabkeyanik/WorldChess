import React, { useState } from 'react';
import { authApi } from '../services/authApi';
import { User } from '../models/user';
import './AuthScreen.css';

interface UsernameScreenProps {
  token: string;
  onDone: (user: User) => void;
  onSignOut: () => void;
}

const UsernameScreen: React.FC<UsernameScreenProps> = ({ token, onDone, onSignOut }) => {
  const [username, setUsername] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const user = await authApi.createProfile(username.trim(), token);
      onDone(user);
    } catch (err: any) {
      const msg: string = err?.response?.data?.detail ?? err?.message ?? 'Something went wrong.';
      setError(msg);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-overlay">
      <div className="auth-modal">
        <h2 className="auth-title">Pick a Username</h2>
        <p style={{ color: '#8890c0', marginBottom: '12px', fontSize: '14px' }}>
          Choose a username to display to other players.
        </p>
        <form onSubmit={handleSubmit} className="auth-form">
          <input
            type="text"
            placeholder="Username (letters, numbers, _ -)"
            value={username}
            onChange={e => setUsername(e.target.value)}
            required
            autoFocus
            autoComplete="username"
          />
          {error && <p className="auth-error">{error}</p>}
          <button type="submit" className="auth-submit" disabled={loading || !username.trim()}>
            {loading ? '...' : 'Continue'}
          </button>
        </form>
        <p className="auth-guest-note">
          Wrong account?{' '}
          <button onClick={onSignOut} style={{ background: 'none', border: 'none', color: '#5b6fff', cursor: 'pointer', fontFamily: 'inherit', fontSize: 'inherit', padding: 0, textDecoration: 'underline' }}>
            Sign out
          </button>
        </p>
      </div>
    </div>
  );
};

export default UsernameScreen;

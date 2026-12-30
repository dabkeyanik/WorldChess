import React, { useState, useEffect } from 'react';
import { FriendsData, FriendRequest, GameInvite, User } from '../models/user';
import { friendsApi } from '../services/friendsApi';
import './FriendsPanel.css';
import UiIcon from './UiIcon';
import useEscapeToClose from './useEscapeToClose';
import TimeControlPicker, { formatClock, useTimeControl } from './TimeControlPicker';

interface FriendsPanelProps {
  authUser: User;
  authToken: string;
  friendsData: FriendsData;
  view: 'network' | 'explore';
  onViewChange: (view: 'network' | 'explore') => void;
  onViewProfile: (username: string) => void;
  onClose: () => void;
  onChallengeFriend: (friendId: string, timeSeconds: number, incrementSeconds: number) => Promise<void>;
  onAcceptInvite: (inviteId: number, sessionId: string, inviteType?: 'game' | 'rematch') => Promise<void>;
  onDeclineInvite: (inviteId: number, sessionId: string, inviteType?: 'game' | 'rematch') => Promise<void>;
}

const FriendsPanel: React.FC<FriendsPanelProps> = ({
  authUser, authToken, friendsData, view, onViewChange, onViewProfile, onClose,
  onChallengeFriend, onAcceptInvite, onDeclineInvite,
}) => {
  const [searchQ, setSearchQ] = useState('');
  const [searchResults, setSearchResults] = useState<User[]>([]);
  const [searching, setSearching] = useState(false);
  const [sentIds, setSentIds] = useState<Set<string>>(new Set());
  const [challengingId, setChallengingId] = useState<string | null>(null);
  const [copiedCode, setCopiedCode] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<{ id: string; name: string } | null>(null);
  // The friend being challenged while their game options are open.
  const [challengeTarget, setChallengeTarget] = useState<{ id: string; name: string } | null>(null);
  const clock = useTimeControl();
  const [actionError, setActionError] = useState('');
  const [pendingActions, setPendingActions] = useState<Set<string>>(new Set());
  const [dismissedActions, setDismissedActions] = useState<Set<string>>(new Set());

  const runAction = async (key: string, action: () => Promise<void>) => {
    setPendingActions(prev => new Set(prev).add(key));
    setDismissedActions(prev => new Set(prev).add(key));
    setActionError('');
    try { await action(); }
    catch (err: any) {
      setDismissedActions(prev => { const next = new Set(prev); next.delete(key); return next; });
      setActionError(err?.response?.data?.detail ?? 'Action failed. Please try again.');
    } finally {
      setPendingActions(prev => { const next = new Set(prev); next.delete(key); return next; });
    }
  };

  useEffect(() => {
    if (searchQ.length < 2) { setSearchResults([]); return; }
    const t = setTimeout(async () => {
      setSearching(true);
      try {
        setSearchResults(await friendsApi.search(searchQ, authToken));
      } catch { setSearchResults([]); }
      finally { setSearching(false); }
    }, 400);
    return () => clearTimeout(t);
  }, [searchQ, authToken]);

  useEscapeToClose(() => {
    if (challengeTarget) setChallengeTarget(null);
    else if (!removeTarget) onClose();
  });

  const handleSendRequest = async (targetId: string) => {
    setActionError('');
    setSentIds(prev => new Set(prev).add(targetId));
    try {
      await friendsApi.sendRequest(targetId, authToken);
    } catch (err: any) {
      setSentIds(prev => { const next = new Set(prev); next.delete(targetId); return next; });
      setActionError(err?.response?.data?.detail ?? 'Failed to send request');
    }
  };

  const handleCancelRequest = async (reqId: number) => {
    await runAction(`outgoing-${reqId}`, () => friendsApi.cancelRequest(reqId, authToken));
  };

  const handleAcceptRequest = async (req: FriendRequest) => {
    await runAction(`request-${req.id}`, () => friendsApi.acceptRequest(req.id, authToken));
  };

  const handleDeclineRequest = async (req: FriendRequest) => {
    await runAction(`request-${req.id}`, () => friendsApi.declineRequest(req.id, authToken));
  };

  const handleRemoveFriend = async (otherId: string, name: string) => {
    setRemoveTarget({ id: otherId, name });
  };

  const confirmRemoveFriend = async () => {
    if (!removeTarget) return;
    const { id } = removeTarget;
    setRemoveTarget(null);
    try { await friendsApi.removeFriend(id, authToken); }
    catch { /* silently ignore */ }
  };

  const handleChallenge = async (friendId: string) => {
    setChallengeTarget(null);
    setChallengingId(friendId);
    setActionError('');
    try { await onChallengeFriend(friendId, clock.timeSeconds, clock.incrementSeconds); }
    catch { setActionError('Failed to challenge friend'); }
    finally { setChallengingId(null); }
  };

  const handleCopyCode = () => {
    navigator.clipboard.writeText(authUser.friend_code).catch(() => {});
    setCopiedCode(true);
    setTimeout(() => setCopiedCode(false), 2000);
  };

  const { friends, incoming_requests, outgoing_requests, invites } = friendsData;
  const badge = incoming_requests.length + invites.length;

  return (
    <div className="fp-overlay" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="friends-panel" role="dialog" aria-modal="true" aria-label="Friends and player discovery">

        {removeTarget && (
          <div className="fp-confirm-scrim" role="dialog" aria-modal="true" aria-label="Remove friend">
            <div className="fp-confirm">
              <span className="fp-confirm-kicker">SOCIAL CONTROL</span>
              <h3>Remove {removeTarget.name}?</h3>
              <p>They will disappear from your friends list. You can add them again later.</p>
              <div>
                <button onClick={() => setRemoveTarget(null)}>Cancel</button>
                <button className="fp-confirm-danger" onClick={confirmRemoveFriend}>Remove friend</button>
              </div>
            </div>
          </div>
        )}

        {challengeTarget && (
          <div className="fp-confirm-scrim" role="dialog" aria-modal="true" aria-label={`Challenge ${challengeTarget.name}`}
            onClick={e => e.target === e.currentTarget && setChallengeTarget(null)}>
            <div className="fp-confirm fp-challenge-sheet">
              <span className="fp-confirm-kicker">PRIVATE TABLE</span>
              <h3>Challenge {challengeTarget.name}</h3>
              <p>They get an invite to join your game.</p>
              <TimeControlPicker value={clock.value} onChange={clock.choose} allowUntimed note="Your friend plays with the clock you choose." />
              <div>
                <button onClick={() => setChallengeTarget(null)}>Cancel</button>
                <button className="fp-confirm-primary" autoFocus onClick={() => handleChallenge(challengeTarget.id)}>
                  Send invite · {formatClock(clock.timeSeconds, clock.incrementSeconds)}
                </button>
              </div>
            </div>
          </div>
        )}

        <div className="fp-header">
          <span className="fp-title">
            Friends
            {badge > 0 && <span className="fp-badge">{badge}</span>}
          </span>
          <button className="fp-close" onClick={onClose} aria-label="Close"><UiIcon name="close" /></button>
        </div>

        <nav className="fp-nav" aria-label="Social navigation">
          <button className={view === 'network' ? 'active' : ''} onClick={() => onViewChange('network')}>My network</button>
          <button className={view === 'explore' ? 'active' : ''} onClick={() => onViewChange('explore')}><UiIcon name="search" size={14}/> Explore players</button>
        </nav>

        {view === 'network' && <div className="fp-code-row">
          <span className="fp-code-label">Your code</span>
          <code className="fp-code">{authUser.friend_code}</code>
          <button className="fp-copy-btn" onClick={handleCopyCode} title="Copy friend code">
            {copiedCode ? '✓' : '⧉'}
          </button>
        </div>}

        {view === 'explore' && <div className="fp-explore-intro"><small>PLAYER DIRECTORY</small><h2>Find your next rival.</h2><p>Search the World Chess arena, inspect a public record, or send a connection request.</p></div>}
        {view === 'explore' && <div className="fp-search fp-search--explore">
          <input
            type="text"
            placeholder="Search username or paste code..."
            value={searchQ}
            onChange={e => setSearchQ(e.target.value)}
          />
          {searchQ.length >= 2 && (
            <div className="fp-search-results">
              {searching && <div className="fp-search-item fp-search-hint">Searching...</div>}
              {!searching && searchResults.length === 0 && (
                <div className="fp-search-item fp-search-hint">No users found</div>
              )}
              {searchResults.map(u => (
                <div key={u.id} className="fp-search-item">
                  <button className="fp-search-name" onClick={() => onViewProfile(u.username)}>{u.username}<small>View public record</small></button>
                  {sentIds.has(u.id) ? (
                    <span className="fp-sent-label">Sent ✓</span>
                  ) : (
                    <button className="fp-action-btn fp-add-btn" onClick={() => handleSendRequest(u.id)}>
                      Add
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>}

        {actionError && <p className="fp-error">{actionError}</p>}

        {view === 'network' && incoming_requests.length > 0 && (
          <div className="fp-section">
            <div className="fp-section-title">Requests ({incoming_requests.length})</div>
            {incoming_requests.filter(req => !dismissedActions.has(`request-${req.id}`)).map(req => (
              <div key={req.id} className="fp-row">
                <span className="fp-row-name">{req.from_username}</span>
                <button className="fp-action-btn fp-accept-btn" onClick={() => handleAcceptRequest(req)} title="Accept">✓</button>
                <button className="fp-action-btn fp-decline-btn" onClick={() => handleDeclineRequest(req)} title="Decline">✗</button>
              </div>
            ))}
          </div>
        )}

        {view === 'network' && outgoing_requests.length > 0 && (
          <div className="fp-section">
            <div className="fp-section-title">Pending ({outgoing_requests.length})</div>
            {outgoing_requests.filter(req => !dismissedActions.has(`outgoing-${req.id}`)).map(req => (
              <div key={req.id} className="fp-row">
                <span className="fp-row-name fp-row-name--muted">{req.to_username}</span>
                <button
                  className="fp-action-btn fp-decline-btn"
                  onClick={() => handleCancelRequest(req.id)}
                  title="Cancel request"
                >✗</button>
              </div>
            ))}
          </div>
        )}

        {view === 'network' && invites.length > 0 && (
          <div className="fp-section">
            <div className="fp-section-title">Game Invites ({invites.length})</div>
            {invites.filter(inv => !dismissedActions.has(`invite-${inv.id}`)).map((inv: GameInvite) => (
              <div key={inv.id} className="fp-row">
                <UiIcon name={inv.invite_type === 'rematch' ? 'refresh' : 'friends'} size={16} />
                <span className="fp-row-name">{inv.from_username}<small>{inv.invite_type === 'rematch' ? 'Rematch requested' : 'Arena duel'}</small></span>
                <button className="fp-action-btn fp-join-btn" disabled={pendingActions.has(`invite-${inv.id}`)} onClick={() => runAction(`invite-${inv.id}`, () => onAcceptInvite(inv.id, inv.session_id, inv.invite_type))}>
                  {inv.invite_type === 'rematch' ? 'Accept' : 'Join'}
                </button>
                <button className="fp-action-btn fp-decline-btn" onClick={() => runAction(`invite-${inv.id}`, () => onDeclineInvite(inv.id, inv.session_id, inv.invite_type))} title="Decline"><UiIcon name="close" size={14} /></button>
              </div>
            ))}
          </div>
        )}

        {view === 'network' && <div className="fp-section fp-section-friends">
          <div className="fp-section-title">
            Friends ({friends.filter(f => f.online).length} online)
          </div>
          {friends.length === 0 && (
            <p className="fp-empty">No friends yet. Search by username or friend code above.</p>
          )}
          {friends.map(f => (
            <div key={f.id} className="fp-row">
              <span className={`fp-dot${f.online ? ' fp-dot-online' : ''}`} />
              <button className="fp-row-name fp-profile-link" onClick={() => onViewProfile(f.username)}>{f.username}</button>
              <button
                className="fp-action-btn fp-challenge-btn"
                onClick={() => setChallengeTarget({ id: f.id, name: f.username })}
                disabled={challengingId === f.id}
                title="Challenge to a game"
              >
                {challengingId === f.id ? <span className="fp-spinner" /> : <UiIcon name="friends" size={15} />}
              </button>
              <button
                className="fp-action-btn fp-remove-btn"
                onClick={() => handleRemoveFriend(f.id, f.username)}
                title="Remove friend"
              >
                <UiIcon name="close" size={14} />
              </button>
            </div>
          ))}
        </div>}

      </div>
    </div>
  );
};

export default FriendsPanel;

export interface User {
  id: string;
  username: string;
  email: string;
  friend_code: string;
  last_seen: number;
  elo: number;           // legacy
  glicko_rating?: number;
  glicko_rd?: number;
}

export interface FriendEntry {
  id: string;
  username: string;
  friend_code: string;
  last_seen: number;
  online: boolean;
  elo?: number;
  glicko_rating?: number;
}

export interface FriendRequest {
  id: number;
  from_id: string;
  to_id: string;
  from_username: string;
  to_username: string;
  status: string;
  created_at: number;
}

export interface GameInvite {
  id: number;
  from_id: string;
  to_id: string;
  from_username: string;
  session_id: string;
  status: string;
  created_at: number;
  expires_at: number;
  invite_type?: 'game' | 'rematch';
}

export interface FriendsData {
  friends: FriendEntry[];
  incoming_requests: FriendRequest[];
  outgoing_requests: FriendRequest[];
  invites: GameInvite[];
}

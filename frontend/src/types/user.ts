export interface User {
  id: number;
  username: string;
  email: string;
  friend_code: string;
  last_seen: number;
}

export interface FriendEntry {
  id: number;
  username: string;
  friend_code: string;
  last_seen: number;
  online: boolean;
}

export interface FriendRequest {
  id: number;
  from_id: number;
  to_id: number;
  from_username: string;
  to_username: string;
  status: string;
  created_at: number;
}

export interface GameInvite {
  id: number;
  from_id: number;
  to_id: number;
  from_username: string;
  session_id: string;
  status: string;
  created_at: number;
  expires_at: number;
}

export interface FriendsData {
  friends: FriendEntry[];
  incoming_requests: FriendRequest[];
  invites: GameInvite[];
}

"""
Game session management for multiplayer
"""

import uuid
import time
import pickle
import os
import logging
from typing import Dict, List, Optional
from .types import Country, Color
from .engine import GameEngine
import random

log = logging.getLogger(__name__)


class GameSession:
    """Manages a single game session"""

    def __init__(self, session_id: Optional[str] = None):
        self.session_id = session_id or str(uuid.uuid4())
        self.white_player_id: Optional[str] = None
        self.black_player_id: Optional[str] = None
        self.engine: Optional[GameEngine] = None
        self.status = "waiting"  # waiting, playing, finished
        self.last_activity: float = time.time()
        self.spectators: set = set()
        self.rematch_session_id: Optional[str] = None
        self.rematch_requested_by: Optional[str] = None  # "white" or "black"
        self.rematch_declined: bool = False
        self.white_country_choice: Optional[str] = None
        self.black_country_choice: Optional[str] = None
        self.white_ready: bool = False
        self.black_ready: bool = False
        self.draw_offered_by: Optional[str] = None
        self.bot_color: Optional[str] = None
        self.bot_depth: int = 3
        self.public: bool = False
        self.white_username: Optional[str] = None
        self.black_username: Optional[str] = None
        self.white_last_active: float = time.time()
        self.black_last_active: float = time.time()
        self.game_type: str = 'casual_choice'  # 'ranked', 'casual_random', 'casual_choice'
        self.white_ban: Optional[str] = None
        self.black_ban: Optional[str] = None
        self.elo_applied: bool = False
        self.white_elo_change: Optional[int] = None
        self.black_elo_change: Optional[int] = None
        # Glicko-2 snapshots taken at game start for in-game projection display
        self.white_glicko_rating: Optional[float] = None
        self.white_glicko_rd: Optional[float] = None
        self.black_glicko_rating: Optional[float] = None
        self.black_glicko_rd: Optional[float] = None

    def touch(self) -> None:
        self.last_activity = time.time()

    def add_spectator(self, player_id: str) -> None:
        self.spectators.add(player_id)

    def add_player(self, player_id: str) -> bool:
        """Add a player to the session, returns False if full with different players"""
        if self.white_player_id == player_id or self.black_player_id == player_id:
            return True  # existing player rejoining
        if self.white_player_id is None:
            self.white_player_id = player_id
            return True
        elif self.black_player_id is None:
            self.black_player_id = player_id
            return True
        return False

    def start_game(self, white_country: Country, black_country: Country) -> bool:
        """Start the game with given countries"""
        if not self.white_player_id or not self.black_player_id:
            return False
        try:
            self.engine = GameEngine(white_country, black_country)
            self.status = "playing"
            return True
        except ValueError:
            return False

    def spin_country(self) -> Country:
        countries = list(Country)
        return random.choice(countries)

    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "white_player_id": self.white_player_id,
            "black_player_id": self.black_player_id,
            "status": self.status,
            "game_state": self.engine.get_game_state() if self.engine else None,
            "rematch_session_id": getattr(self, 'rematch_session_id', None),
            "rematch_requested_by": getattr(self, 'rematch_requested_by', None),
            "rematch_declined": getattr(self, 'rematch_declined', False),
            "white_country_choice": getattr(self, 'white_country_choice', None),
            "black_country_choice": getattr(self, 'black_country_choice', None),
            "white_ready": getattr(self, 'white_ready', False),
            "black_ready": getattr(self, 'black_ready', False),
            "draw_offered_by": getattr(self, 'draw_offered_by', None),
            "bot_color": getattr(self, 'bot_color', None),
            "bot_depth": getattr(self, 'bot_depth', 3),
            "public": getattr(self, 'public', False),
            "white_username": getattr(self, 'white_username', None),
            "black_username": getattr(self, 'black_username', None),
            "white_last_active": getattr(self, 'white_last_active', None),
            "black_last_active": getattr(self, 'black_last_active', None),
            "game_type": getattr(self, 'game_type', 'casual_choice'),
            "white_ban": getattr(self, 'white_ban', None),
            "black_ban": getattr(self, 'black_ban', None),
            "white_elo_change": getattr(self, 'white_elo_change', None),
            "black_elo_change": getattr(self, 'black_elo_change', None),
            "white_glicko_rating": getattr(self, 'white_glicko_rating', None),
            "white_glicko_rd": getattr(self, 'white_glicko_rd', None),
            "black_glicko_rating": getattr(self, 'black_glicko_rating', None),
            "black_glicko_rd": getattr(self, 'black_glicko_rd', None),
        }


class SessionManager:
    """Manages multiple game sessions with optional disk persistence."""

    def __init__(self, persistence_path: Optional[str] = None):
        self.sessions: Dict[str, GameSession] = {}
        self._path = persistence_path
        if self._path:
            self._load()

    # ── persistence ───────────────────────────────────────────────────────────

    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, 'rb') as f:
                self.sessions = pickle.load(f)
            log.info("Loaded %d session(s) from %s", len(self.sessions), self._path)
        except Exception as e:
            log.warning("Could not load sessions from %s (%s) — starting fresh", self._path, e)
            self.sessions = {}

    def save(self) -> None:
        """Atomically persist all sessions to disk."""
        if not self._path:
            return
        try:
            tmp = self._path + '.tmp'
            with open(tmp, 'wb') as f:
                pickle.dump(self.sessions, f, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, self._path)
        except Exception as e:
            log.error("Failed to save sessions to %s: %s", self._path, e)

    # ── session operations ────────────────────────────────────────────────────

    def get_public_waiting_sessions(self) -> List[dict]:
        """Return minimal info for public sessions open to a second player."""
        result = []
        for sid, s in self.sessions.items():
            if (s.status == "waiting"
                    and getattr(s, 'public', False)
                    and s.white_player_id
                    and not s.black_player_id
                    and not getattr(s, 'bot_color', None)):
                result.append({"session_id": sid, "created_at": s.last_activity})
        return result

    def create_session(self) -> GameSession:
        session = GameSession()
        self.sessions[session.session_id] = session
        self.save()
        return session

    def get_session(self, session_id: str) -> Optional[GameSession]:
        return self.sessions.get(session_id)

    def delete_session(self, session_id: str) -> bool:
        if session_id in self.sessions:
            del self.sessions[session_id]
            self.save()
            return True
        return False

    def cleanup(self, waiting_ttl: int = 1800, active_ttl: int = 7200, finished_ttl: int = 3600) -> List[str]:
        """Remove stale sessions and persist. Returns the list of removed session IDs.

        waiting_ttl:  seconds before an unstarted session expires (default 30 min)
        active_ttl:   seconds before a playing session expires (default 2 h)
        finished_ttl: seconds before a finished session expires (default 1 h)
        """
        now = time.time()
        ttl_map = {"waiting": waiting_ttl, "playing": active_ttl, "finished": finished_ttl}
        stale = [
            sid for sid, s in self.sessions.items()
            if now - s.last_activity > ttl_map.get(s.status, waiting_ttl)
        ]
        for sid in stale:
            del self.sessions[sid]
        if stale:
            log.info("Cleaned up %d stale session(s): %s", len(stale), stale)
            self.save()
        return stale

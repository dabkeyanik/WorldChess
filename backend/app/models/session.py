"""
Game session management for multiplayer
"""

import uuid
from typing import Dict, Optional
from .types import Country, Color
from .engine import GameEngine
import random

class GameSession:
    """Manages a single game session"""
    
    def __init__(self, session_id: Optional[str] = None):
        self.session_id = session_id or str(uuid.uuid4())
        self.white_player_id: Optional[str] = None
        self.black_player_id: Optional[str] = None
        self.engine: Optional[GameEngine] = None
        self.status = "waiting"  # waiting, playing, finished
    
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
        """Randomly spin for a country"""
        countries = list(Country)
        return random.choice(countries)
    
    def to_dict(self) -> Dict:
        """Convert session to dict for JSON"""
        return {
            "session_id": self.session_id,
            "white_player_id": self.white_player_id,
            "black_player_id": self.black_player_id,
            "status": self.status,
            "game_state": self.engine.get_game_state() if self.engine else None
        }


class SessionManager:
    """Manages multiple game sessions"""
    
    def __init__(self):
        self.sessions: Dict[str, GameSession] = {}
    
    def create_session(self) -> GameSession:
        """Create a new game session"""
        session = GameSession()
        self.sessions[session.session_id] = session
        return session
    
    def get_session(self, session_id: str) -> Optional[GameSession]:
        """Get a session by ID"""
        return self.sessions.get(session_id)
    
    def delete_session(self, session_id: str) -> bool:
        """Delete a session"""
        if session_id in self.sessions:
            del self.sessions[session_id]
            return True
        return False

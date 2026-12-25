"""
Type definitions and constants for World Chess variant
"""

from enum import Enum
from dataclasses import dataclass
from typing import List, Tuple, Optional

class Country(Enum):
    """Enum for all playable countries"""
    USA = "USA"
    UK = "UK"
    FRANCE = "FRANCE"
    GERMANY = "GERMANY"
    RUSSIA = "RUSSIA"
    INDIA = "INDIA"
    VATICAN_CITY = "VATICAN_CITY"
    SAUDI_ARABIA = "SAUDI_ARABIA"
    JEFF = "JEFF"
    NDONGO = "NDONGO"
    JAPAN = "JAPAN"
    AUSTRALIA = "AUSTRALIA"
    MEXICO = "MEXICO"
    COLOMBIA = "COLOMBIA"
    NORMAL = "NORMAL"

    # Members are singletons, so identity hashing is exact and far faster than
    # Enum's default (a Python-level hash of the name). Engine search looks up
    # dicts keyed by these enums millions of times per move.
    __hash__ = object.__hash__

class PieceType(Enum):
    """Chess piece types"""
    PAWN = "pawn"
    ROOK = "rook"
    KNIGHT = "knight"
    BISHOP = "bishop"
    QUEEN = "queen"
    KING = "king"

    # Members are singletons, so identity hashing is exact and far faster than
    # Enum's default (a Python-level hash of the name). Engine search looks up
    # dicts keyed by these enums millions of times per move.
    __hash__ = object.__hash__

class Color(Enum):
    """Piece/player colors"""
    WHITE = "white"
    BLACK = "black"

    # Members are singletons, so identity hashing is exact and far faster than
    # Enum's default (a Python-level hash of the name). Engine search looks up
    # dicts keyed by these enums millions of times per move.
    __hash__ = object.__hash__

@dataclass
class Position:
    """Board position (file, rank)"""
    file: int  # 0-7 (a-h)
    rank: int  # 0-7 (1-8 in chess notation)
    
    def to_notation(self) -> str:
        """Convert to standard chess notation (e.g., 'e4')"""
        return chr(ord('a') + self.file) + str(self.rank + 1)
    
    @classmethod
    def from_notation(cls, notation: str) -> 'Position':
        """Create from chess notation (e.g., 'e4')"""
        file = ord(notation[0]) - ord('a')
        rank = int(notation[1]) - 1
        return cls(file, rank)

@dataclass
class Piece:
    """Represents a chess piece"""
    type: PieceType
    color: Color
    position: Position
    has_moved: bool = False
    id: Optional[str] = None  # Unique identifier for tracking

@dataclass
class Move:
    """Represents a chess move"""
    from_pos: Position
    to_pos: Position
    promotion_to: Optional[PieceType] = None
    is_capture: bool = False
    is_en_passant: bool = False
    is_castle: bool = False
    is_explosion: bool = False  # For explosive piece mechanics

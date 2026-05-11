"""
API routes for the World Chess backend
"""

from flask import Blueprint, request, jsonify
from .models.types import Country, Color, Position, Move
from .models.session import SessionManager

api_bp = Blueprint('api', __name__, url_prefix='/api')

# Global session manager
session_manager = SessionManager()

@api_bp.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({"status": "ok"})

@api_bp.route('/countries', methods=['GET'])
def get_countries():
    """Get list of all available countries"""
    countries = [c.value for c in Country]
    return jsonify({"countries": countries})

@api_bp.route('/session', methods=['POST'])
def create_session():
    """Create a new game session"""
    session = session_manager.create_session()
    return jsonify({
        "session_id": session.session_id,
        "status": session.status
    })

@api_bp.route('/session/<session_id>', methods=['GET'])
def get_session(session_id):
    """Get session state"""
    session = session_manager.get_session(session_id)
    if not session:
        return jsonify({"error": "Session not found"}), 404
    return jsonify(session.to_dict())

@api_bp.route('/session/<session_id>/join', methods=['POST'])
def join_session(session_id):
    """Join an existing session"""
    data = request.get_json()
    player_id = data.get('player_id')
    
    session = session_manager.get_session(session_id)
    if not session:
        return jsonify({"error": "Session not found"}), 404
    
    if not session.add_player(player_id):
        return jsonify({"error": "Session is full"}), 400
    
    player_color = "white" if session.white_player_id == player_id else "black"
    
    return jsonify({
        "session_id": session_id,
        "player_color": player_color
    })

@api_bp.route('/session/<session_id>/start', methods=['POST'])
def start_session(session_id):
    """Start a game session"""
    data = request.get_json()
    white_country = data.get('white_country')
    black_country = data.get('black_country')
    
    session = session_manager.get_session(session_id)
    if not session:
        return jsonify({"error": "Session not found"}), 404
    
    try:
        white_country_enum = Country[white_country]
        black_country_enum = Country[black_country]
        
        if not session.start_game(white_country_enum, black_country_enum):
            return jsonify({"error": "Cannot start game"}), 400
        
        return jsonify(session.to_dict())
    except KeyError:
        return jsonify({"error": "Invalid country"}), 400

@api_bp.route('/session/<session_id>/move', methods=['POST'])
def make_move(session_id):
    """Make a move in the game"""
    data = request.get_json()
    from_pos = data.get('from')
    to_pos = data.get('to')
    
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        return jsonify({"error": "Session not found"}), 404
    
    try:
        from_position = Position.from_notation(from_pos)
        to_position = Position.from_notation(to_pos)
        move = Move(from_position, to_position)
        
        if session.engine.make_move(move):
            return jsonify(session.engine.get_game_state())
        else:
            return jsonify({"error": "Invalid move"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@api_bp.route('/session/<session_id>/legal-moves/<piece_pos>', methods=['GET'])
def get_legal_moves(session_id, piece_pos):
    """Get legal moves for a piece"""
    session = session_manager.get_session(session_id)
    if not session or not session.engine:
        return jsonify({"error": "Session not found"}), 404
    
    try:
        pos = Position.from_notation(piece_pos)
        piece = session.engine.board.get_piece(pos)
        
        if not piece:
            return jsonify({"error": "No piece at position"}), 400
        
        if piece.color != session.engine.current_player:
            return jsonify({"error": "Not your piece"}), 400
        
        rules = session.engine.get_current_player_rules()
        moves = rules.get_legal_moves(piece, session.engine.board)
        
        move_notations = [move.to_pos.to_notation() for move in moves]
        return jsonify({"legal_moves": move_notations})
    except Exception as e:
        return jsonify({"error": str(e)}), 400

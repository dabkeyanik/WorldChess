# World Chess - Chess Variant Game

A web-based chess game featuring country-specific rules and multiplayer capabilities.

## Project Structure

```
WorldChess/
├── frontend/          # React + TypeScript web client
│   ├── src/
│   │   ├── components/     # React components
│   │   ├── types/          # TypeScript types
│   │   ├── utils/          # Utility functions
│   │   ├── App.tsx         # Main app component
│   │   └── index.tsx       # Entry point
│   ├── public/
│   └── package.json
├── backend/           # Python Flask server
│   ├── app/
│   │   ├── models/         # Game logic and data models
│   │   │   ├── types.py
│   │   │   ├── board.py
│   │   │   ├── rules.py
│   │   │   ├── engine.py
│   │   │   └── session.py
│   │   ├── api.py          # REST API routes
│   │   └── __init__.py     # Flask app factory
│   ├── run.py              # Server entry point
│   └── requirements.txt    # Python dependencies
└── README.md
```

## Getting Started

### Backend Setup

```bash
# Navigate to backend
cd backend

# Create Python virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run server
python run.py
```

The backend will start on `http://localhost:5000`

### Frontend Setup

```bash
# Navigate to frontend
cd frontend

# Install dependencies
npm install

# Start development server
npm start
```

The frontend will start on `http://localhost:3000`

## Features

### Current Implementation (MVP)

- **USA**: No Rooks, Pawns can attack without moving
- **UK**: No Queen, Pawns can attack directly in front
- **FRANCE**: Pawns can always perform en passant, Queen dies at move 15

### Game Mechanics

- Real-time multiplayer using WebSockets
- Country selection with random spin or manual selection
- Game ends on king capture (not checkmate)
- Move validation with country-specific rules
- Session management for multiple concurrent games

## API Endpoints

- `GET /api/health` - Health check
- `GET /api/countries` - List all countries
- `POST /api/session` - Create new game session
- `GET /api/session/<id>` - Get session state
- `POST /api/session/<id>/join` - Join game session
- `POST /api/session/<id>/start` - Start game
- `POST /api/session/<id>/move` - Make a move
- `GET /api/session/<id>/legal-moves/<position>` - Get legal moves

## Future Implementations

- Remaining 8 countries with their unique mechanics
- Enhanced en passant logic for France
- Piece sacrifice mechanics (Germany, Russia)
- Explosion effects and visual feedback
- Move history and replay system
- ELO rating system
- Spectator mode

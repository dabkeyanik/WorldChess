# Development Setup Guide

## Quick Start

### Backend Setup (Windows)
```bash
cd backend
setup.bat
python run.py
```

### Backend Setup (Mac/Linux)
```bash
cd backend
bash setup.sh
source venv/bin/activate
python run.py
```

### Frontend Setup (Windows)
```bash
cd frontend
setup.bat
npm start
```

### Frontend Setup (Mac/Linux)
```bash
cd frontend
bash setup.sh
npm start
```

## Manual Setup

### Backend
```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run server
python run.py
```

### Frontend
```bash
# Install dependencies
npm install

# Start development server
npm start
```

## Project Overview

### Tech Stack
- **Frontend**: React 18 + TypeScript
- **Backend**: Python 3 + Flask
- **Real-time**: WebSockets (Socket.IO)
- **Database**: None yet (in-memory sessions)

### MVP Features
1. Session creation and player joining
2. Country selection with random spin
3. Basic chess board rendering
4. Legal move validation
5. Move execution
6. Three country implementations:
   - USA (no rooks, pawns attack without moving)
   - UK (no queen, pawns attack in front)
   - France (en passant anywhere, queen dies at move 15)

### Architecture

#### Backend Structure
```
app/
├── models/
│   ├── types.py       # Data classes and enums
│   ├── board.py       # Chess board logic
│   ├── rules.py       # Country-specific rules
│   ├── engine.py      # Game engine
│   └── session.py     # Session management
├── api.py             # REST endpoints
└── __init__.py        # Flask app factory
```

#### Frontend Structure
```
src/
├── components/
│   ├── GameBoard.tsx     # Main game board
│   ├── LobbyScreen.tsx   # Lobby/setup screen
│   └── *.css             # Component styles
├── types/
│   └── game.ts           # Game type definitions
├── utils/
│   ├── api.ts            # API client
│   └── chess.ts          # Chess utilities
├── App.tsx               # Main app
└── index.tsx             # React entry
```

## Next Steps

1. **Test the Basic Flow**
   - Create a game session
   - Join with two players
   - Select countries
   - Play a few moves

2. **Add More Countries** (see rules.py)
   - Germany (sacrifices/explosions)
   - Russia (gulag mechanic)
   - India (knight restrictions)
   - Vatican City (pope moves)
   - Saudi Arabia (bishop explosions)
   - Jeff (queen explosions)
   - Ndongo (two queens)
   - Japan (bishop promotions)

3. **Enhancements**
   - Database for persistent storage
   - User authentication
   - Move history/replay
   - Game statistics
   - Chat/messaging
   - Spectator mode
   - Time controls
   - AI opponent

## Debugging

### Backend Errors
Check console output from `python run.py`. Common issues:
- Port 5000 already in use: change PORT in .env or kill process
- CORS errors: verify FRONTEND_URL in .env
- Import errors: verify all files are in correct locations

### Frontend Errors
Check browser console (F12). Common issues:
- API not responding: ensure backend is running
- 404 errors: check API base URL in utils/api.ts
- TypeScript errors: verify types match backend responses

## API Documentation

See comments in `backend/app/api.py` for detailed endpoint documentation.

Key endpoints:
- `POST /api/session` - Create game
- `POST /api/session/<id>/join` - Join game
- `POST /api/session/<id>/start` - Start with countries
- `POST /api/session/<id>/move` - Make move
- `GET /api/session/<id>/legal-moves/<pos>` - Get valid moves

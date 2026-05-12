# 🎮 World Chess - Quick Start Guide

## 📋 What You Have

A complete web-based chess variant game with:
- **React + TypeScript** frontend
- **Python/Flask** backend  
- **11 playable countries** (MVP has 3 implemented)
- **Online multiplayer** support
- **Professional UI** with chess board

## ⚡ Get Started in 5 Minutes

### Step 1: Build the Frontend (one-time setup)
```bash
cd frontend
npm install
npm run build
```

### Step 2: Start the Server
```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# Mac/Linux:
source venv/bin/activate

pip install -r requirements.txt
python run.py
```
✅ Game running on http://localhost:8000

### Step 3: Play!
1. Click "Create New Game"
2. Copy the session link and share with a friend (or open in another browser)
3. Click "Join Game" and paste the session ID
4. Click "Spin Random" or select countries manually
5. Click "Start Game"
6. Take turns clicking pieces to move them

---

## 📁 Project Structure

```
WorldChess/
├── backend/          # Python FastAPI server (serves everything on :8000)
│   ├── app/models/   # Game logic
│   ├── app/api.py    # REST endpoints
│   └── run.py        # Start server
├── frontend/         # React app
│   ├── src/          # TypeScript components
│   ├── dist/         # Built output (served by FastAPI)
│   └── package.json  # Dependencies
├── SETUP.md          # Detailed setup
├── IMPLEMENTATION.md # What's been built
└── README.md         # Full documentation
```

---

## 🎯 Current Features (MVP)

### Working:
✅ Create and join multiplayer games
✅ Country selection (random spin + manual)
✅ Full chess board with all pieces
✅ Move validation per piece type
✅ Country-specific rules for USA, UK, France
✅ Win on king capture (not checkmate)
✅ Real-time game state updates
✅ Responsive board interface

### Not Yet (But Easy to Add):
- 8 more countries (Ndongo, Japan, Germany, etc.)
- Database storage (currently in-memory)
- User authentication
- Game history
- Chat
- Time controls

---

## 🌍 Country Rules (Implemented)

### USA 🇺🇸
- **No Rooks** (removed from board)
- **Pawns attack without moving** (stay in place after attacking)

### UK 🇬🇧
- **No Queen** (removed from board)
- **Pawns attack directly in front** (not diagonally)

### FRANCE 🇫🇷
- **Pawns can en passant anywhere** (can attack like knights if needed)
- **Queen dies at move 15** (auto-removed from board)

---

## 🔧 API Endpoints

All endpoints use `/api` prefix:

- `POST /session` - Create new game
- `POST /session/<id>/join` - Join with player ID
- `POST /session/<id>/start` - Start game with countries
- `POST /session/<id>/move` - Make a move (from, to)
- `GET /session/<id>/legal-moves/<pos>` - Get valid moves
- `GET /countries` - List all countries

---

## 🚀 Next Steps to Enhance

### Add a New Country
Edit `backend/app/models/rules.py`:
1. Create a new class like `GermanyRules(CountryRules)`
2. Override `setup_pieces()` and `get_legal_moves()`
3. Add to `COUNTRY_RULES` dict at bottom

### Add Database
1. Install: `pip install sqlalchemy`
2. Create models in `backend/app/models/db.py`
3. Replace SessionManager with DB-backed version

### Add Authentication
1. Install: `pip install python-jose passlib`
2. Create User model
3. Add login routes to `backend/app/api.py`

---

## 🐛 Troubleshooting

### Game not loading at http://localhost:8000?
- Backend not running? Run `python run.py` in the backend terminal
- Frontend not built? Run `npm run build` in the frontend directory first

### "Port 8000 already in use"?
- Kill the process: `lsof -ti:8000 | xargs kill -9` (Mac/Linux)

### npm install fails or vite errors?
- Requires Node 16+. Check with `node --version`
- Upgrade via nvm: `nvm install 20 && nvm use 20`
- Clear cache: `npm cache clean --force`

### TypeScript errors?
- All types are in `frontend/src/types/game.ts`
- API responses match types defined there

---

## 📚 Learn More

- **SETUP.md** - Detailed setup instructions
- **README.md** - Full documentation
- **IMPLEMENTATION.md** - Technical details of what's built
- **backend/app/models/** - Well-commented game logic
- **frontend/src/** - React components with comments

---

## 🎓 Project Architecture

### Game Flow
```
Browser (React, served from FastAPI at :8000)
    ↓ (REST API at /api/...)
Backend (FastAPI)
    ├── Game Engine (handles moves)
    ├── Board Logic (piece positions)
    └── Country Rules (special mechanics)
    ↑ (JSON responses)
Browser updates board
```

### Data Flow
```
1. Player clicks square → Frontend
2. Frontend asks backend for legal moves
3. Backend returns moves based on position + country rules
4. Player clicks target → Frontend sends move
5. Backend validates move → Updates game state
6. Backend returns new state → Frontend updates board
```

---

## 💡 Fun Facts About This Implementation

- ♟️ **Full chess implementation** - All piece movements work correctly
- 🎲 **Country variants** - Each country has unique mechanics
- 🔄 **Multiplayer-ready** - Built on session system
- 📱 **Responsive design** - Works on desktop and tablet
- 🏗️ **Extensible architecture** - Easy to add countries and features
- 🧪 **Type-safe** - TypeScript prevents bugs
- 🔐 **Move validation** - No cheating possible

---

## 📞 Support

Check the files:
1. Error messages guide you to the right file
2. Code has comments explaining logic
3. Type errors show exactly what's wrong
4. API responses match documented types

---

**Ready to play? Start your backend and frontend and enjoy World Chess! 🎉**

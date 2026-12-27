# WorldChess — Artist Brief

## What is WorldChess?

WorldChess is a competitive online chess variant platform. The core idea: every country plays chess
differently. Each of the 14 playable countries has a distinct national identity expressed through
mechanically unique pieces and rules — Germany's knights explode when captured, Australia's pawns
move backward, Russia's queen respawns like a nesting doll. The game is played in a browser,
real-time, against other players worldwide or bots.

The aesthetic is dark, premium, competitive — think Lichess meets a modern SaaS product. Not
cartoonish, not academic. The UI is deep navy/indigo with electric blue accents, gold for prestige
actions, red for danger. The primary emotion should be "I'm about to do something interesting."

---

## The 14 Countries — Identity & Mechanics

| # | Country        | Emoji | Core Mechanic Summary                                                                                  |
|---|----------------|-------|--------------------------------------------------------------------------------------------------------|
| 1 | USA            | 🇺🇸   | Pawns capture in-place (stay on their square); Knights replaced by Tanks (need 2 attackers to capture) |
| 2 | UK             | 🇬🇧   | No Queen; King slides any distance like a Queen; Pawns can also capture the piece directly in front    |
| 3 | France         | 🇫🇷   | King (Napoléon) moves as King + can knight-leap; perpetual en passant; Queen auto-removed after move 15|
| 4 | Germany        | 🇩🇪   | Knights explode on capture — 3×3 blast radius destroys all surrounding enemy pieces; one Bishop removed|
| 5 | Russia         | 🇷🇺   | Pawns can retreat; Queen is a Nesting Doll (respawns as Rook → Bishop → Knight → Pawn)                 |
| 6 | India          | 🇮🇳   | Knights need 2 attackers simultaneously to capture; extra Pawns replace Bishops                        |
| 7 | Vatican City   | 🇻🇦   | King (Pope) moves 1–2 squares any direction; extra Bishops replace Knights                             |
| 8 | Saudi Arabia   | 🇸🇦   | Rooks replaced by Knights; Bishops explode on capture (3×3 blast)                                     |
| 9 | Jeff           | 👨    | Queen moves straight only (no diagonals), explodes on capture (5×5 blast)                         |
|10 | Japan          | 🇯🇵   | All Rooks+Knights replaced by 4 Bishops; every Bishop explodes on capture; Pawns promote one rank early, only to Bishop |
|11 | Ndongo         | 👑    | Two Queens (both must be captured to lose); surviving Queen converts to King                           |
|12 | Australia      | 🇦🇺   | Pawns start rank 5, move backward, promote at own back rank; Bishops are poisoned (capturer dies in 2 turns) |
|13 | Mexico         | 🇲🇽   | Major pieces slide through own Pawns; Pawns can never promote; rank-4 Pawns form an impassable wall   |
|14 | Colombia       | 🇨🇴   | Cartel Boss — one piece has a secret target square; if it reaches it, it becomes a Queen instantly     |
|—  | Normal         | ♟     | Standard chess, no special rules                                                                       |

---

## Every Hardcoded Emoji — Complete List

### Country Identifiers
Used in: country selector grid, player panels, match results, queue UI

    🇺🇸  USA
    🇬🇧  United Kingdom
    🇫🇷  France
    🇩🇪  Germany
    🇷🇺  Russia
    🇮🇳  India
    🇻🇦  Vatican City
    🇸🇦  Saudi Arabia
    👨   Jeff (fictional country)
    🇯🇵  Japan
    👑   Ndongo (fictional African kingdom)
    🇦🇺  Australia
    🇲🇽  Mexico
    🇨🇴  Colombia
    ♟   Normal (standard chess)

### Chess Piece Glyphs
These are the Unicode characters currently rendered as pieces on the board.
Your piece art will replace these.

    White: ♔ King  ♕ Queen  ♖ Rook  ♗ Bishop  ♘ Knight  ♙ Pawn
    Black: ♚ King  ♛ Queen  ♜ Rook  ♝ Bishop  ♞ Knight  ♟ Pawn

### In-Game State Indicators
Overlaid on specific pieces to convey their special state

    💥  Exploding piece (Germany Knights / Saudi & Japan Bishops / Jeff Queen)
    👑  Colombia Cartel Boss marker (on the designated piece)
    🛡  USA Tank (replaces Rook visual)
    ☠   Australia Poison Bishop
    🧱  Mexico rank-4 wall Pawn
    💀  Notification banner: "Cartel Boss captured"
    ★   Leaderboard: current user marker

### UI Controls & Feedback

    ⚔   Ranked queue button; friend challenge button
    🎲  Casual Random button; random country option
    🌍  Casual Choice button; Play section header
    🏆  Leaderboard button
    🔒  Ranked mode locked (guests only)
    🤝  Play with Friends section; Offer Draw button
    📖  Learn to Play section
    🔗  Copy invite link
    👁   Spectating label
    🤖  Bot is thinking...
    🔍  Review Game button
    🔄  Rematch button
    🏳  Resign button
    ✅  Accept (rematch / draw offer)
    ❌  Decline (rematch / draw offer)
    🟢  Bot difficulty: Easy
    🟡  Bot difficulty: Medium
    🔴  Bot difficulty: Hard
    👥  Friends panel button
    📋  Game history button
    🎮  Game Over screen header

---

## Asset Technical Specs

### Chess Piece Set (the main deliverable)

- Size: 60×60px (1×) and 120×120px (2×) per piece
- Format: PNG with transparency — no background fill
- Pieces per set: 12 total — 6 white + 6 black (King, Queen, Rook, Bishop, Knight, Pawn)
- Theme variants: The app supports 4 named themes. Design one to start — recommend "classic".
  Theme names: pixel / retro / classic / 3d
- File naming: {theme}_{color}_{type}.png
  Examples: classic_white_king.png, classic_black_pawn.png, classic_white_rook.png

### Special Pieces (Phase 2 — after base set is done)
These are country-specific pieces that replace standard ones visually:

    Tank       → USA, replaces Rook (armored vehicle feel)
    Pope       → Vatican City, replaces King (papal vestments)
    Napoléon   → France, replaces King (Napoleon Bonaparte reference)
    Nesting Doll Queen → Russia, replaces Queen (matryoshka doll)

### Board Squares
The board is already styled in code. For reference only — you do not need to design the board itself:

    Light square: #f0d9b5
    Dark square:  #b58863
    Selected:     #baca44
    Legal move:   #7fc97f
    Square size:  60×60px → full board = 480×480px (8×8)

### App UI Color Palette
Use these exact values if designing full screens:

    Background (body):      #0D0F1A
    Surface (cards):        #1A1C2C
    Elevated (modals):      #1E2038
    Border:                 #2E3268
    Accent blue:            #5B6FFF
    Text:                   #E8EAFF
    Muted text:             #6870B0
    Dim:                    #3A4080
    Green (success):        #3DD47A
    Gold (ranked/prestige): #EAA83B
    Red (danger/resign):    #E84060

### Typography
Font family: Inter
Weights used: Regular (400), Medium (500), SemiBold (600), Bold (700), ExtraBold (800)

### Viewport
Primary target: 1440×900px desktop browser
Board area: 480×480px
Country selector card (lobby grid): approximately 200×120px, 7×2 grid layout

---

## What I Need From You — Delivery Phases

### Phase 1 — Critical (blocks development)
- [ ] Classic chess piece set: 12 pieces × 2 colors × 1× and 2× = 48 PNGs
- [ ] App logo / wordmark: "WorldChess" — works at 32px (favicon) and 256px (app icon)

### Phase 2 — UI Polish
- [ ] Full-page screen designs in Figma at 1440px wide:
      Landing page (guest, not logged in)
      Landing page (logged-in, shows ELO/rank/stats)
      Pre-game lobby (country selection grid, time controls)
      Game screen (board, player clocks, move list)
      Game over overlay (result, ELO change, rematch)
- [ ] Empty state illustrations (e.g. "no game history", "no friends yet")
- [ ] Country card illustrations — small icon per country depicting their unique mechanic (optional
      but high-impact; ~80×80px each)

### Phase 3 — Future
- [ ] Additional piece theme sets (pixel, retro, 3d)
- [ ] Special piece variants (Tank, Pope, Napoléon, Nesting Doll Queen, Cartel Boss)
- [ ] Animated captures (short GIFs or Lottie animations, optional)

---

## Q1: Screenshots to Include With This Brief

Attach all of the following when sending this brief to your artist:

1. Live app screenshot — Lobby screen
   Shows the country selection grid so they see the current card layout and scale

2. Live app screenshot — Game in progress
   Shows the board, player clocks, move list sidebar at actual pixel dimensions

3. Live app screenshot — Game Over modal
   Shows the overlay pattern and result screen

4. Figma mockup exports (from file 7KDsIJuiay2WuQPcLQhPf9)
   Export each frame as PNG at 2×:
   - Landing — Guest
   - Landing — Logged In
   - Pre-Game Lobby
   - Game Screen — In Progress
   - Game Screen — Game Over

5. Closeup screenshot of the current Unicode pieces on the board
   So they can see exactly what they are replacing, at what visual size and weight

---

## Q2: If the Artist Designs a Page in Figma — How to Implement It

Since your artist knows Figma, the workflow is clean and practical.

### Step 1 — Design handoff
Ask them to work in the same Figma file (7KDsIJuiay2WuQPcLQhPf9) on a new page,
or share a new file key with you.

Ask them to follow these conventions so the handoff goes smoothly:
- Use Auto Layout throughout (not absolute/free positioning) — translates cleanly to CSS flexbox
- Name every layer descriptively: nav-bar, hero-text, country-card, not "Frame 47"
- Group related elements and name the groups

### Step 2 — Export assets
Any raster content (illustrations, piece PNGs) → right-click in Figma → Export → PNG at 2×
Drop exported files into: /frontend/public/assets/
Reference in React as: <img src="/assets/classic_white_king.png" />

### Step 3 — Translate layout to React/CSS
The app uses plain CSS files per component (no Tailwind, no styled-components).
Each screen has a matching pair:
  LobbyScreen.tsx + LobbyScreen.css
  GameBoard.tsx   + GameBoard.css
  App.tsx         + App.css

To implement a designed page:
1. Use Figma's Dev Mode / Inspect panel to read CSS values (spacing, font sizes, border radii)
   — or use Claude Code with the Figma MCP to run get_design_context on any frame
2. Edit the matching .tsx component to update the markup structure
3. Update the matching .css file with the new values
4. Drop any new asset PNGs into /frontend/public/assets/

### The fast path
If the artist hands you a designed Figma frame:
1. Give Claude Code the Figma file key and frame name
2. Ask it to implement the frame as a React component matching the design
3. It will extract layout data from Figma, write the component, and tell you which assets to export

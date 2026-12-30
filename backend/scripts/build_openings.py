"""Build the Learn page's openings from the opening book.

    python scripts/build_openings.py      # -> ../frontend/src/data/openings.json

An opening is one country's favourite first move: as White, the first move the
book plays against several opponents; as Black, its first reply. For each
opponent it is played against, the file holds the book's main line (its first
choice at every ply), the positions along it, the book's other choices and a
note on each move. Names and ideas are written by hand below; a family that
has none (after a rebuild of the book) gets a plain name.

A main line the searched book ends early goes on to LINE_PLIES half-moves with
the engine's best play. Each line also gets variations: at the book moves after the
opening's first, the engine's best alternatives (within VARIATION_MARGIN of its
top choice) are played out VARIATION_PLIES half-moves with its best play, and
noted like the main line. That is many deep searches, so it uses the Rust core when it is
built (engine-rs: cargo build --release) and takes a few minutes.
"""
import collections, json, math, os, sys, types as _t

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BACKEND, "..", "frontend", "src", "data", "openings.json")
MIN_OPPONENTS = 2
# Only teach a line against an opponent if the country still has at least this
# winning chance (as Game Review shows it) when the line ends.
MIN_END_CHANCE = 0.35
# Variations: up to VARIATIONS per line, each an alternative move no more than
# VARIATION_MARGIN pawns worse (for the side playing it) than the engine's
# choice, followed by best play for VARIATION_PLIES half-moves in all.
VARIATIONS, VARIATION_MARGIN, VARIATION_PLIES = 3, 1.0, 16
# A main line shorter than this many half-moves (where the searched book stops
# early) goes on with the engine's best play. These moves and the variations'
# are book moves too: they are written to app/data/opening_lines.json, which
# the server merges into the book.
LINE_PLIES = 16
LINES_OUT = os.path.join(BACKEND, "app", "data", "opening_lines.json")
VARIATION_DEPTH, VARIATION_NODES = 7, 500_000   # the opening book's search
os.environ.setdefault("ENGINE_CORE", "judge")

# (country, side, first move) -> (name, the standard opening it resembles or None, idea)
NAMES = {
    # Australia: pawns start on the fifth rank and walk home.
    ("AUSTRALIA", "white", "Nf3"): ("The Outback Réti", "Réti Opening",
        "Australia's pawns start far up the board and walk home, so the pieces behind them have room from move one. Nf3 is quiet and flexible: the knight guards the centre squares the pawns have left behind."),
    ("AUSTRALIA", "white", "Nc3"): ("Dunst Down Under", "Van Geet (Dunst) Opening",
        "The queen's knight jumps out first to contest e4 and d5, where the enemy pawns arrive early because Australia's own pawns are already in their faces."),
    ("AUSTRALIA", "white", "Bd3"): ("The Boomerang Bishop", None,
        "Only Australia can play a bishop on move one, since its pawns don't block the back rank. The bishop aims at h7, and any piece that captures it is poisoned."),
    ("AUSTRALIA", "black", "Bd6"): ("The Poisoned Billabong", None,
        "Black puts a bishop straight onto d6 and dares White to take it: whatever captures an Australian bishop is poisoned and has to run home or die."),
    ("AUSTRALIA", "black", "Nc6"): ("The Kangaroo Nimzowitsch", "Nimzowitsch Defence",
        "A knight hops to c6 behind the advanced pawns, ready to jump into the holes they leave as they walk back home."),
    ("AUSTRALIA", "black", "f5"): ("The Didgeridutch", "Dutch Defence",
        "As in the Dutch, the f-pawn moves first, but here it is stepping back toward home, opening a path for Black's pieces."),
    # Colombia: a standard army plus a secret El Dorado piece.
    ("COLOMBIA", "white", "Nf3"): ("The Medellín Réti", "Réti Opening",
        "A classical, quiet start that gives nothing away. The opponent can't see which piece is El Dorado, so a normal-looking opening keeps the secret."),
    ("COLOMBIA", "white", "Nc3"): ("The Smuggler's Van Geet", "Van Geet (Dunst) Opening",
        "The knight heads for the centre and clears the back rank, so any piece can start the long trip toward the secret target square."),
    ("COLOMBIA", "black", "Nc6"): ("The Coffee Nimzowitsch", "Nimzowitsch Defence",
        "Black develops the queen's knight and keeps the pawns flexible, giving away nothing about which piece is El Dorado."),
    ("COLOMBIA", "black", "Na6"): ("The Emerald Rim Knight", "Lemming Defence",
        "Against India's hard-to-capture knights, Black's knight goes to the edge to guard b4 and c5, the squares White's knights want, and clears the back rank while El Dorado stays hidden."),
    ("COLOMBIA", "black", "Nf6"): ("The Andean Alekhine", "Alekhine's Defence",
        "The king's knight comes out at once to attack the centre, and often jumps on to g4 to harass White's kingside."),
    ("COLOMBIA", "black", "e5"): ("The Cumbia Open Game", "Open Game (1…e5)",
        "A straightforward central pawn that frees the queen and the dark-squared bishop."),
    ("COLOMBIA", "black", "d6"): ("The Pirc de Bogotá", "Pirc Defence",
        "A modest pawn move that opens the light-squared bishop and keeps the position closed while El Dorado quietly travels."),
    # France: Napoléon jumps like a knight; the queen leaves after move 15.
    ("FRANCE", "white", "Nc3"): ("The Grande Armée", "Van Geet (Dunst) Opening",
        "France's queen leaves the board after move 15, so France develops fast and looks to use her early. Nc3 opens the way for quick central play."),
    ("FRANCE", "white", "Nf3"): ("The Réti à la Française", "Réti Opening",
        "A flexible knight move. Napoléon can hop like a knight, so the king is never quite as stuck behind its pawns as a normal king."),
    ("FRANCE", "black", "Nc6"): ("The Nimzo-Bonaparte", "Nimzowitsch Defence",
        "The knight comes out early and the centre pawns wait. Any White pawn that advances two squares stays open to en passant for the rest of the game."),
    ("FRANCE", "black", "d6"): ("The Pirc Bourguignon", "Pirc Defence",
        "A slow, solid setup. It keeps the queen's diagonal open, so she can do her work before she leaves at move 15."),
    # Germany: one bishop missing; knights explode when they capture.
    ("GERMANY", "white", "Nc3"): ("The Autobahn", "Van Geet (Dunst) Opening",
        "Germany's favourite first move by far. German knights explode when they capture, so every knight jump toward the enemy camp is a threat to blow up a whole cluster of pieces."),
    ("GERMANY", "black", "Nf6"): ("The Black Forest Raid", "Alekhine's Defence",
        "The knight goes to f6 and often on to g4 and h2. A capture there blows up everything around White's king."),
    ("GERMANY", "black", "Nc6"): ("The Nimzo-Wurst", "Nimzowitsch Defence",
        "The other knight leads the way. Germany is missing a bishop, so its knights do the attacking."),
    # India: no bishops (extra pawns); knights need two attackers to be captured.
    ("INDIA", "white", "Nc3"): ("The Maharaja", "Van Geet (Dunst) Opening",
        "An Indian knight can only be taken by two attackers at once, so it can leap deep into enemy territory. Nc3 heads for b5, where a lone pawn or piece can't touch it."),
    ("INDIA", "white", "Nf3"): ("The Réti Raj", "Réti Opening",
        "With no bishops, India's knights are its minor pieces. Both come out quickly, and Nf3 often goes on to g5 or e5."),
    ("INDIA", "white", "Na3"): ("The Sodium Masala", "Durkin (Sodium) Attack",
        "Na3 looks odd in normal chess, but an Indian knight is hard to capture, so it heads for b5 and c4 and sits there safely."),
    ("INDIA", "black", "Nc6"): ("The Nimzo-Bombay", "Nimzowitsch Defence",
        "Black's protected knight comes to c6 and then often jumps to d4 or b4, squares a lone defender can't challenge."),
    ("INDIA", "black", "Nf6"): ("The Indian Kings' Indian", "Indian Defence (1…Nf6)",
        "The classic Indian defence move, now played by actual India. With no bishop for a fianchetto, the knights lead the play instead."),
    ("INDIA", "black", "c5"): ("The Spice Route Sicilian", "Sicilian Defence",
        "The c-pawn strikes at the centre and opens a diagonal for the queen, which often heads to a5 to raid the queenside."),
    # Japan: six bishops that explode when they capture; pawns promote early.
    ("JAPAN", "white", "c4"): ("The Rising Sun English", "English Opening",
        "Japan has six bishops and no rooks or knights, so every pawn move opens a diagonal. c4 frees the bishops on the queenside."),
    ("JAPAN", "white", "f4"): ("The Origami Bird", "Bird's Opening",
        "The f-pawn steps aside so the bishops on the kingside can swing out. A Japanese bishop that captures explodes and clears a 3×3 square."),
    ("JAPAN", "white", "g4"): ("The Grob-zilla", "Grob Attack",
        "Wild in normal chess, but here g4 opens a long diagonal for one of Japan's many bishops at once."),
    ("JAPAN", "black", "g6"): ("The Bonsai Modern", "Modern Defence",
        "A small g-pawn step opens the long diagonal for a kingside bishop, and the f- and c-pawns follow to free the rest of Japan's bishops."),
    ("FRANCE", "white", "e4"): ("The Bastille Pawn", "King's Pawn Opening",
        "The classic king's pawn move takes the centre and frees the queen and bishop, which matters for France: the queen leaves the board after the 15th move, so she should be useful early."),
    ("UK", "white", "Nf3"): ("The Royal Réti", "Réti Opening",
        "With no queen, the UK develops a knight and keeps the centre pawns flexible, saving the long lines for the king, which moves like a queen once the board opens."),
    ("JAPAN", "black", "f5"): ("The Sakura Dutch", "Dutch Defence",
        "The f-pawn advances to clear a path for the kingside bishops, as in the Dutch."),
    ("JAPAN", "black", "c6"): ("The Caro-Kanji", "Caro-Kann Defence",
        "A calm c-pawn move that opens the queen's diagonal and gets ready to bring out the queenside bishops."),
    ("JAPAN", "black", "c5"): ("The Samurai Sicilian", "Sicilian Defence",
        "The Sicilian's c-pawn push, aimed at freeing Japan's bishops on the queenside long diagonal."),
    ("JAPAN", "black", "g5"): ("The Shogun Borg", "Borg Defence",
        "An extreme g-pawn push that opens a long diagonal for a bishop to sweep the board and often explode on b2 or a1."),
    ("JAPAN", "black", "b6"): ("The Origami Owen", "Owen's Defence",
        "As in Owen's Defence, the b-pawn moves to free a bishop on the long diagonal; Japan just has more bishops to free."),
    # Jeff: the queen moves like a rook and explodes in a 5×5 square when it captures.
    ("JEFF", "white", "Nc3"): ("The Van Jeet", "Van Geet (Dunst) Opening",
        "A sensible developing move. Jeff's queen is a nuclear bomb that destroys its own pieces too, so the army spreads out early to stay clear of the blast."),
    ("JEFF", "white", "d4"): ("The Nuclear Queen's Pawn", "Queen's Pawn Game",
        "d4 opens the d-file. Jeff's queen moves only in straight lines, so the file gives her a road up the board."),
    ("JEFF", "white", "d3"): ("The Bunker", "Mieses Opening",
        "A quiet start that keeps the queen tucked away. She is a one-shot weapon, so Jeff waits for the right moment."),
    ("JEFF", "black", "e6"): ("The French Jeff-ence", "French Defence",
        "A solid French-style pawn move that opens the bishop and keeps the queen safely home."),
    ("JEFF", "black", "c6"): ("The Caro-Jeff", "Caro-Kann Defence",
        "A calm Caro-Kann move that prepares d5 and keeps the position closed until the queen's blast can do the most damage."),
    ("JEFF", "black", "Nf6"): ("The Fallout Shelter", "Alekhine's Defence",
        "The knight develops toward the centre, away from the rook-moving queen's files."),
    # Mexico: pieces slide through their own pawns; pawns on the 4th rank form walls.
    ("MEXICO", "white", "Bf4"): ("The Piñata", None,
        "A Mexican bishop can slide straight through its own pawns, so Bf4 is legal on move one with every pawn still home."),
    ("MEXICO", "white", "Nc3"): ("The Mariachi Van Geet", "Van Geet (Dunst) Opening",
        "A familiar first move. The knight is the one piece that gains nothing from sliding through pawns, so it comes out first."),
    ("MEXICO", "white", "Rxa7"): ("The Luchador", None,
        "The rook slides through its own a-pawn and grabs a7 on move one. No other country can play this."),
    ("MEXICO", "white", "Nf3"): ("The Siesta Réti", "Réti Opening",
        "A relaxed, normal-looking start. The bishops and queen can slide through the pawns whenever they want, so there's no hurry to move a pawn."),
    ("MEXICO", "black", "Be6"): ("La Catrina", None,
        "Mexico's most common reply: the bishop slides through its own d-pawn to e6 at once, with every pawn still home."),
    # Ndongo: two queens instead of a queen and a king.
    ("NDONGO", "white", "Nc3"): ("The Nzinga Van Geet", "Van Geet (Dunst) Opening",
        "Named for Ndongo's famous queen. With two queens and no king, Ndongo develops normally and keeps both royals far apart."),
    ("NDONGO", "white", "d4"): ("The Double Queen's Pawn", "Queen's Pawn Game",
        "d4 opens lines for both queens. Losing one only turns the other into a king, so Ndongo can be bold with the first."),
    ("NDONGO", "black", "Nf6"): ("The Kwanza Indian", "Indian Defence (1…Nf6)",
        "A classical Indian start, named for the river of Ndongo. The knight guards the centre while both queens wait."),
    ("NDONGO", "black", "d5"): ("The Queens' Court", "Closed Game (1…d5)",
        "A central pawn that opens the d-file and a diagonal for the two queens."),
    ("NDONGO", "black", "e5"): ("The Matamba Open", "Open Game (1…e5)",
        "A direct central reply that frees a queen and a bishop at once."),
    # Normal: standard chess, so the real names.
    ("NORMAL", "white", "Nc3"): ("The Van Geet Opening", "Van Geet (Dunst) Opening",
        "Normal plays real chess, so this is the real thing: the knight covers e4 and d5 and keeps every option open against unusual armies."),
    ("NORMAL", "black", "Nf6"): ("The Indian Defence", "Indian Defence (1…Nf6)",
        "The most flexible reply in chess: a knight that controls the centre and waits to see what the opponent's army can do."),
    ("NORMAL", "black", "Nc6"): ("The Nimzowitsch Defence", "Nimzowitsch Defence",
        "The queen's knight first, pressing on d4 and e5."),
    ("NORMAL", "black", "c5"): ("The Sicilian Defence", "Sicilian Defence",
        "The c-pawn fights for d4 and opens the queen's diagonal toward a5."),
    ("NORMAL", "black", "d6"): ("The Pirc Defence", "Pirc Defence",
        "A modest pawn move that opens the light-squared bishop and keeps the position flexible."),
    ("NORMAL", "black", "e6"): ("The French Defence", "French Defence",
        "A solid pawn move that opens the dark-squared bishop and prepares d5."),
    # Russia: pawns can move backward; the queen comes back as a rook, bishop, knight, pawn.
    ("RUSSIA", "white", "Nc3"): ("The Matryoshka", "Van Geet (Dunst) Opening",
        "A flexible first move. Russia's queen comes back smaller each time she's captured, so Russia can afford to use her aggressively later."),
    ("RUSSIA", "white", "Nf3"): ("The Siberian Réti", "Réti Opening",
        "A quiet knight move. Russian pawns can step backward later, so there's no rush to commit them."),
    ("RUSSIA", "white", "e4"): ("The Take-Back King's Pawn", "King's Pawn Opening",
        "1.e4 is normally a commitment, but a Russian pawn can walk back home, so Russia can grab the centre at no long-term cost."),
    ("RUSSIA", "white", "d4"): ("The Kremlin Queen's Pawn", "Queen's Pawn Game",
        "A central pawn that opens the queen and bishop. If it becomes a target, it can simply retreat."),
    ("RUSSIA", "black", "Nc6"): ("The Nimzo-Tsar-witsch", "Nimzowitsch Defence",
        "The queen's knight comes out first while the pawns stay flexible; they can always walk back."),
    ("RUSSIA", "black", "Nf6"): ("The Trans-Siberian Indian", "Indian Defence (1…Nf6)",
        "The flexible knight move, often followed by a long journey toward g4 or b4."),
    ("RUSSIA", "black", "e6"): ("The Franco-Russian Alliance", "French Defence",
        "A French-style pawn move that opens the bishop and the queen's diagonal toward g5."),
    ("RUSSIA", "black", "d6"): ("The Babushka Pirc", "Pirc Defence",
        "A modest, safe pawn move. Russia can always fix a pawn's position later."),
    # Saudi Arabia: knights instead of rooks; bishops explode when they capture.
    ("SAUDI_ARABIA", "white", "Nb3"): ("The Desert Caravan", None,
        "The knight that starts in the corner, where Saudi Arabia has knights instead of rooks, jumps to b3 at once. No other country can play this."),
    ("SAUDI_ARABIA", "white", "Nc3"): ("The Falcon Van Geet", "Van Geet (Dunst) Opening",
        "With four knights, Saudi Arabia develops them early; this is the familiar one."),
    ("SAUDI_ARABIA", "white", "e4"): ("The Oasis King's Pawn", "King's Pawn Opening",
        "e4 opens a long diagonal for the light-squared bishop, which explodes when it captures."),
    ("SAUDI_ARABIA", "white", "e3"): ("The Sandstorm", "Van 't Kruijs Opening",
        "A modest pawn move that opens the dark-squared bishop toward the enemy queenside."),
    ("SAUDI_ARABIA", "black", "Nc6"): ("The Nimzo-Sheikh", "Nimzowitsch Defence",
        "The first of Black's four knights comes to c6, pressing on d4 and e5."),
    ("SAUDI_ARABIA", "black", "e6"): ("The Mirage French", "French Defence",
        "A French-style pawn move that opens the bishop for a future exploding capture."),
    ("SAUDI_ARABIA", "black", "e5"): ("The Dune Open", "Open Game (1…e5)",
        "A central pawn that opens the bishop and the queen at once."),
    # UK: no queen; the king slides like a queen; pawns also capture straight ahead.
    ("UK", "white", "Nc3"): ("God Save the Van Geet", "Van Geet (Dunst) Opening",
        "The UK's king moves like a queen, so it often walks out early. Nc3 clears the first rank for it to slide along."),
    ("UK", "black", "f6"): ("The Stiff Upper Lip", "Barnes Defence",
        "Bad in normal chess, but f6 opens a diagonal for a king that moves like a queen."),
    ("UK", "black", "Nf6"): ("The Corgi Indian", "Indian Defence (1…Nf6)",
        "The classic knight move. With no queen, the UK's minor pieces develop early to support their royal leader."),
    ("UK", "black", "Nc6"): ("The Nimzo-Windsor", "Nimzowitsch Defence",
        "The queen's knight develops first, making room for the king to slide out along the back rank."),
    # USA: tanks instead of knights and rooks; pawns capture without moving.
    ("USA", "white", "e4"): ("The Star-Spangled King's Pawn", "King's Pawn Opening",
        "e4 opens lines for the queen and bishop. An American pawn captures without leaving its square, so this pawn stays in the centre."),
    ("USA", "white", "d4"): ("The Stay-Put Queen's Pawn", "Queen's Pawn Game",
        "After d4 c5 dxc5, the d-pawn captures but stays on d4. The USA wins a pawn and keeps its centre."),
    ("USA", "white", "d3"): ("The Bald Eagle", "Mieses Opening",
        "A modest pawn move that opens the bishop. The USA's tanks are hard to capture, so it can build up slowly."),
    ("USA", "white", "e3"): ("The Route 66", "Van 't Kruijs Opening",
        "A quiet pawn move that opens the light-squared bishop and gets the queen ready to come out."),
    ("USA", "black", "e6"): ("The Freedom Fries", "French Defence",
        "The USA's most common reply: a French-style pawn move that opens the bishop and prepares ...d5."),
    ("USA", "black", "d5"): ("The Pentagon", "Closed Game (1…d5)",
        "A central pawn backed by the queen. Any capture by an American pawn leaves the pawn chain where it is."),
    ("USA", "black", "a5"): ("The Wild West Ware", "Ware Defence",
        "1...a5 is a curiosity in normal chess; here it makes room on the queenside for the tank on b8 to slide out."),
    # Vatican City: bishops instead of knights; the Pope moves one or two squares.
    ("VATICAN_CITY", "white", "c3"): ("The Holy Saragossa", "Saragossa Opening",
        "Vatican City has four bishops, and c3 opens a diagonal for the queen while the bishops have their own open lines from the start."),
    ("VATICAN_CITY", "white", "c4"): ("The Anglican English", "English Opening",
        "The English Opening, played by the Vatican. c4 opens the queen's diagonal and gives the bishops extra lines."),
    ("VATICAN_CITY", "white", "f3"): ("The Barnes Blessing", "Barnes Opening",
        "f3 makes room for the Pope, who moves two squares at a time, to walk to safety on f2 or g3."),
    ("VATICAN_CITY", "white", "Bb2"): ("The Sistine Fianchetto", "Larsen's Opening",
        "Vatican City has no b-pawn, so a bishop reaches the long diagonal on move one with no pawn move needed."),
    ("VATICAN_CITY", "black", "c6"): ("The Caro-Canon", "Caro-Kann Defence",
        "Canon law meets the Caro-Kann: a calm c-pawn move that opens the queen and supports d5."),
    ("VATICAN_CITY", "black", "c5"): ("The Sicilian Vespers", "Sicilian Defence",
        "The Sicilian's c-pawn push, named for the uprising that began at the evening bells."),
    ("VATICAN_CITY", "black", "Bg7"): ("The Holy Fianchetto", "Modern Defence",
        "Vatican City starts with no g-pawn, so the bishop drops straight onto the long diagonal on move one."),
    ("VATICAN_CITY", "black", "f6"): ("The Barnes Benediction", "Barnes Defence",
        "f6 opens a path for the Pope to walk two squares toward safety."),
    # Added with the v6 book (Germany, Japan and Russia refitted).
    ("AUSTRALIA", "black", "Be6"): ("The Coolabah Bishop", None,
        "With Australia's pawns already up the board, the light-squared bishop steps straight to e6 and then f7, guarding the king's side and daring White to take a poisoned bishop."),
    ("AUSTRALIA", "black", "Bh6"): ("The Redback Bishop", None,
        "Black's g-pawn starts far up the board, so the bishop can leap straight to h6 and eye the whole c1–h6 diagonal. Taking it costs the captor a dose of poison."),
    ("FRANCE", "white", "d4"): ("The Marche sur Paris", "Queen's Pawn Game",
        "France's queen leaves after move 15, so White opens the centre at once: d4 frees the c1 bishop and gives the queen a road out while she is still on the board."),
    ("FRANCE", "black", "Nf6"): ("The Indian Retreat from Moscow", "Indian Defence (1…Nf6)",
        "A flexible knight that guards e4 and d5 and waits to see White's plan. The queen stays home a little longer, but every tempo counts before she leaves at move 15."),
    ("FRANCE", "black", "c5"): ("The Sicilian Vespers", "Sicilian Defence",
        "As in the Sicilian, the c-pawn fights for d4 from the side. Any White pawn that jumps two squares past it stays open to French en passant for the rest of the game."),
    ("JEFF", "white", "Nf3"): ("The Geiger Counter", "Réti Opening",
        "The knights lead the way and probe the enemy kingside, while the queen, whose blast hits Jeff's own pieces too, waits for the board to open."),
    ("JEFF", "black", "d6"): ("The Pirc Reactor", "Pirc Defence",
        "A small pawn step that opens the c8 bishop and keeps the position closed, so the queen's blast stays a threat rather than a liability."),
    ("JEFF", "black", "d5"): ("The Critical Mass", "Closed Game (1…d5)",
        "Black claims the centre and opens a diagonal for the queen. Placed on d6 or e6 she aims at the kingside, where one blast can sweep away several defenders."),
    ("MEXICO", "black", "Nc6"): ("The Mariachi Nimzowitsch", "Nimzowitsch Defence",
        "The knight comes out first and the pawns wait. Mexican pieces slide through their own pawns, so Black can build the wall first and still bring the rooks and bishops out later."),
    ("NDONGO", "white", "Nf3"): ("The Kabasa Réti", "Réti Opening",
        "A calm knight move that protects the two queens' squares. Losing one queen only crowns the other, so Ndongo can let a queen join the fight early."),
    ("NDONGO", "black", "e6"): ("The Kongo French", "French Defence",
        "A solid French-style pawn that opens a diagonal for a queen and the f8 bishop, and keeps d5 covered."),
    ("NDONGO", "black", "Nc6"): ("The Royal Kraal", "Nimzowitsch Defence",
        "The queen's knight develops first and watches e5 and d4, keeping both queens' paths open behind it."),
    ("NDONGO", "black", "d6"): ("The Pirc of Kabasa", "Pirc Defence",
        "A modest pawn step that opens the c8 bishop and gives the queens room on the d-file without committing the centre."),
    ("NORMAL", "black", "d5"): ("The Classical Answer", "Queen's Pawn Defence (1…d5)",
        "Black takes the centre with a pawn, opening the queen and the light-squared bishop. Against odd first moves, plain central play is the standard reply."),
    ("SAUDI_ARABIA", "black", "d5"): ("The Oasis Centre", "Closed Game (1…d5)",
        "Black stakes out the centre and opens the bishop that explodes when it captures. With knights in the corners, the centre pawns are what hold the position together."),
    ("UK", "white", "e4"): ("The Royal Pawn", "King's Pawn Opening",
        "The UK's king glides like a queen but cannot castle, so it doesn't need a pawn shelter. e4 grabs the centre and frees the queen and the f1 bishop."),
    ("UK", "black", "d6"): ("The Pirc of Whitehall", "Pirc Defence",
        "A modest pawn move that opens the c8 bishop. The king doesn't castle, so Black keeps the centre closed until the king's long moves can help."),
    ("UK", "black", "Na6"): ("The Lemming of London", "Lemming Defence",
        "A rare knight jump to the edge, heading for c5. The king doesn't castle and can step aside with long moves, so Black can afford slow, unusual development."),
    ("USA", "black", "c6"): ("The Caro-Yankee", "Caro-Kann Defence",
        "The c-pawn prepares d5. American pawns capture without moving, so the pawn chain stays intact even after trades."),
    ("USA", "black", "e5"): ("The Liberty Open", "Open Game (1…e5)",
        "A central pawn that frees the queen and the f8 bishop. The queen can jump to h4 early and look for loose pawns on White's kingside."),
}

PIECE_NAMES = {"pawn": "pawn", "knight": "knight", "bishop": "bishop", "rook": "rook", "queen": "queen", "king": "king"}
SPECIAL_NAMES = {("USA", "rook"): "tank", ("FRANCE", "king"): "Napoléon", ("VATICAN_CITY", "king"): "Pope"}
LETTERS = {"pawn": "p", "knight": "n", "bishop": "b", "rook": "r", "queen": "q", "king": "k"}


def setup():
    sys.path.insert(0, BACKEND)
    if "app" not in sys.modules:
        pkg = _t.ModuleType("app"); pkg.__path__ = [BACKEND + "/app"]; sys.modules["app"] = pkg
    stub = _t.ModuleType("app.state"); stub.session_manager = stub.user_db = stub.coordination = None
    sys.modules["app.state"] = stub
    import logging; logging.disable(logging.CRITICAL)


def board_string(engine):
    """64 characters from a8 to h1, uppercase for White, '.' for empty."""
    out = []
    for rank in range(7, -1, -1):
        for file in range(8):
            from app.models.types import Position
            p = engine.board.get_piece(Position(file, rank))
            out.append("." if p is None else (LETTERS[p.type.value].upper() if p.color.value == "white" else LETTERS[p.type.value]))
    return "".join(out)


def piece_name(country, piece_type):
    return SPECIAL_NAMES.get((country, piece_type), PIECE_NAMES[piece_type])


def note(engine, move, piece, entry, country, before):
    """One plain sentence on what a move does."""
    from app.models.types import Country, PieceType
    name = piece_name(country, piece.type.value)
    frm, to = move.from_pos.to_notation(), move.to_pos.to_notation()
    blast = entry.get("blast")
    captured = before.get(to)
    through = ""
    if country == "MEXICO" and piece.type.value in ("bishop", "rook", "queen"):
        df = (ord(to[0]) > ord(frm[0])) - (ord(to[0]) < ord(frm[0]))
        dr = (int(to[1]) > int(frm[1])) - (int(to[1]) < int(frm[1]))
        f, r = ord(frm[0]) + df, int(frm[1]) + dr
        while (chr(f), r) != (to[0], int(to[1])):
            sq = before.get(f"{chr(f)}{r}")
            if sq and sq[1] == "pawn" and sq[0] == piece.color.value:
                through = " (Mexican pieces slide through their own pawns)"
                break
            f += df; r += dr
    if blast:
        lost = [f"the {piece_name(before[s][2], before[s][1])} on {s}" for s in sorted(blast["squares"]) if s in before and s != to]
        hit = before.get(to)
        first = f"the {piece_name(hit[2], hit[1])} on {to}" if hit else to
        rest = f", wiping out {', '.join(lost[:-1]) + ' and ' + lost[-1] if len(lost) > 1 else lost[0]}" if lost else ""
        own = " Jeff's queen destroys its own pieces in the blast too." if country == "JEFF" else ""
        return f"The {name} captures {first} and explodes{rest}. The {name} is used up in the blast, so this trade is worth it only when the blast takes more than it costs.{own}"
    if captured is not None and captured[0] != piece.color.value:
        what = piece_name(captured[2], captured[1])
        if country == "USA" and piece.type == PieceType.PAWN and engine.board.get_piece(move.from_pos) is not None:
            return f"The pawn captures the {what} on {to} without moving: American pawns stay on their square when they capture."
        if through:
            return f"The {name} slides through its own pawn and captures the {what} on {to}; Mexican pieces pass through their pawns."
        return f"The {name} captures the {what} on {to}."
    if piece.type == PieceType.PAWN:
        back = (to[1] < frm[1]) if piece.color.value == "white" else (to[1] > frm[1])
        if country == "AUSTRALIA":
            return f"The {frm[0]}-pawn steps back to {to}; Australian pawns march toward their own side."
        if back:
            return f"The pawn steps back to {to} — Russian pawns can retreat."
        return f"The {frm[0]}-pawn moves to {to}."
    if piece.type == PieceType.KING:
        df, dr = abs(ord(to[0]) - ord(frm[0])), abs(int(to[1]) - int(frm[1]))
        if country == "FRANCE" and {df, dr} == {1, 2}:
            return f"Napoléon jumps like a knight to {to}."
        if country == "UK" and max(df, dr) > 1:
            return f"The king slides to {to}; the UK's king moves like a queen."
        return f"The {name} steps to {to}."
    if through:
        return f"The {name} slides through its own pawn to {to}; Mexican pieces pass through their pawns."
    home = "1" if piece.color.value == "white" else "8"
    if frm[1] == home and piece.type.value in ("knight", "bishop"):
        return f"Develops the {name} to {to}."
    return f"The {name} goes to {to}."


def _new_game(white, black):
    from app.models.engine import GameEngine
    from app.models.types import Country
    return GameEngine(Country(white), Country(black), initial_time_seconds=10**7)


def _move(uci):
    from app.models.types import Move, Position, PieceType
    return Move(Position.from_notation(uci[:2]), Position.from_notation(uci[2:4]),
                promotion_to=PieceType(uci[4:]) if len(uci) > 4 else None)


def _play_ply(engine, white, black, uci, score, alts):
    """Make one move and describe it: the ply as the Learn page shows it."""
    from app.models.engine import GameEngine
    from app.models.types import Color
    mover = engine.current_player.value
    country = white if mover == "white" else black
    before = {p.position.to_notation(): (p.color.value, p.type.value, white if p.color.value == "white" else black)
              for color in (Color.WHITE, Color.BLACK) for p in engine.board.get_all_pieces(color)}
    move = _move(uci)
    piece = engine.board.get_piece(move.from_pos)
    snapshot = GameEngine.from_persistence_dict(engine.to_persistence_dict())
    if not engine.make_move(move):
        raise RuntimeError(f"illegal {uci} in {white}|{black}")
    entry = engine.move_log[-1]
    return {"san": entry["notation"], "uci": uci, "eval": score, "board": board_string(engine),
            "note": " ".join([note(engine, move, piece, entry, country, before)] + opening_notes.reasons(
                snapshot, engine, move, lambda p: piece_name(white if p.color == Color.WHITE else black, p.type.value))),
            "alts": alts, "blast": bool(entry.get("blast"))}


def play_line(white, black, line, book_pairing):
    engine = _new_game(white, black)
    plies, key = [], ""
    start = board_string(engine)
    for uci in line:
        choices = book_pairing.get(key, [])
        score = next(c[1] for c in choices if c[0] == uci)
        plies.append(_play_ply(engine, white, black, uci, score, [c[0] for c in choices if c[0] != uci]))
        key = (key + " " + uci).strip()
        if engine.game_over:
            break
    return start, plies


def _search(engine, lines):
    from app.services import analysis_engine as ae
    result = ae.analyze_position(engine, VARIATION_DEPTH, 120, multipv=lines, max_nodes=VARIATION_NODES, judge=True)
    return [(_uci(l["move"]), l["score_pawns"]) for l in result.get("top_lines") or []]


def _uci(payload):
    promo = payload.get("promotion")
    return payload["from"] + payload["to"] + (promo if promo else "")


def variations(white, black, line, book_plies):
    """The engine's best alternatives at the book moves of a line, each played out."""
    candidates = []
    for index in range(1, min(book_plies, len(line))):
        engine = _new_game(white, black)
        for uci in line[:index]:
            engine.make_move(_move(uci))
        if engine.game_over:
            break
        sign = 1 if engine.current_player.value == "white" else -1
        top = _search(engine, 4)
        best = max((score * sign for _, score in top), default=None)
        for uci, score in top:
            if uci != line[index] and best - score * sign <= VARIATION_MARGIN:
                candidates.append((best - score * sign, index, uci, score))
    chosen, used = [], set()
    for gap, index, uci, score in sorted(candidates):   # closest to the best first, one per move
        if index not in used and len(chosen) < VARIATIONS:
            chosen.append((index, uci, score)); used.add(index)
    out = []
    for index, uci, score in sorted(chosen):
        engine = _new_game(white, black)
        for u in line[:index]:
            engine.make_move(_move(u))
        plies = [_play_ply(engine, white, black, uci, score, [])]
        while len(plies) < VARIATION_PLIES and not engine.game_over:
            top = _search(engine, 1)
            if not top:
                break
            plies.append(_play_ply(engine, white, black, top[0][0], top[0][1], []))
        out.append({"at": index, "plies": plies})
    return out


def extend(white, black, line):
    """The engine's best play after a book line, up to LINE_PLIES half-moves in all."""
    engine = _new_game(white, black)
    for uci in line:
        engine.make_move(_move(uci))
    plies = []
    while len(line) + len(plies) < LINE_PLIES and not engine.game_over:
        top = _search(engine, 1)
        if not top:
            break
        plies.append(_play_ply(engine, white, black, top[0][0], top[0][1], []))
    return plies


def _worker_setup():
    setup()
    global opening_notes
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import opening_notes


def _pairing_extension(task):
    pairing, line = task
    _worker_setup()
    white, black = pairing.split("|")
    return pairing, extend(white, black, line)


def _pairing_variations(task):
    pairing, line, book_plies = task
    _worker_setup()
    white, black = pairing.split("|")
    return pairing, variations(white, black, line, book_plies)


def san_of(white, black, line, uci):
    from app.models.engine import GameEngine
    from app.models.types import Country, Move, Position, PieceType
    engine = GameEngine(Country(white), Country(black), initial_time_seconds=10**7)
    for u in line + [uci]:
        engine.make_move(Move(Position.from_notation(u[:2]), Position.from_notation(u[2:4]),
                              promotion_to=PieceType(u[4:]) if len(u) > 4 else None))
    return engine.move_log[-1]["notation"]


def end_chance(game, side):
    """The country's winning chance at the end of the line, as Game Review shows it."""
    white = 0.5 + 0.5 * math.tanh(game["plies"][-1]["eval"] / 12.5)
    return white if side == "white" else 1 - white


def main():
    setup()
    global opening_notes
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import opening_notes
    book = json.load(open(os.path.join(BACKEND, "app", "data", "opening_book.json")))["book"]
    families = collections.defaultdict(list)
    games_by_pairing = {}
    lines = {}
    for pairing, positions in book.items():
        white, black = pairing.split("|")
        line, key = [], ""
        while positions.get(key):
            uci = positions[key][0][0]
            line.append(uci)
            key = (key + " " + uci).strip()
        if not line:
            continue
        start, plies = play_line(white, black, line, positions)
        for p_index, ply in enumerate(plies):
            ply["alts"] = [san_of(white, black, line[:p_index], u) for u in ply["alts"]]
        game = {"white": white, "black": black, "start": start, "startEval": positions[""][0][1], "plies": plies}
        games_by_pairing[pairing] = game
        lines[pairing] = line
        families[(white, "white", plies[0]["san"])].append(game)
        if len(plies) > 1:
            families[(black, "black", plies[1]["san"])].append(game)
    from app.services import engine_core
    if engine_core.wanted(True) and engine_core.binary() is None:
        print("the Rust core is not built: the extra moves will be searched in Python (hours)")
    import multiprocessing as mp
    book_plies = {k: len(lines[k]) for k in lines}
    with mp.get_context("spawn").Pool(max(1, (os.cpu_count() or 2) - 1)) as pool:
        for pairing, extra in pool.imap_unordered(_pairing_extension, sorted(lines.items())):
            games_by_pairing[pairing]["plies"] += extra
            lines[pairing] = lines[pairing] + [p["uci"] for p in extra]
    print("extended", len(lines), "lines", flush=True)
    openings = []
    for (country, side, first), games in families.items():
        if len(games) < MIN_OPPONENTS:
            continue
        name, resembles, idea = NAMES.get((country, side, first), (None, None, None))
        if name is None:
            print("unnamed:", country, side, first)
        games = [g for g in games if end_chance(g, side) >= MIN_END_CHANCE]
        if not games:
            print("dropped (no opponent where it ends well):", country, side, first)
            continue
        # Lead with the opponent the line works best against.
        games.sort(key=lambda g: -end_chance(g, side))
        openings.append({"id": f"{country}-{side}-{first}".lower().replace("+", ""), "country": country, "side": side,
                         "first": first, "name": name or f"{country.title()} {first}", "resembles": resembles,
                         "idea": idea or "", "games": [f"{g['white']}|{g['black']}" for g in games]})
    openings.sort(key=lambda o: (o["country"], o["side"] != "white", -len(o["games"])))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    used = {k for o in openings for k in o["games"]}
    games = {k: g for k, g in games_by_pairing.items() if k in used}
    with mp.get_context("spawn").Pool(max(1, (os.cpu_count() or 2) - 1)) as pool:
        for done, (pairing, found) in enumerate(pool.imap_unordered(
                _pairing_variations, [(k, lines[k], book_plies[k]) for k in sorted(games)]), 1):
            games[pairing]["variations"] = found
            print(f"variations {done}/{len(games)} {pairing}: {len(found)}", flush=True)
    json.dump({"openings": openings, "games": games}, open(OUT, "w"), separators=(",", ":"), ensure_ascii=False)
    # Every position on a taught line, main line or variation, joins the book.
    added = {}
    for pairing, game in sorted(games_by_pairing.items()):
        positions = added.setdefault(pairing, {})
        def put(prefix, plies):
            key = " ".join(prefix)
            for ply in plies:
                if ply["uci"] not in [m[0] for m in book.get(pairing, {}).get(key, [])]:
                    moves = positions.setdefault(key, [])
                    if all(m[0] != ply["uci"] for m in moves):
                        moves.append([ply["uci"], ply["eval"]])
                key = (key + " " + ply["uci"]).strip()
        put([], game["plies"])
        for v in game.get("variations", []):
            put([p["uci"] for p in game["plies"][:v["at"]]], v["plies"])
    added = {k: v for k, v in added.items() if v}
    meta = {"source": "scripts/build_openings.py", "line_plies": LINE_PLIES,
            "variation_plies": VARIATION_PLIES, "positions": sum(len(v) for v in added.values())}
    json.dump({"meta": meta, "book": added}, open(LINES_OUT, "w"), separators=(",", ":"))
    print("book positions added:", meta["positions"])
    print(len(openings), "openings,", os.path.getsize(OUT) // 1024, "KB")


if __name__ == "__main__":
    main()

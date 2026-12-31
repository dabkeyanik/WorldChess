"""Why a move is good: plain-language reasons read off the position before and after it.

Used by build_openings.py for the Learn page. Every reason is computed from the
board with the country's own rules (the engine's legal moves), so a note never
claims an attack or a defence the rules don't allow.
"""
from app.models.types import Color, PieceType, Position

VALUE = {PieceType.PAWN: 1, PieceType.KNIGHT: 3, PieceType.BISHOP: 3, PieceType.ROOK: 5, PieceType.QUEEN: 9, PieceType.KING: 0}
CENTRE = {"d4", "e4", "d5", "e5"}
SIDE = {Color.WHITE: "White", Color.BLACK: "Black"}


def _rules(engine, color):
    return engine.white_rules if color == Color.WHITE else engine.black_rules


def _country(engine, color):
    return engine.white_country.value if color == Color.WHITE else engine.black_country.value


def _enemy(color):
    return Color.BLACK if color == Color.WHITE else Color.WHITE


def _sq(pos):
    return pos.to_notation()


def _moves(engine, piece):
    return [m for m in engine.get_effective_legal_moves(piece) if not m.is_castle]


def _pawn_dir(engine, piece):
    forward = 1 if piece.color == Color.WHITE else -1
    return -forward if _country(engine, piece.color) == "AUSTRALIA" else forward


def controls(engine, piece):
    """Squares this piece attacks (empty or enemy-held)."""
    if piece.type == PieceType.PAWN:
        d, out = _pawn_dir(engine, piece), set()
        files = [-1, 1] + ([0] if _country(engine, piece.color) == "UK" else [])
        for df in files:
            pos = Position(piece.position.file + df, piece.position.rank + d)
            if engine.board.is_valid_position(pos):
                out.add(_sq(pos))
        return out
    return {_sq(m.to_pos) for m in _moves(engine, piece)}


def captures(engine, piece):
    """Enemy pieces this piece can legally capture right now."""
    out = []
    for m in _moves(engine, piece):
        target = engine.board.get_piece(m.to_pos)
        if target is not None and target.color != piece.color:
            out.append(target)
    return out


def is_defended(engine, target):
    """Whether one of the target's own pieces could recapture on its square."""
    from app.models.types import Piece
    square = target.position
    engine.board.board[square.rank][square.file] = Piece(PieceType.PAWN, _enemy(target.color), square, True)
    try:
        return any(any(m.to_pos == square for m in _moves(engine, p))
                   for p in engine.board.get_all_pieces(target.color) if p.position != square)
    finally:
        engine.board.board[square.rank][square.file] = target


def royals(engine, color):
    found = []
    royal = _rules(engine, color).find_royal_piece(engine.board)
    if royal is not None:
        found.append(royal)
    if _country(engine, color) == "NDONGO":
        found += [p for p in engine.board.get_all_pieces(color) if p.type == PieceType.QUEEN and p not in found]
    return found


def attacked_pieces(engine, color):
    """Pieces of ``color`` that the other side can capture now, with whether each is defended."""
    hit = {}
    for attacker in engine.board.get_all_pieces(_enemy(color)):
        for target in captures(engine, attacker):
            hit[_sq(target.position)] = target
    return hit


def _join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def reasons(before, after, move, name_of):
    """Up to three short sentences on why the move was played, best first."""
    frm, to = _sq(move.from_pos), _sq(move.to_pos)
    piece = after.board.get_piece(move.to_pos)
    if piece is None:          # it exploded
        return []
    me, them = piece.color, _enemy(piece.color)
    them_name = SIDE[them]
    said = []

    # 1. A threat to the royal piece: there is no check, so it must be answered.
    targets = captures(after, piece)
    royal_hits = [t for t in targets if t in royals(after, them)]
    if royal_hits:
        r = royal_hits[0]
        stake = "a queen" if _country(after, them) == "NDONGO" else "the game"
        said.append(f"It attacks the {name_of(r)} on {_sq(r.position)}. There is no check in this game, "
                    f"so {them_name} must deal with it at once or lose {stake}.")

    # 2. Getting a piece out of danger.
    was_hit = attacked_pieces(before, me)
    if frm in was_hit and to not in attacked_pieces(after, me) and piece.type != PieceType.PAWN:
        hunters = [p for p in before.board.get_all_pieces(them) if any(_sq(t.position) == frm for t in captures(before, p))]
        by = f" by the {name_of(hunters[0])} on {_sq(hunters[0].position)}" if hunters else ""
        said.append(f"It takes the {name_of(piece)} away from the attack{by}.")

    # 3. Attacking enemy pieces: undefended ones first, then valuable ones.
    others = [t for t in targets if t not in royal_hits]
    loose = [t for t in others if not is_defended(after, t) and VALUE[t.type] >= 1]
    big = [t for t in others if t not in loose and VALUE[t.type] > VALUE[piece.type]]
    if loose:
        t = max(loose, key=lambda p: VALUE[p.type])
        said.append(f"It attacks the undefended {name_of(t)} on {_sq(t.position)}.")
    elif big:
        t = max(big, key=lambda p: VALUE[p.type])
        said.append(f"It attacks the {name_of(t)} on {_sq(t.position)}, a more valuable piece.")

    # 4. Defending a piece that was hanging.
    now_hit = attacked_pieces(after, me)
    saved = [p for sq, p in was_hit.items() if sq != frm and sq in now_hit and not is_defended(before, p) and is_defended(after, p)]
    blocked = [p for sq, p in was_hit.items() if sq != frm and sq not in now_hit and after.board.get_piece(p.position) is p]
    if saved:
        p = max(saved, key=lambda q: VALUE[q.type])
        said.append(f"It defends the {name_of(p)} on {_sq(p.position)}, which was hanging.")
    elif blocked:
        p = max(blocked, key=lambda q: VALUE[q.type])
        said.append(f"It shields the {name_of(p)} on {_sq(p.position)} from attack.")

    # 5. Opening lines for the pieces behind it.
    gains = []
    for p in after.board.get_all_pieces(me):
        if p is piece or p.type == PieceType.PAWN or (p.type == PieceType.KING and _country(after, me) != "UK"):
            continue
        old = before.board.get_piece(p.position)
        if old is None or old.type != p.type:
            continue
        gain = len(_moves(after, p)) - len(_moves(before, old))
        if gain >= 2:
            gains.append((gain, p))
    if gains:
        gain, p = max(gains, key=lambda g: g[0])
        line = "diagonal" if p.type == PieceType.BISHOP else "lines"
        said.append(f"It opens the {line} for the {name_of(p)} on {_sq(p.position)}, which gains {gain} squares.")

    # 6. Discovered attacks by other pieces.
    if not royal_hits:
        for p in after.board.get_all_pieces(me):
            if p is piece:
                continue
            old = before.board.get_piece(p.position)
            if old is None or old.type != p.type:
                continue
            new = {_sq(t.position) for t in captures(after, p)} - {_sq(t.position) for t in captures(before, old)}
            hits = [after.board.get_piece(Position.from_notation(s)) for s in new]
            royal_new = [t for t in hits if t in royals(after, them)]
            if royal_new:
                said.append(f"It uncovers an attack by the {name_of(p)} on the {name_of(royal_new[0])} on {_sq(royal_new[0].position)}.")
                break

    # 7. Centre and squares next to the enemy king.
    covered = controls(after, piece)
    if piece.type == PieceType.PAWN and to in CENTRE:
        said.append(f"The pawn stakes a claim to the centre and covers {_join(sorted(covered))}.")
    else:
        centre = sorted(covered & CENTRE)
        if len(centre) >= 2 or (centre and piece.type in (PieceType.KNIGHT, PieceType.BISHOP)):
            said.append(f"From {to} it controls the central square{'s' if len(centre) > 1 else ''} {_join(centre)}.")
    for royal in royals(after, them):
        around = set()
        for df in (-1, 0, 1):
            for dr in (-1, 0, 1):
                pos = Position(royal.position.file + df, royal.position.rank + dr)
                if (df or dr) and after.board.is_valid_position(pos):
                    around.add(_sq(pos))
        near = sorted(covered & around)
        if near and not royal_hits:
            said.append(f"It eyes {_join(near)}, right next to {them_name}'s {name_of(royal)}.")
            break

    # 8. An outpost: an advanced minor piece no enemy pawn can attack.
    advanced = (piece.position.rank >= 3) if me == Color.WHITE else (piece.position.rank <= 4)
    if piece.type in (PieceType.KNIGHT, PieceType.BISHOP) and advanced:
        pawn_hits = any(to in controls(after, p) for p in after.board.get_all_pieces(them) if p.type == PieceType.PAWN)
        if not pawn_hits:
            said.append(f"No {them_name} pawn attacks {to}, so the {name_of(piece)} sits there safely.")

    # 9. Long diagonals and space.
    if piece.type == PieceType.BISHOP and (piece.position.file == piece.position.rank or piece.position.file + piece.position.rank == 7):
        if len(_moves(after, piece)) >= 5:
            said.append("It sits on a long diagonal that cuts across the whole board.")
    if piece.type == PieceType.PAWN and to not in CENTRE:
        rank = piece.position.rank + 1 if me == Color.WHITE else 8 - piece.position.rank
        if rank >= 4 and _country(after, me) != "AUSTRALIA":
            said.append("It gains space on that side of the board.")

    # Nothing sharper to say: how much more the piece can do from its new square.
    if not said:
        if piece.type == PieceType.PAWN:
            if covered:
                said.append(f"It now covers {_join(sorted(covered))}.")
        else:
            old = before.board.get_piece(move.from_pos)
            was, now = len(_moves(before, old)), len(_moves(after, piece))
            if now > was:
                said.append(f"The {name_of(piece)} now reaches {now} squares, up from {was}.")

    seen, out = set(), []
    for s in said:
        if s not in seen:
            seen.add(s); out.append(s)
    return out[:3]


# ---- Game Review ---------------------------------------------------------------------
# The Learn notes above, plus reasons that matter in real games: development, castling,
# rooks on open files and passed pawns. Each is read off the board with the country's
# own rules, as above.

_SPECIAL_NAMES = {("USA", PieceType.ROOK): "tank", ("FRANCE", PieceType.KING): "Napoléon",
                  ("VATICAN_CITY", PieceType.KING): "Pope"}


def piece_name(engine, piece):
    """What the piece's country calls it: "tank", "Napoléon", "Pope", else its type."""
    return _SPECIAL_NAMES.get((_country(engine, piece.color), piece.type), piece.type.value)


def _home_rank(color):
    return 0 if color == Color.WHITE else 7


def _is_passed(engine, pawn):
    """No enemy pawn ahead of it on its own or a neighbouring file can stop it."""
    d = _pawn_dir(engine, pawn)
    f, r = pawn.position.file, pawn.position.rank
    for p in engine.board.get_all_pieces(_enemy(pawn.color)):
        if p.type == PieceType.PAWN and abs(p.position.file - f) <= 1 and (p.position.rank - r) * d > 0:
            return False
    return True


def game_reasons(before, after, move, name_of=None):
    """Up to three sentences on what a move does positionally, for Game Review."""
    name_of = name_of or (lambda p: piece_name(after, p))
    mover = before.board.get_piece(move.from_pos)
    if mover is None:
        return []
    me = mover.color
    extra = []
    if getattr(move, "is_castle", False) or (mover.type == PieceType.KING and abs(move.to_pos.file - move.from_pos.file) == 2):
        extra.append("Castling tucks your king away behind its pawns and brings a rook toward the centre.")
    elif (mover.type in (PieceType.KNIGHT, PieceType.BISHOP) and not mover.has_moved
          and move.from_pos.rank == _home_rank(me) and len(before.move_history) < 30):
        home = [p for p in after.board.get_all_pieces(me)
                if p.type in (PieceType.KNIGHT, PieceType.BISHOP) and not p.has_moved and p.position.rank == _home_rank(me)]
        sentence = f"It develops the {name_of(mover)}, bringing another piece into the game."
        if len(home) == 1:
            sentence += f" Only the {name_of(home[0])} on {_sq(home[0].position)} is still at home."
        elif not home:
            sentence += " All your knights and bishops are now out."
        extra.append(sentence)
    piece = after.board.get_piece(move.to_pos)
    if piece is not None and piece.type == PieceType.ROOK and move.from_pos.file != move.to_pos.file:
        file = move.to_pos.file
        pawns = [p for c in (Color.WHITE, Color.BLACK) for p in after.board.get_all_pieces(c)
                 if p.type == PieceType.PAWN and p.position.file == file]
        letter = "abcdefgh"[file]
        if not pawns:
            extra.append(f"The {name_of(piece)} moves to the open {letter}-file, where no pawns block it.")
        elif not any(p.color == me for p in pawns):
            extra.append(f"The {name_of(piece)} moves to the half-open {letter}-file, where none of your pawns block it.")
    if (piece is not None and piece.type == PieceType.PAWN and _country(after, me) != "MEXICO"
            and _is_passed(after, piece)):
        old = before.board.get_piece(move.from_pos)
        if not _is_passed(before, old) or before.board.get_piece(move.to_pos) is not None:
            extra.append("It is now a passed pawn: no enemy pawn can stop it on its way to promote.")
    base = reasons(before, after, move, name_of)
    # `reasons` falls back to the piece's reach when it has nothing sharper to say.
    if extra and len(base) == 1 and (base[0].startswith("It now covers ") or " now reaches " in base[0]):
        base = []
    out = []
    for s in extra[:1] + base + extra[1:]:
        if s not in out:
            out.append(s)
    return out[:3]


def notes_at_ply(engine, ply):
    """`game_reasons` for move ``ply`` (1-based) of a finished game."""
    from .analysis_engine import position_at_ply
    if ply < 1 or ply > len(engine.move_history):
        raise ValueError("Move index is outside this game")
    before, after = position_at_ply(engine, ply - 1), position_at_ply(engine, ply)
    move = engine.move_history[ply - 1][0]
    if before.board.get_piece(move.from_pos) is None:
        return []
    return game_reasons(before, after, move)

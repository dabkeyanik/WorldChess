"""The Rust search core (``engine-rs``), run as a helper process.

``analysis_engine.analyze_position`` hands a search to the Rust core when the
``ENGINE_CORE`` setting asks for it, and otherwise searches in Python as before:

- ``python`` (the default): every search in Python.
- ``judge``: Game Review, Position Studio and the evaluation bar (the "judge"
  profile) use the Rust core; bots still search in Python.
- ``all``: bots too.

The Rust core is the search engine. It shares the Python rules and evaluation
exactly (engine-rs/tools/compare.py checks moves, rule state and evaluations in
CI), but search improvements are made in Rust only: the Python search is a
fallback for when the core can't run, and may choose or score differently. It runs as a separate
program the server talks to over a pipe, one line per request, so it works the
same under CPython and the bot worker's PyPy, and a crash in it cannot take the
server down: any failure falls back to the Python search.

Only the standard library is used here, so the bot worker can import it.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import List, Optional

from ..models.engine import GameEngine
from ..models.types import Color, Country, Move, PieceType, Position

log = logging.getLogger(__name__)

MODES = ("python", "judge", "all")
ENGINE_NAME = "WorldChess Reversible Analysis (Rust core)"
# After a failure the Python search is used for this long before trying again.
RETRY_SECONDS = 60.0

_KINDS = [PieceType.PAWN, PieceType.KNIGHT, PieceType.BISHOP, PieceType.ROOK, PieceType.QUEEN, PieceType.KING]
_LETTER = {"pawn": "p", "knight": "n", "bishop": "b", "rook": "r", "queen": "q", "king": "k"}


def mode() -> str:
    value = os.environ.get("ENGINE_CORE", "python").strip().lower()
    return value if value in MODES else "python"


def wanted(judge: bool) -> bool:
    """Whether a search with this profile should go to the Rust core."""
    current = mode()
    return current == "all" or (current == "judge" and judge)


def binary() -> Optional[str]:
    """The Rust core's program: ``ENGINE_CORE_BIN``, else the image's or a local build."""
    explicit = os.environ.get("ENGINE_CORE_BIN")
    root = Path(__file__).resolve().parents[3]
    candidates = [explicit] if explicit else [
        "/app/engine-rs/worldchess-core",
        str(root / "engine-rs" / "target" / "release" / "worldchess-core"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# ---- the text form the core reads (engine-rs Position::parse) -----------------------

def _square(pos: Position) -> str:
    return str(pos.rank * 8 + pos.file)


def _on_board(engine: GameEngine, piece) -> bool:
    return piece is not None and engine.board.get_piece(piece.position) is piece


def _rule_state(engine: GameEngine, rules) -> str:
    flag = lambda value: "1" if value else "0"
    boss = getattr(rules, "cartel_boss", None)
    boss_text = "-" if boss is None else _square(boss.position) if _on_board(engine, boss) else "x" + _square(boss.position)
    target = getattr(rules, "target_square", None)
    poison = [f"{_square(entry['piece'].position)}:{entry['expiry']}:{entry['cure_rank']}:{flag(entry.get('left_home', True))}"
              for entry in getattr(rules, "poisoned", []) if _on_board(engine, entry["piece"])]
    return ",".join([
        str(getattr(rules, "move_count", 0)), str(getattr(rules, "queen_killed_at_move", 15)),
        flag(getattr(rules, "queen_removed", False)), str(getattr(rules, "_nesting_index", 0)),
        flag(getattr(rules, "_nesting_started", False)), str(getattr(rules, "_bishop_count", 2)),
        str(getattr(rules, "half_move_clock", 0)), boss_text,
        flag(getattr(rules, "cartel_boss_dead", False)), flag(getattr(rules, "cartel_boss_selected", False)),
        _square(target) if target is not None else "-", ";".join(poison) or "-",
    ])


def encode(engine: GameEngine) -> str:
    """A position, with both sides' rule state, in the core's text form."""
    pieces, moved, dolls = [], [], []
    for square in range(64):
        piece = engine.board.board[square >> 3][square & 7]
        if piece is None:
            pieces.append("."); moved.append("0"); dolls.append("0")
            continue
        letter = _LETTER[piece.type.value]
        pieces.append(letter.upper() if piece.color == Color.WHITE else letter)
        moved.append("1" if piece.has_moved else "0")
        dolls.append("1" if piece.id == "nesting_doll" else "0")
    ep = engine.board.en_passant_target
    return "|".join(["".join(pieces), "".join(moved), "".join(dolls), engine.current_player.value[0],
                     str(ep.rank * 8 + ep.file) if ep else "-", engine.white_country.value,
                     engine.black_country.value, _rule_state(engine, engine.white_rules),
                     _rule_state(engine, engine.black_rules)])


def search_view(engine: GameEngine) -> GameEngine:
    """The position as Python's search sees it: ``SearchPosition`` starts from a saved and
    reloaded copy of the game, and the core must start from the same state. (They can
    differ: a Colombian boss that has just left the board is restored from its square.)"""
    return GameEngine.from_persistence_dict(engine.to_persistence_dict())


def profile_spec(profile) -> str:
    """An evaluation profile's values as the core reads them (its ``profile`` command)."""
    from .analysis_engine import MATERIAL
    return ";".join(
        f"{country.value}:{','.join(str(profile.values.get(country, {}).get(kind, MATERIAL[kind])) for kind in _KINDS)}:"
        f"{profile.bonus.get(country, 0)}" for country in Country) + (
        ";TERMS:" + ",".join(str(profile.terms[k]) for k in ("royal_mobility", "royal_danger", "threat", "threat_to_move"))
        if profile.terms else "")


# ---- the helper process ---------------------------------------------------------------

class CoreError(Exception):
    pass


class _Helper:
    """One Rust core process, shared by this process's searches one at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._failed_at = 0.0

    def _start(self) -> subprocess.Popen:
        program = binary()
        if program is None:
            raise CoreError("the Rust core program was not found")
        proc = subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1)
        from .analysis_engine import JUDGE, PLAY
        for name, profile in (("play", PLAY), ("judge", JUDGE)):
            proc.stdin.write(f"profile {name} {profile_spec(profile)}\n")
        proc.stdin.flush()
        for _ in range(2):
            if proc.stdout.readline().strip() != "ok":
                proc.kill()
                raise CoreError("the Rust core refused the evaluation profiles")
        return proc

    def request(self, history: List[str], command: str) -> str:
        with self._lock:
            if self._proc is None:
                if time.monotonic() - self._failed_at < RETRY_SECONDS:
                    raise CoreError("waiting before restarting the Rust core")
                try:
                    self._proc = self._start()
                except (OSError, CoreError) as exc:
                    self._failed_at = time.monotonic()
                    raise CoreError(str(exc)) from exc
            try:
                self._proc.stdin.write(f"history {len(history)}\n")
                for key in history:
                    self._proc.stdin.write(key + "\n")
                self._proc.stdin.write(command + "\n")
                self._proc.stdin.flush()
                if self._proc.stdout.readline().strip() != "ok":
                    raise CoreError("the Rust core did not take the game history")
                reply = self._proc.stdout.readline()
                if not reply or reply.startswith("error") or reply.startswith("?"):
                    raise CoreError(f"the Rust core answered {reply.strip()!r}")
                return reply
            except (OSError, ValueError, CoreError) as exc:
                self._stop()
                self._failed_at = time.monotonic()
                raise CoreError(str(exc)) from exc

    def _stop(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
            except OSError:
                pass
        self._proc = None


_HELPER = _Helper()


def _move(uci: str) -> Move:
    return Move(Position.from_notation(uci[:2]), Position.from_notation(uci[2:4]))


def analyze(engine: GameEngine, max_depth: int, time_limit: float, multipv: int, exact_roots: bool,
            max_nodes: Optional[int], judge: bool, table: str = "fixed") -> Optional[dict]:
    """``analyze_position`` on the Rust core, or None if the core is unavailable.

    ``table`` is ``fixed`` (the core's lasting slot table, as Python's) or ``exact`` (a
    fresh table keyed by the whole position, for comparing with Python).
    """
    from . import analysis_engine as ae
    started = time.monotonic()
    requested = max(1, min(max_depth, ae.MAX_DEPTH))
    line_count = max(1, min(multipv, 5))
    budget_ms = max(.15, min(time_limit, 15.0)) * 1000
    command = (f"analyze {'judge' if judge else 'play'} {requested} {line_count} {int(exact_roots)} "
               f"{max_nodes or '-'} {table} {encode(search_view(engine))} {budget_ms:.0f}")
    try:
        reply = _HELPER.request(list(getattr(engine, "position_counts", {}) or ()), command)
    except CoreError as exc:
        log.warning("Rust core unavailable, searching in Python: %s", exc)
        return None
    tokens = reply.split()
    fields = dict(zip(tokens[0::2], tokens[1::2]))
    top = []
    for item in ([] if fields["lines"] == "-" else fields["lines"].split(";")):
        score, moves = item.split(":", 1)
        top.append((int(score), [_move(uci) for uci in moves.split(",")]))
    completed_depth = int(fields["depth"])
    lines = [{"score_pawns": ae._present(score), "move": ae._payload(line[0]),
              "principal_variation": ae._annotate(engine, line)} for score, line in top]
    score = int(fields["score"])
    root_scores = {} if fields["roots"] == "-" else {
        uci: int(value) for uci, value in (item.split(":") for item in fields["roots"].split(","))}
    nodes = int(fields["nodes"])
    elapsed = max(1, round((time.monotonic() - started) * 1000))
    return {
        "score": score, "score_pawns": ae._present(score),
        "forced_result": "white" if score >= ae.MATE_BOUND else "black" if score <= -ae.MATE_BOUND else None,
        "best_move": lines[0]["move"] if lines else None,
        "principal_variation": lines[0]["principal_variation"] if lines else [],
        "top_lines": lines, "depth": completed_depth, "requested_depth": requested,
        "root_scores": root_scores,
        "completed_depth": completed_depth, "selective_depth": int(fields["sel"]),
        "nodes": nodes, "qnodes": int(fields["qnodes"]),
        "nodes_per_second": round(nodes / (elapsed / 1000)),
        "elapsed_ms": elapsed, "transposition_hits": int(fields["hits"]),
        "transposition_cutoffs": int(fields["cutoffs"]), "hash_bits": 128,
        "cache_hit": False, "engine_clones": 0,
        "all_root_moves_completed": completed_depth > 0,
        "fallback_used": completed_depth == 0,
        "preliminary": completed_depth < requested,
        "side_to_move": engine.current_player.value,
        "engine": ENGINE_NAME,
        "search_version": ae.SEARCH_VERSION, "evaluation_version": ae.EVALUATION_VERSION,
    }


def self_test() -> dict:
    """One search on the Rust core (for checking an image); raises if it fails."""
    engine = GameEngine(Country.NORMAL, Country.GERMANY)
    result = analyze(engine, 4, 5.0, 2, False, 20_000, judge=True)
    if result is None:
        raise RuntimeError("the Rust core did not answer")
    if result["completed_depth"] != 4 or not result["best_move"]:
        raise RuntimeError(f"unexpected result: {result}")
    return {"engine": result["engine"], "depth": result["completed_depth"], "best_move": result["best_move"],
            "nodes": result["nodes"], "ms": result["elapsed_ms"], "program": binary()}


# ---- Game Review in the browser --------------------------------------------------------

def review_plan(engine: GameEngine) -> dict:
    """What the browser's copy of the core needs to review a game (no searching here).

    Every position of the game in the core's text form, with the changes to its
    repetition history; and per move what needs the Python rules: whether it is a
    book move, a recapture, or a move of a piece that was under attack. The core's
    ``reviewconfig`` and ``grade`` commands do the rest (engine-rs/src/review.rs), with
    the same settings and grading as ``analysis_engine.grade_move``.
    """
    from . import analysis_engine as ae, opening_book
    from ..models.types import PieceType
    replay = engine.fresh_replay()
    keys: set = set()
    positions, plies = [], []

    def snapshot() -> dict:
        nonlocal keys
        now = set(getattr(replay, "position_counts", {}) or ())
        entry = {"position": encode(search_view(replay)), "add": sorted(now - keys), "remove": sorted(keys - now)}
        keys = now
        return entry

    positions.append(snapshot())
    previous = None
    for recorded, _ in engine.move_history:
        actual = ae._match_recorded((m for p in replay.board.get_all_pieces(replay.current_player)
                                     for m in replay.get_effective_legal_moves(p)), recorded)
        if actual is None:
            break
        promotion = actual.promotion_to if actual.promotion_to != PieceType.QUEEN else None
        try:
            attacked = ae.under_attack(replay, actual.from_pos)
        except Exception:
            attacked = True   # as _only_good_move: no "great" when unsure
        plies.append({
            "move": actual.from_pos.to_notation() + actual.to_pos.to_notation() + (promotion.value if promotion else ""),
            "book": opening_book.is_book_move(replay, actual),
            "recapture": ae.is_recapture(replay, actual, previous),
            "attacked": bool(attacked),
        })
        ae._apply_search_move(replay, actual)
        replay.apply_cartel_choices(len(plies))
        positions.append(snapshot())
        previous = actual
    return {
        **studio_settings(),
        "review_version": ae.REVIEW_VERSION,
        "calibration": "reversible-search-v1",
        "positions": positions,
        "plies": plies,
    }


def review_commands(plan: dict, table: str = "fixed") -> List[str]:
    """The core commands that review a planned game: one ``grade`` per move.

    Each item is the input for one call (history lines included); its reply is two
    JSON lines, the analysis before the move and the one after it. The browser
    builds the same input (frontend/src/engine/review.ts).
    """
    out = [f"profile judge {plan['profile']}\nreviewconfig {' '.join(str(v) for v in plan['config'])}"]
    history: set = set()
    positions = plan["positions"]
    for i, ply in enumerate(plan["plies"]):
        history = (history - set(positions[i]["remove"])) | set(positions[i]["add"])
        after = (history - set(positions[i + 1]["remove"])) | set(positions[i + 1]["add"])
        lines = [f"history {len(history)}", *sorted(history), f"afterhistory {len(after)}", *sorted(after),
                 f"grade judge {table} {ply['move']} {int(ply['book'])} {int(ply['recapture'])} "
                 f"{int(ply['attacked'])} {positions[i]['position']} {positions[i + 1]['position']}"]
        out.append("\n".join(lines))
    return out


# ---- Studio in the browser --------------------------------------------------------------

def core_position(engine: GameEngine) -> dict:
    """A position as the browser's copy of the core searches it: its text form and its
    repetition history (what ``analyze`` sends the helper)."""
    return {"position": encode(search_view(engine)),
            "history": sorted(getattr(engine, "position_counts", {}) or ())}


def studio_settings() -> dict:
    """The judge profile and versions the browser's core needs to answer as
    ``analysis_engine.analyze_position(judge=True)`` does."""
    from . import analysis_engine as ae
    return {"profile": profile_spec(ae.JUDGE),
            "config": [ae.REVIEW_DEPTH, ae.REVIEW_NODES, ae.AFTER_DEPTH, ae.AFTER_NODES, ae.DEEP_DEPTH,
                       ae.DEEP_NODES, ae.SACRIFICE_MIN, ae.SEARCH_VERSION, ae.EVALUATION_VERSION],
            # The browser's deeper second pass of Game Review, in the same form.
            "refined_config": [*ae.REFINED_REVIEW, ae.SEARCH_VERSION, ae.EVALUATION_VERSION],
            # Its third pass, over the moves whose grade is most in doubt.
            "final_config": [*ae.FINAL_REVIEW, ae.SEARCH_VERSION, ae.EVALUATION_VERSION],
            "final_grades": list(ae.FINAL_REVIEW_GRADES)}


def studio_setup() -> List[str]:
    """The commands that prepare a core for Studio searches (the browser sends the same)."""
    settings = studio_settings()
    return [f"profile judge {settings['profile']}", f"reviewconfig {' '.join(str(v) for v in settings['config'])}"]

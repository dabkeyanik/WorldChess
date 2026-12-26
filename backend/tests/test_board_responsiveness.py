"""The server side of a responsive board: what the client gets without asking."""

from app.models.types import Country


def test_game_state_lists_the_same_legal_moves_as_the_endpoint():
    from app.controllers.game import _legal_moves_impl
    from app.models.session import GameSession
    for white, black in [(Country.NORMAL, Country.GERMANY), (Country.INDIA, Country.COLOMBIA),
                         (Country.JAPAN, Country.MEXICO)]:
        session = GameSession(f"legal-{white.value}-{black.value}")
        session.white_player_id, session.black_player_id = "a", "b"
        assert session.start_game(white, black)
        state = session.engine.get_game_state()
        pieces = [p for p in state["pieces"] if p["color"] == state["current_player"]]
        for piece in pieces:
            expected = _legal_moves_impl(session, piece["position"])["legal_moves"]
            assert sorted(state["legal_moves"].get(piece["position"], [])) == sorted(set(expected))


def test_game_state_includes_the_waiting_sides_moves_for_premoves():
    from app.models.engine import GameEngine
    from app.models.types import Country
    state = GameEngine(Country.NORMAL, Country.GERMANY).get_game_state()
    assert state["current_player"] == "white"
    # Black waits: its pieces' moves in the current position guide premoves.
    assert set(state["premove_moves"]["e7"]) == {"e6", "e5"}
    assert all(square[1] in "78" for square in state["premove_moves"])  # only black pieces

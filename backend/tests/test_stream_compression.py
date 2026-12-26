"""The live game stream is gzip-compressed, one complete event at a time."""
import asyncio
import zlib

from starlette.requests import Request

from app.controllers.game import _accepts_gzip, _gzip_events


def _request(accept_encoding: str) -> Request:
    return Request({"type": "http", "headers": [(b"accept-encoding", accept_encoding.encode())]})


def test_each_event_can_be_read_as_soon_as_it_arrives():
    events = [f"data: {{\"move\": {n}, \"pad\": \"{'x' * 3000}\"}}\n\n" for n in range(5)]

    async def source():
        for event in events:
            yield event

    async def collect():
        return [chunk async for chunk in _gzip_events(source())]

    chunks = asyncio.run(collect())
    reader = zlib.decompressobj(31)
    # Every chunk but the closing one decodes to exactly its event, with no
    # waiting for later data: the browser shows each update on arrival.
    for event, chunk in zip(events, chunks):
        assert reader.decompress(chunk).decode() == event
    assert reader.decompress(chunks[-1]) == b"" and reader.eof
    assert sum(map(len, chunks)) < sum(map(len, events)) / 10


def test_only_clients_that_accept_gzip_get_it():
    assert _accepts_gzip(_request("gzip, deflate, br"))
    assert _accepts_gzip(_request("br;q=1.0, gzip;q=0.8"))
    assert not _accepts_gzip(_request("br"))
    assert not _accepts_gzip(_request(""))


def _history(n):
    return {"game_state": {"move_history": [{"notation": f"m{i}", "pieces": [i], "move_number": i, "player": None}
                                            for i in range(n)]}}


def test_first_update_on_a_connection_is_complete():
    from app.controllers.game import _trim_history
    data = _history(6)
    assert _trim_history(data, 0) == 6
    assert all("pieces" in e for e in data["game_state"]["move_history"])


def test_later_updates_skip_snapshots_already_sent():
    from app.controllers.game import _trim_history
    data = _history(8)
    assert _trim_history(data, 6) == 8
    has = ["pieces" in e for e in data["game_state"]["move_history"]]
    # start position and the entries not yet sent (6, 7) stay complete
    assert has == [True, False, False, False, False, False, True, True]
    assert [e["notation"] for e in data["game_state"]["move_history"]] == [f"m{i}" for i in range(8)]


def test_a_shorter_history_is_sent_in_full():
    from app.controllers.game import _trim_history
    data = _history(3)  # e.g. a new game on the same connection
    assert _trim_history(data, 10) == 3
    assert all("pieces" in e for e in data["game_state"]["move_history"])

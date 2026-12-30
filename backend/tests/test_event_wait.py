"""Streams wait for a pushed notification instead of polling the events table."""
import asyncio
import threading

from app.repositories import coordination as coord


class FakeCoordination:
    def __init__(self):
        self.events = []  # (id, channel)
        self.queries = 0
        self._listener = None
        self._listener_lock = threading.Lock()
        self._dsn = "unused"

    def published_after(self, channel, after_id):
        return None  # nothing published by this process

    def event_after(self, channel, after_id):
        self.queries += 1
        return next((i for i, c in self.events if c == channel and i > after_id), None)


class FakeListener(coord.EventListener):
    def __init__(self, healthy=True):  # no thread, no database
        self._waiters, self._lock, self.healthy = {}, threading.Lock(), healthy


def _with_listener(healthy):
    fake = FakeCoordination()
    fake._listener = FakeListener(healthy)
    return fake


def test_waiting_stream_does_not_query_until_notified():
    fake = _with_listener(healthy=True)

    async def scenario():
        waiter = asyncio.create_task(coord.wait_for_event(fake, "notify:session:a", 0, timeout=5))
        await asyncio.sleep(0.6)
        assert fake.queries == 1  # one catch-up check, then silence
        fake.events.append((7, "notify:session:a"))
        fake._listener._wake("notify:session:a")
        return await asyncio.wait_for(waiter, 1)

    assert asyncio.run(scenario()) == 7


def test_other_channels_do_not_wake_a_stream():
    fake = _with_listener(healthy=True)

    async def scenario():
        waiter = asyncio.create_task(coord.wait_for_event(fake, "notify:session:a", 0, timeout=0.5))
        await asyncio.sleep(0.1)
        fake._listener._wake("notify:session:b")
        return await waiter

    assert asyncio.run(scenario()) is None
    assert fake.queries == 1
    assert fake._listener._waiters == {}  # unsubscribed on return


def test_streams_fall_back_to_polling_without_a_listener():
    fake = _with_listener(healthy=False)

    async def scenario():
        waiter = asyncio.create_task(coord.wait_for_event(fake, "c", 0, timeout=5))
        await asyncio.sleep(0.3)
        fake.events.append((3, "c"))  # no notification arrives
        return await asyncio.wait_for(waiter, 1)

    assert asyncio.run(scenario()) == 3


def test_friends_stream_presence_ignores_last_seen_and_tracks_who_is_online():
    from app.controllers.friends import _online_ids

    before = {"friends": [{"id": "a", "online": True, "last_seen": 1.0},
                          {"id": "b", "online": False, "last_seen": 0.0}]}
    heartbeat = {"friends": [{"id": "a", "online": True, "last_seen": 61.0},
                             {"id": "b", "online": False, "last_seen": 0.0}]}
    b_arrives = {"friends": [{"id": "a", "online": True, "last_seen": 61.0},
                             {"id": "b", "online": True, "last_seen": 62.0}]}
    assert _online_ids(before) == _online_ids(heartbeat)
    assert _online_ids(before) != _online_ids(b_arrives)

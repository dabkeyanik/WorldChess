from unittest.mock import patch

from app import api_queue


class _MemoryPipeline:
    def __init__(self, redis):
        self.redis = redis
        self.commands = []
        self.transaction = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def watch(self, *_):
        return True

    def hgetall(self, key):
        return dict(self.redis.hashes.get(key, {}))

    def multi(self):
        self.transaction = True

    def hdel(self, key, *fields):
        self.commands.append(("hdel", key, fields))

    def hset(self, key, field, value):
        self.commands.append(("hset", key, field, value))

    def execute(self):
        for command in self.commands:
            if command[0] == "hdel":
                _, key, fields = command
                for field in fields:
                    self.redis.hashes.setdefault(key, {}).pop(field, None)
            else:
                _, key, field, value = command
                self.redis.hashes.setdefault(key, {})[field] = value
        return [True] * len(self.commands)


class _MemoryRedis:
    def __init__(self):
        self.hashes = {}

    def pipeline(self):
        return _MemoryPipeline(self)

    def hget(self, key, field):
        return self.hashes.get(key, {}).get(field)


def test_queue_persists_first_player_and_matches_second():
    redis = _MemoryRedis()
    with patch.object(api_queue, "redis_sync", redis):
        assert api_queue._claim_or_enqueue("casual_random", "alpha", "Alpha") is None
        key = api_queue.QUEUE_KEYS["casual_random"]
        assert "alpha" in redis.hashes[key]

        match = api_queue._claim_or_enqueue("casual_random", "bravo", "Bravo")

    assert match["other_pid"] == "alpha"
    assert match["other_username"] == "Alpha"
    assert redis.hashes[key] == {}


def test_queue_poll_does_not_reset_waiting_position():
    redis = _MemoryRedis()
    with patch.object(api_queue, "redis_sync", redis):
        api_queue._claim_or_enqueue("casual_choice", "alpha", "Alpha")
        key = api_queue.QUEUE_KEYS["casual_choice"]
        original = redis.hashes[key]["alpha"]
        api_queue._claim_or_enqueue("casual_choice", "alpha", "Renamed")

    assert redis.hashes[key]["alpha"] == original


def test_queue_evicts_invalid_or_expired_entries():
    redis = _MemoryRedis()
    key = api_queue.QUEUE_KEYS["casual_random"]
    redis.hashes[key] = {"broken": "not-json"}

    with patch.object(api_queue, "redis_sync", redis):
        assert api_queue._claim_or_enqueue("casual_random", "alpha", "Alpha") is None

    assert "broken" not in redis.hashes[key]
    assert "alpha" in redis.hashes[key]

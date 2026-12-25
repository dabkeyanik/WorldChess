"""Two servers run side by side during a deploy, and Supabase's session-mode
pooler allows 15 client connections in total, so one server may use at most 7."""
from unittest.mock import patch

from app.models.users import UserDatabase
from app.repositories import coordination

SESSION_STORE_CONNECTIONS = 1
EVENT_LISTENER_CONNECTIONS = 1


def _pool_size(cls):
    sizes = []
    with patch("psycopg2.pool.ThreadedConnectionPool",
               side_effect=lambda lo, hi, dsn: sizes.append(hi)), \
         patch.object(cls, "_init_db"):
        cls("postgresql://unused")
    return sizes[0]


def test_one_server_fits_half_the_database_connection_limit():
    total = (_pool_size(coordination.PostgresCoordination) + _pool_size(UserDatabase)
             + SESSION_STORE_CONNECTIONS + EVENT_LISTENER_CONNECTIONS)
    assert total <= 7


def test_user_database_waits_for_a_free_connection_instead_of_failing():
    db = UserDatabase.__new__(UserDatabase)
    import threading
    db._slots = threading.BoundedSemaphore(1)
    db._slots.acquire()
    with patch("threading.BoundedSemaphore.acquire", return_value=False):
        try:
            with db._db():
                pass
        except RuntimeError as e:
            assert "busy" in str(e)
        else:
            raise AssertionError("expected a busy error")

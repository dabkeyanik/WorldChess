"""One shared request limiter for every router.

Render terminates TLS at a proxy, so the socket peer is the proxy, not the
player.  Keying on it would put every visitor in one bucket.  The first
X-Forwarded-For hop is the original client.  It can be forged, which only lets
a client choose its own bucket; these limits exist to throttle abuse, not to
authenticate anyone.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    return first or get_remote_address(request)


limiter = Limiter(key_func=client_ip)

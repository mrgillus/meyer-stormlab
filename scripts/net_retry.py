"""Retry helper for flaky outbound fetches on GitHub runners (2026-12-06: intermittent
'[Errno 101] Network is unreachable' to the Iowa Mesonet, typical of a host whose IPv6 route is down).
Retries a fetch; from the second try on, name lookups return IPv4 addresses only."""
import contextlib
import socket
import time
import urllib.error


@contextlib.contextmanager
def ipv4_only():
    orig = socket.getaddrinfo

    def v4(*a, **k):
        res = orig(*a, **k)
        return [r for r in res if r[0] == socket.AF_INET] or res
    socket.getaddrinfo = v4
    try:
        yield
    finally:
        socket.getaddrinfo = orig


def retry(fn, tries=3, waits=(5, 15), sleep=time.sleep):
    for k in range(tries):
        try:
            if k == 0:
                return fn()
            with ipv4_only():
                return fn()
        except (urllib.error.URLError, OSError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429:
                raise
            if k == tries - 1:
                raise
            sleep(waits[min(k, len(waits) - 1)])

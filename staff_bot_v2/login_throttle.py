# -*- coding: utf-8 -*-
"""The failed-login counter of the panel, kept in the database (security audit, 2026-10-23).

It lived in a Python dictionary of each web process: a restart or a deploy emptied it, and with two processes the real limit was about double. It also only counted per email, so one address
could try thousands of different emails. Now:

- **In the database** (`login_failures`), so it survives restarts and is the same for every process. Locked requests are refused BEFORE the password is checked and write nothing, so a flood cannot
  grow the table; rows older than a day are deleted on every failure.
- **Per email AND per source address.** The email counter is what existed (5 failures, 5 minutes, cleared by a good login). The address counter is new: 20 failures in 15 minutes, and a good
  login does NOT clear it (otherwise an attacker could sign in to his own account between guesses).
- **Nothing readable is stored.** The email and the address are kept as an HMAC (keyed with the session secret), never as typed: whatever someone wrote in the email box, including a password put there by
  mistake, and the address of a person are not in the table.
- **Which address?** The panel's login goes browser -> the page's server (Vercel) -> this service, so the address this service sees is Vercel's, the same for everyone. The page's server therefore sends the real
  one in `X-Voyage-Client-IP`, together with `X-Voyage-Proxy-Secret` (a long value shared by both, `PANEL_PROXY_SECRET`); the header is believed ONLY with a correct secret, because this service is also
  reachable directly and anyone can write that header. A direct caller is told by the address Railway's edge saw (the last entry of `X-Forwarded-For`).
  **Without `PANEL_PROXY_SECRET` the address counter is OFF** (declared: counting every panel user under Vercel's address would lock everyone after 20 failures), and only the email counter works.

HEURISTICS, unmeasured: 5 / 5 min per email, 20 / 15 min per address. What would replace them is the measured rate of failures of real users once several franchises log in.
Unverified assumption: that Railway's edge appends the connecting address to `X-Forwarded-For` (if it does not, direct callers share one address and the address counter is only a coarse brake for them; proxied users are unaffected).
"""
from __future__ import annotations

import hmac
import hashlib
import ipaddress
import logging
import os

log = logging.getLogger(__name__)

PROXY_SECRET_ENV = "PANEL_PROXY_SECRET"
IP_MAX_FAILS = 20
IP_LOCK_SECONDS = 900
KEEP_SECONDS = 24 * 3600
_warned_off = False


def _key(salt: bytes, kind: str, value: str) -> str:
    return hmac.new(salt, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:40]


def is_locked(cur, salt: bytes, kind: str, value: str, max_fails: int, seconds: int) -> bool:
    """Whether `value` already has `max_fails` failures in the last `seconds`."""
    cur.execute("SELECT count(*) FROM login_failures WHERE kind = %s AND key = %s AND created_at > now() - make_interval(secs => %s)", (kind, _key(salt, kind, value), seconds))
    return cur.fetchone()[0] >= max_fails


def record_failure(cur, salt: bytes, kind: str, value: str) -> None:
    cur.execute("INSERT INTO login_failures (kind, key) VALUES (%s, %s)", (kind, _key(salt, kind, value)))
    cur.execute("DELETE FROM login_failures WHERE created_at < now() - make_interval(secs => %s)", (KEEP_SECONDS,))


def clear(cur, salt: bytes, kind: str, value: str) -> None:
    cur.execute("DELETE FROM login_failures WHERE kind = %s AND key = %s", (kind, _key(salt, kind, value)))


def _valid_ip(text: str) -> str | None:
    try:
        return str(ipaddress.ip_address(text.strip()))
    except ValueError:
        return None


def client_ip(request) -> str | None:
    """The address to count, or None when it cannot be told apart (no `PANEL_PROXY_SECRET`: the address counter is off)."""
    global _warned_off
    secret = os.environ.get(PROXY_SECRET_ENV, "")
    if not secret:
        if not _warned_off:
            log.warning("login: %s is not set, so failed logins are counted per email only, not per address", PROXY_SECRET_ENV)
            _warned_off = True
        return None
    sent = request.headers.get("X-Voyage-Proxy-Secret", "")
    if sent and hmac.compare_digest(sent.encode(), secret.encode()):
        return _valid_ip(request.headers.get("X-Voyage-Client-IP", ""))
    forwarded = request.headers.get("X-Forwarded-For", "")
    return _valid_ip(forwarded.split(",")[-1] if forwarded else (request.remote_addr or ""))

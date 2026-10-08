# -*- coding: utf-8 -*-
"""The worker's heartbeat to an EXTERNAL monitor (document 43): a dead-man's switch.

An alert is sent by the process that failed, so a process that dies, hangs, or never boots says nothing, and neither does an alert channel that is down. This turns it around: while the worker's
listening loop is alive, a small GET goes out every few minutes to a monitor (Healthchecks.io, or any service that expects a periodic ping); when the pings STOP, the monitor alerts through its own
channels (email, SMS, push), which do not depend on this bot, Slack or Railway. Two more uses of the same address:
  - the loop calls `touch()` on every pass (at most every 5 seconds, `inbound.POLL_FALLBACK_SECONDS`); no ping goes out if the last touch is older than `MAX_SILENCE_SECONDS` (a hung turn
    stops the pings: that is the point);
  - when an alert could not be delivered (Slack down, webhook revoked) `fail()` calls `<address>/fail`, the Healthchecks convention for «this run failed», so that a broken alert channel is reported
    by the monitor instead of being only in the log.

`HEARTBEAT_URL` is a secret (it identifies the check): set by Edgar, never committed or pasted in a chat. Without it nothing is sent and the worker says so at start. https only."""
from __future__ import annotations

import logging
import os
import threading
import time

import requests

log = logging.getLogger(__name__)

INTERVAL_SECONDS = 300
MAX_SILENCE_SECONDS = 600

_last_touch = time.monotonic()


def touch() -> None:
    """The listening loop is alive. Called on every pass of `inbound.listen_and_claim`."""
    global _last_touch
    _last_touch = time.monotonic()


def seconds_since_touch(clock=time.monotonic) -> float:
    return clock() - _last_touch


class Heartbeat:
    def __init__(self, url: str, timeout: float = 5.0):
        self._url, self._timeout = url.rstrip("/"), timeout

    def ping(self) -> None:
        requests.get(self._url, timeout=self._timeout).raise_for_status()

    def fail(self) -> None:
        """«This run failed»: the monitor alerts through its own channels. Never raises."""
        try:
            requests.get(self._url + "/fail", timeout=self._timeout)
        except Exception:  # noqa: BLE001
            log.exception("heartbeat: could not report a failed alert delivery")


def from_env(env=None) -> Heartbeat | None:
    url = ((env if env is not None else os.environ).get("HEARTBEAT_URL") or "").strip()
    if not url:
        return None
    if not url.startswith("https://"):
        log.warning("HEARTBEAT_URL is not an https address: the heartbeat stays off")
        return None
    return Heartbeat(url)


def run_forever(beat: Heartbeat, stop: threading.Event | None = None, *, interval: float = INTERVAL_SECONDS, max_silence: float = MAX_SILENCE_SECONDS, sleep=None) -> None:
    """Pings every `interval` seconds while the loop is alive (touched within `max_silence`). A failed ping is logged and tried again at the next interval."""
    wait = sleep or (stop.wait if stop is not None else time.sleep)
    while stop is None or not stop.is_set():
        if seconds_since_touch() <= max_silence:
            try:
                beat.ping()
            except Exception as error:  # noqa: BLE001
                log.warning("heartbeat: the ping failed (%s)", type(error).__name__)
        else:
            log.error("heartbeat: the listening loop has been silent for %.0f seconds; no ping is sent", seconds_since_touch())
        wait(interval)

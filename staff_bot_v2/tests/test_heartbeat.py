# -*- coding: utf-8 -*-
"""The dead-man's switch (staff_bot_v2/heartbeat.py, document 43): the worker pings an external monitor only while its listening loop is alive."""
import threading

import pytest

from staff_bot_v2 import alerts, heartbeat
from staff_bot_v2.heartbeat import Heartbeat, from_env, run_forever


class Calls:
    def __init__(self, monkeypatch, fail_on=()):
        self.urls, self.fail_on = [], fail_on
        monkeypatch.setattr(heartbeat.requests, "get", self.get)

    def get(self, url, timeout):
        self.urls.append(url)
        if any(url.endswith(suffix) for suffix in self.fail_on):
            raise ConnectionError("down")
        return type("Response", (), {"raise_for_status": lambda self: None})()


def run_for(passes, **kw):
    """Runs the loop for `passes` rounds with a sleep that only counts."""
    seen = []

    def sleep(_):
        seen.append(1)
        if len(seen) >= passes:
            raise StopIteration
    try:
        run_forever(Heartbeat("https://hc-ping.example/abc"), sleep=sleep, **kw)
    except StopIteration:
        pass


def test_it_pings_every_round_while_the_loop_is_alive(monkeypatch):
    calls = Calls(monkeypatch)
    heartbeat.touch()
    run_for(3)
    assert calls.urls == ["https://hc-ping.example/abc"] * 3


def test_it_stops_pinging_when_the_loop_has_been_silent_so_the_monitor_raises_the_alarm(monkeypatch):
    calls = Calls(monkeypatch)
    monkeypatch.setattr(heartbeat, "_last_touch", heartbeat._last_touch - 3600)       # the loop has not touched for an hour: a hung turn, a dead thread
    run_for(2, max_silence=600)
    assert calls.urls == []


def test_a_failed_ping_is_not_fatal_and_is_tried_again_next_round(monkeypatch):
    calls = Calls(monkeypatch, fail_on=("abc",))
    heartbeat.touch()
    run_for(2)
    assert len(calls.urls) == 2


def test_fail_calls_the_fail_address_and_never_raises(monkeypatch):
    calls = Calls(monkeypatch)
    Heartbeat("https://hc-ping.example/abc/").fail()
    assert calls.urls == ["https://hc-ping.example/abc/fail"]
    Calls(monkeypatch, fail_on=("/fail",))
    Heartbeat("https://hc-ping.example/abc").fail()


def test_the_stop_event_ends_the_loop(monkeypatch):
    Calls(monkeypatch)
    stop = threading.Event()
    stop.set()
    run_forever(Heartbeat("https://hc-ping.example/abc"), stop)          # returns at once


def test_from_env_is_off_without_the_variable_and_refuses_an_address_that_is_not_https():
    assert from_env({}) is None and from_env({"HEARTBEAT_URL": " "}) is None
    assert from_env({"HEARTBEAT_URL": "http://hc-ping.example/abc"}) is None
    assert isinstance(from_env({"HEARTBEAT_URL": "https://hc-ping.example/abc"}), Heartbeat)


def test_a_failed_alert_delivery_is_reported_through_the_heartbeat():
    reported = []

    class Down:
        def send(self, text):
            raise ConnectionError("Slack is down")
    alert = alerts.Alerts(Down(), on_send_failure=lambda: reported.append(1))
    assert alert.notify("dead_letter", franchise="Polaris", tenant_id=1) is False
    assert reported == [1]
    alerts.Alerts(Down(), on_send_failure=lambda: 1 / 0).notify("dead_letter", franchise="Polaris", tenant_id=1)       # a broken reporter does not raise either

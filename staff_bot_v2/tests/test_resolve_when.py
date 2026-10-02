# -*- coding: utf-8 -*-
"""`resolve_when` and the Duckling client (document 11, decision 1; REC-02, REC-03, REC-07, REC-09): pure code, no database, no model."""
from __future__ import annotations

from datetime import datetime

import pytest

from staff_bot_v2.nodes.duckling import Reading, parse_times, readings_from
from staff_bot_v2.nodes.resolve_when import Outcome, parse_iso, resolve

NOW = datetime(2026, 10, 2, 13, 20)   # Friday 2 October 2026, 13:20 in Mexico City


def at(day, hour=9, minute=0, month=10, year=2026):
    return datetime(year, month, day, hour, minute)


def test_a_day_with_no_time_gets_nine_in_the_morning_when_both_agree():
    got = resolve(parse_iso("2026-10-06T09:00"), [Reading(at(6, 0), "day")], NOW)
    assert got.outcome == Outcome.OK and got.when == at(6, 9)


def test_a_time_said_must_match_to_the_minute():
    assert resolve(parse_iso("2026-10-06T10:00"), [Reading(at(6, 10), "hour")], NOW).when == at(6, 10)
    got = resolve(parse_iso("2026-10-06T22:00"), [Reading(at(6, 10), "hour")], NOW)
    assert got.outcome == Outcome.CHOOSE and got.options == (at(6, 10), at(6, 22))          # Duckling's reading first


def test_when_they_disagree_on_the_day_the_person_chooses_between_the_two():
    got = resolve(parse_iso("2026-10-13T09:00"), [Reading(at(6, 0), "day")], NOW)
    assert got.outcome == Outcome.CHOOSE and got.options == (at(6, 9), at(13, 9))


def test_a_reading_that_is_already_past_is_dropped_el_viernes_said_on_a_friday_afternoon():
    got = resolve(parse_iso("2026-10-09T09:00"), [Reading(at(2, 0), "day")], NOW)           # Duckling says today, the model says next Friday
    assert got.outcome == Outcome.OK and got.when == at(9, 9)


def test_nothing_in_the_future_asks_when():
    yesterday = resolve(parse_iso("2026-10-01T09:00"), [Reading(at(1, 0), "day")], NOW)             # "el 1 de octubre": Duckling gives a date that already passed
    assert yesterday.outcome == Outcome.ASK and yesterday.why == "past"
    got = resolve(parse_iso("2026-10-02T09:00"), [Reading(at(2, 0), "day")], NOW)           # today at nine, and it is 13:20
    assert got.outcome == Outcome.ASK and got.why == "past"


@pytest.mark.parametrize("grain", ["interval", "week", "month", "year"])
def test_an_interval_or_a_period_with_no_day_asks_and_never_picks_a_moment(grain):
    got = resolve(None, [Reading(at(5, 0), grain)], NOW)
    assert got.outcome == Outcome.ASK and got.why == "vague"


def test_no_date_at_all_asks():
    assert resolve(None, [], NOW).why == "none" and resolve(None, None, NOW).why == "none"


def test_a_time_at_night_moves_to_eight_in_the_morning_and_says_what_was_asked():
    got = resolve(parse_iso("2026-10-06T23:30"), [Reading(at(6, 23, 30), "minute")], NOW)
    assert got.when == at(7, 8) and got.moved_from_night == at(6, 23, 30)
    early = resolve(parse_iso("2026-10-06T05:00"), [Reading(at(6, 5), "hour")], NOW)
    assert early.when == at(6, 8) and early.moved_from_night == at(6, 5)                  # before seven: the same morning at eight


def test_without_a_second_opinion_the_model_date_stands_if_it_is_in_the_future():
    assert resolve(parse_iso("2026-10-06T10:00"), None, NOW).when == at(6, 10)
    assert resolve(parse_iso("2026-10-01T10:00"), None, NOW).why == "past"
    assert resolve(None, None, NOW).why == "none"


def test_only_duckling_understood_so_its_reading_stands():
    assert resolve(None, [Reading(at(6, 0), "day")], NOW).when == at(6, 9)


def test_parse_iso_refuses_what_is_not_a_date():
    assert parse_iso("mañana") is None and parse_iso(None) is None and parse_iso("2026-10-06T10:00:00-06:00") == at(6, 10)


def test_a_time_alone_is_compared_on_the_time_and_the_day_is_the_reminders():
    friday_ten = parse_iso("2026-10-09T10:00")                                                              # the reminder is for the 9th: "a las 10" keeps the day
    got = resolve(friday_ten, [Reading(at(2, 10), "hour")], NOW, time_only=True)                            # Duckling alone says the NEXT 10:00, which is today's
    assert got.outcome == Outcome.OK and got.when == at(9, 10)


def test_a_time_alone_that_the_two_read_differently_is_asked_on_the_reminders_day():
    got = resolve(parse_iso("2026-10-09T10:00"), [Reading(at(2, 22), "hour")], NOW, time_only=True)
    assert got.outcome == Outcome.CHOOSE and got.options == (at(9, 22), at(9, 10))


def test_without_the_time_only_flag_the_same_readings_are_two_different_days():
    assert resolve(parse_iso("2026-10-09T10:00"), [Reading(at(3, 10), "hour")], NOW).outcome == Outcome.CHOOSE


# ---- the client ----

ANSWER = [{"dim": "time", "body": "viernes", "value": {"type": "value", "values": [{"type": "value", "grain": "hour", "value": "2026-10-09T10:00:00.000+00:00"}], "grain": "hour",
                                                         "value": "2026-10-09T10:00:00.000+00:00"}},
          {"dim": "time", "body": "esta tarde", "value": {"type": "interval", "values": [{"type": "interval", "from": {"value": "2026-10-02T12:00:00.000+00:00", "grain": "hour"},
                                                                                      "to": {"value": "2026-10-02T19:00:00.000+00:00", "grain": "hour"}}]}},
          {"dim": "number", "body": "9", "value": {"value": 9}}]


class Fake:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.sent = answer, error, None

    def __call__(self, url, data, timeout):
        self.sent = (url, data, timeout)
        if self.error:
            raise self.error
        outer = self

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return outer.answer
        return Response()


def test_the_client_reads_instants_and_intervals_as_wall_clock_time_and_ignores_other_dimensions():
    fake = Fake(ANSWER)
    got = parse_times("el viernes a las 10", NOW, "America/Mexico_City", url="http://duckling:8000", post=fake)
    assert got == [Reading(at(9, 10), "hour"), Reading(at(2, 12), "interval")]
    url, data, timeout = fake.sent
    assert url == "http://duckling:8000/parse" and data["locale"] == "es_MX" and timeout <= 5
    assert data["tz"] == "UTC" and data["reftime"] == 1790947200000                                          # the WALL CLOCK 2026-10-02 13:20 sent as if it were UTC: the image's zone database is four years old


def test_the_client_returns_none_when_it_cannot_answer_and_an_empty_list_when_it_read_no_time(monkeypatch):
    monkeypatch.delenv("DUCKLING_URL", raising=False)
    assert parse_times("mañana", NOW, "America/Mexico_City", post=Fake([])) is None                          # not configured
    assert parse_times("mañana", NOW, "America/Mexico_City", url="http://x", post=Fake(error=TimeoutError("slow"))) is None   # down
    assert parse_times("mañana", NOW, "America/Mexico_City", url="http://x", post=Fake({"not": "a list"})) is None             # nonsense
    assert parse_times("hola", NOW, "America/Mexico_City", url="http://x", post=Fake([])) == []                # answered: no time in it
    assert parse_times("   ", NOW, "America/Mexico_City", url="http://x", post=Fake([])) is None


def test_readings_from_keeps_the_best_first():
    assert [r.grain for r in readings_from(ANSWER)] == ["hour", "interval"]


def test_an_offset_in_the_answer_is_ignored_because_the_question_was_asked_in_utc():
    stale = [{"dim": "time", "value": {"type": "value", "values": [{"type": "value", "grain": "day", "value": "2026-09-30T00:00:00.000-05:00"}]}}]   # what the old image says for Mexico City
    assert readings_from(stale) == [Reading(datetime(2026, 9, 30, 0, 0), "day")]

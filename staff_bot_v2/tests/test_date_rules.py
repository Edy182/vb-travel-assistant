# -*- coding: utf-8 -*-
"""Two rules about dates that the personas battery found missing (2026-10-22, Edgar: «sí»; `evals/staff_v2/agent_personas.py`): «del 5 al 9 de febrero», said in September, was saved as February of the SAME year in 4 of 8 runs, and a quote dated
1 January 2030 was accepted after the bot's own warning. Both are rules of the CODE now (`operation_data.problems`), so they do not depend on a model remembering: a quote cannot leave before the day it was made, and a day that has not come cannot be the day
an operation was made. What a real model does with the question that follows is measured with `agent_personas.py --only db_fecha`."""
from __future__ import annotations

from datetime import date

from staff_bot_v2 import register_flow
from staff_bot_v2.operation_data import Field, Kind, OperationData, problems
from staff_bot_v2.tests.test_agent import FULL, TODAY, tools_of, world  # noqa: F401
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import link_secret  # noqa: F401


def codes(data, today=None):
    return [p.code for p in problems(data, today)]


QUOTE = OperationData(kind=Kind.QUOTE, departure_date=date(2026, 2, 5), return_date=date(2026, 2, 9), operation_date=date(2026, 9, 29))


def test_a_quote_cannot_leave_before_the_day_it_was_made():
    assert codes(QUOTE) == ["departure_before_the_quote"]
    assert codes(QUOTE.with_(departure_date=date(2027, 2, 5), return_date=date(2027, 2, 9))) == []                      # the year said right
    assert codes(QUOTE.with_(departure_date=date(2026, 9, 29), return_date=date(2026, 10, 3))) == []                    # leaving the very day it was made is not before


def test_it_does_not_apply_where_it_would_be_wrong():
    assert codes(QUOTE.with_(operation_date=date(2026, 1, 10))) == []                      # a January quote for a February trip, registered late: the trip is after the quote
    assert codes(QUOTE.with_(operation_date_precision="month")) == []                      # only a month is known: there is no day to compare
    assert codes(QUOTE.with_(operation_date=None)) == []
    assert codes(QUOTE.with_(kind=Kind.SALE)) == []                                         # a sale can be registered after the trip happened


def test_a_day_that_has_not_come_cannot_be_the_day_an_operation_was_made():
    future = OperationData(kind=Kind.QUOTE, operation_date=date(2030, 1, 1))
    assert codes(future) == [] and codes(future, TODAY) == ["operation_date_in_the_future"]                               # it needs today to know
    assert codes(future.with_(operation_date=TODAY), TODAY) == []                                                          # today is a day that has come
    assert codes(future.with_(kind=Kind.SALE), TODAY) == ["operation_date_in_the_future"]                                 # a sale too
    assert codes(future.with_(operation_date_precision="month"), TODAY) == []


def test_the_agent_is_told_and_cannot_propose_until_the_dates_are_right(world):
    tools = tools_of(world)
    saved = tools.run("save_draft", {"fields": {**FULL, "departure_date": "2026-02-05", "return_date": "2026-02-09"}})
    assert "departure_before_the_quote" in saved["problems"]
    refused = tools.run("propose_registration", {"draft_id": saved["draft_id"]})
    assert refused["error"] == "not complete" and "departure_before_the_quote" in refused["problems"]
    fixed = tools.run("save_draft", {"draft_id": saved["draft_id"], "fields": {"departure_date": "2027-02-05", "return_date": "2027-02-09"}})
    assert fixed["problems"] == []


def test_a_future_quote_date_is_refused_for_the_agent_too(world):
    tools = tools_of(world)
    saved = tools.run("save_draft", {"fields": {**FULL, "operation_date": "2030-01-01"}})
    assert "operation_date_in_the_future" in saved["problems"]
    assert tools.run("propose_registration", {"draft_id": saved["draft_id"]})["error"] == "not complete"


def test_the_fixed_steps_empty_both_dates_and_ask_for_them_again_with_the_reason():
    data, asked, reason, notices = register_flow._settle_problems(QUOTE.with_(kind=Kind.QUOTE), TODAY)
    assert (data.departure_date, data.return_date, asked) == (None, None, Field.DEPARTURE_DATE)                         # both dates are asked together: the year is what is missing
    assert "año" in reason and notices == []


def test_the_fixed_steps_drop_a_future_operation_date_and_say_so():
    data, asked, reason, notices = register_flow._settle_problems(OperationData(kind=Kind.QUOTE, operation_date=date(2030, 1, 1)), TODAY)
    assert data.operation_date is None and asked is None and notices == ["Esa fecha todavía no llega. Quité ese dato."]   # the day is asked next, as always (REG-21)

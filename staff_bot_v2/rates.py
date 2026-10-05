# -*- coding: utf-8 -*-
"""Estimated exchange rates for the panel (Edgar, 2026-10-04: «el equivalente estimado en pesos junto a cada monto en dólares»).

**What it is:** how many pesos one unit of a currency was worth on a day, taken from the European Central Bank's reference rates through Frankfurter (https://frankfurter.dev, no key, one rate per
business day; a weekend asks the previous business day). It is an ESTIMATE and the panel says so («≈ … est.»): the real rate of a sale is the wholesaler's rate of the day it was paid (Megatravel's),
which nobody records, and Banxico's FIX (the legal one for obligations in foreign currency payable in Mexico) needs a token. The amounts of a sale are never converted in the database: only the panel's
display and its totals use this, and a total in pesos is shown only when EVERY amount in it has a rate.

**How:** `rate(conn, currency, day, fetch)` answers from the table `exchange_rates` (a rate for a past day never changes, so it is kept forever) and asks the API only for a day it does not have; any failure
(no network, a slow answer, a currency the API does not know) is `None` and nothing is stored, so the next request tries again and the panel simply shows no estimate. The API is never asked from a test:
the caller passes `fetch`, and without one every rate of a currency other than pesos is `None`.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json
import logging
import urllib.request
from datetime import date
from decimal import Decimal

log = logging.getLogger(__name__)

API = "https://api.frankfurter.dev/v1/{day}?base={currency}&symbols=MXN"
# The API answers 403 to the default `Python-urllib` identifier from Railway (found on the first deploy, 2026-10-04: from a laptop it answered, from the server it did not): a named client is allowed.
USER_AGENT = "voyage-staff-bot/1.0 (panel exchange-rate estimates)"
TIMEOUT_SECONDS = 4
MAX_FETCHES_PER_CALL = 8   # a page asks for a few distinct (currency, day) pairs; more than this in one request is a bug, not a use


def fetch_from_api(currency: str, day: date) -> Decimal | None:
    """MXN per 1 `currency` on `day` (or the previous business day), or None if the API cannot say."""
    try:
        request = urllib.request.Request(API.format(day=day.isoformat(), currency=currency), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:   # noqa: S310 - a fixed https address
            body = json.load(response)
        return Decimal(str(body["rates"]["MXN"]))
    except Exception:  # noqa: BLE001 - no estimate is better than a broken page
        log.warning("no exchange rate for %s on %s", currency, day, exc_info=True)
        return None


class Rates:
    """The rates one request needs: it counts its own fetches, so a page cannot call the API without a limit."""

    def __init__(self, conn, fetch=None, *, today: date | None = None):
        self.conn, self.fetch, self.today, self.fetches = conn, fetch, today or date.today(), 0

    def mxn_per(self, currency: str | None, day: date | None) -> Decimal | None:
        if currency in (None, "MXN"):
            return Decimal(1)
        if day is None or self.fetch is None:
            return None
        day = min(day, self.today)   # a day that has not come has no rate: the latest one stands in
        with self.conn.cursor() as cur:
            cur.execute("SELECT mxn_per_unit FROM exchange_rates WHERE currency = %s AND rate_date = %s", (currency, day))
            row = cur.fetchone()
        self.conn.commit()
        if row is not None:
            return row[0]
        if self.fetches >= MAX_FETCHES_PER_CALL:
            return None
        self.fetches += 1
        found = self.fetch(currency, day)
        if found is None:
            return None
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO exchange_rates (currency, rate_date, mxn_per_unit) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (currency, day, found))
        self.conn.commit()
        return found

    def estimate(self, amount, currency: str | None, day: date | None) -> Decimal | None:
        """`amount` in pesos at the rate of `day`, or None when there is no rate (the caller shows nothing rather than a guess)."""
        if amount is None:
            return None
        rate = self.mxn_per(currency, day)
        return None if rate is None else Decimal(str(amount)) * rate

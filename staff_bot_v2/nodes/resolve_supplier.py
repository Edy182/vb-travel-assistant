# -*- coding: utf-8 -*-
"""`resolve_supplier` (document 06): turns the supplier NAME the model read into an entry of the franchise's directory (document 12).
No model. A supplier is always a directory entry (an id), never free text: the sale is filed under it and its contact person hangs from it.

- **Exact** (same normalized name): taken, no doubt.
- **One similar** (a single candidate above the threshold, e.g. "Mayoreo" for "Mayoreo Sol"): taken, but MARKED as a doubt, so the summary says "(con duda)".
- **Several similar**, or **none**: nothing is taken; the caller asks. Offering to ADD a supplier that isn't in the directory (REG-13) belongs to the suppliers subgraph (slice 7): here
  the person is asked to pick one of the existing ones.
Only ACTIVE suppliers of the franchise are looked at, in every branch.

`normalize_supplier_name` is the ONE function that makes the `normalized_name` column and the query: lower case, no accents, punctuation as spaces, single spaces. Whoever writes a
supplier (the suppliers subgraph, the seeding) must use it, or an exact match will silently stop matching.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

SIMILARITY_THRESHOLD = 0.4   # pg_trgm similarity; our own starting point, no source. Below it a name is not proposed at all.
MAX_CANDIDATES = 5


def normalize_supplier_name(name: str | None) -> str:
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def compact_key(name: str | None) -> str:
    """`normalize_supplier_name` without its spaces: «HotelDO», «Hotel Do», «hotel-do» and «Hotel D.O.» are the same supplier (Edgar, 2026-10-17: a variation of HotelDO was not matched to the HotelDO already in the directory).
    The ONE key to look a supplier up by name, in every flow that writes one; the `normalized_name` column keeps its spaces."""
    return normalize_supplier_name(name).replace(" ", "")


def directory_entry(cur, tenant_id: int, name: str | None) -> tuple[int, str] | None:
    """`(id, name)` of the active supplier of the franchise that this name is (by `compact_key`), the oldest if there are several; None if there is none."""
    key = compact_key(name)
    if not key:
        return None
    cur.execute("SELECT id, name FROM suppliers WHERE tenant_id = %s AND deleted_at IS NULL AND replace(normalized_name, ' ', '') = %s ORDER BY id LIMIT 1", (tenant_id, key))
    return cur.fetchone()


class Outcome(StrEnum):
    EXACT = "exact"
    ONE_SIMILAR = "one_similar"
    SEVERAL = "several"
    NONE = "none"


@dataclass(frozen=True)
class Candidate:
    id: int
    name: str


@dataclass(frozen=True)
class SupplierMatch:
    outcome: Outcome
    chosen: Candidate | None = None
    candidates: tuple[Candidate, ...] = ()


def resolve_supplier(conn, tenant_id: int, name: str | None) -> SupplierMatch:
    wanted = normalize_supplier_name(name)
    if not wanted:
        return SupplierMatch(Outcome.NONE)
    with conn.cursor() as cur:
        cur.execute("SELECT id, name FROM suppliers WHERE tenant_id = %s AND deleted_at IS NULL AND replace(normalized_name, ' ', '') = %s", (tenant_id, compact_key(name)))
        exact = cur.fetchall()
        if len(exact) == 1:
            return SupplierMatch(Outcome.EXACT, Candidate(*exact[0]))
        cur.execute(
            """
            SELECT id, name FROM suppliers
            WHERE tenant_id = %(t)s AND deleted_at IS NULL
              AND (similarity(normalized_name, %(q)s) >= %(threshold)s
                   OR normalized_name LIKE %(prefix)s OR %(q)s LIKE normalized_name || ' %%')
            ORDER BY similarity(normalized_name, %(q)s) DESC, name
            LIMIT %(n)s
            """,
            {"t": tenant_id, "q": wanted, "threshold": SIMILARITY_THRESHOLD, "prefix": wanted + " %", "n": MAX_CANDIDATES})
        found = tuple(Candidate(*row) for row in cur.fetchall())
    if len(found) == 1:
        return SupplierMatch(Outcome.ONE_SIMILAR, found[0], found)
    if len(found) > 1:
        return SupplierMatch(Outcome.SEVERAL, None, found)
    return SupplierMatch(Outcome.NONE)


MAX_DIRECTORY_FOR_THE_AGENT = 40   # OUR limit (no source): a franchise with more suppliers shows the 40 it uses most; the rest is still found by the exact and similar match of `resolve_supplier`


def directory_by_use(conn, tenant_id: int, limit: int = MAX_DIRECTORY_FOR_THE_AGENT) -> list[tuple[int, str]]:
    """`(id, name)` of the franchise's active suppliers, the ones with more operations first (then by name): what the register agent chooses among. Most used first because it is what people mean most often."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id, s.name FROM suppliers s
            WHERE s.tenant_id = %s AND s.deleted_at IS NULL
            ORDER BY (SELECT count(*) FROM operations o WHERE o.supplier_id = s.id AND o.tenant_id = s.tenant_id) DESC, s.name
            LIMIT %s
            """, (tenant_id, limit))
        return [(row[0], row[1]) for row in cur.fetchall()]


def list_suppliers(conn, tenant_id: int, limit: int = 10) -> tuple[Candidate, ...]:
    """The franchise's active suppliers, alphabetical, for when the person has to pick one and none was recognised."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, name FROM suppliers WHERE tenant_id = %s AND deleted_at IS NULL ORDER BY name LIMIT %s", (tenant_id, limit))
        return tuple(Candidate(*row) for row in cur.fetchall())

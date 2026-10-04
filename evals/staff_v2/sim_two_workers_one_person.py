"""Simulates two workers and ONE person who sends two messages while the first turn runs (document 25, «Proposal, not built»). Without a lock the two turns overlap; with
`pg_try_advisory_lock(tenant, person)` they do not. Uses the real `inbound` functions on the dev database (`STAFF_BOT_DEV_DATABASE_URL`); it creates its own tenant and person.
Run: `python evals/staff_v2/sim_two_workers_one_person.py`."""
import os
import sys
import threading
import time

import psycopg

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from staff_bot_v2 import inbound  # noqa: E402
import itertools  # noqa: E402
from staff_bot_v2.tests import _factories  # noqa: E402
from staff_bot_v2.tests._factories import make_salesperson, make_tenant  # noqa: E402

_factories._counter = itertools.count(int(time.time()) % 10_000_000 + 5_000_000)

DSN = os.environ["STAFF_BOT_DEV_DATABASE_URL"]
T0 = time.monotonic()


def now():
    return round(time.monotonic() - T0, 1)


def key_spaces():
    a = psycopg.connect(DSN, autocommit=True)
    b = psycopg.connect(DSN, autocommit=True)
    a.execute("SELECT pg_advisory_lock(911002)")           # the migration lock: one bigint (schema.py)
    results = {pair: b.execute("SELECT pg_try_advisory_lock(%s, %s)", pair).fetchone()[0] for pair in [(0, 911002), (911002, 0), (1, 1)]}
    same = b.execute("SELECT pg_try_advisory_lock(911002)").fetchone()[0]
    print("key spaces: the two-integer forms (0,911002), (911002,0), (1,1) are free while the bigint 911002 is held:", results, "| the SAME bigint is free:", same)
    a.close()
    b.close()


def run(use_lock: bool, turn_seconds: float = 5.0):
    setup = psycopg.connect(DSN)
    tenant = make_tenant(setup)
    person = make_salesperson(setup, tenant)
    setup.commit()
    log, lock = [], threading.Lock()
    stop = threading.Event()

    def worker(name):
        conn = psycopg.connect(DSN, autocommit=True)
        while not stop.is_set():
            for t, p in inbound.claim_expired_bursts(conn):
                if use_lock:
                    got = conn.execute("SELECT pg_try_advisory_lock(%s, %s)", (t, p)).fetchone()[0]
                    if not got:
                        conn.execute("INSERT INTO pending_bursts (tenant_id, vendedor_id, expires_at) VALUES (%s, %s, now() + interval '1 second') "
                                     "ON CONFLICT (tenant_id, vendedor_id) DO UPDATE SET expires_at = LEAST(pending_bursts.expires_at, EXCLUDED.expires_at)", (t, p))
                        with lock:
                            log.append((now(), name, "lock busy: burst put back"))
                        continue
                try:
                    batch = inbound.claim_batch(conn, t, p)
                    if not batch:
                        continue
                    start = now()
                    texts = [m["text"] for m in batch]
                    time.sleep(turn_seconds)                      # the turn: model calls
                    inbound.mark_processed(conn, [m["id"] for m in batch])
                    with lock:
                        log.append((start, name, f"TURN {texts} {start}..{now()}"))
                finally:
                    if use_lock:
                        conn.execute("SELECT pg_advisory_unlock(%s, %s)", (t, p))
            time.sleep(0.3)
        conn.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in ("A", "B")]
    for th in threads:
        th.start()
    sender = psycopg.connect(DSN, autocommit=True)
    inbound.receive_message(sender, tenant, person, "sim-1", "primero", window_seconds=1)
    time.sleep(3)                                                   # the first turn is running (it started at ~1s and lasts turn_seconds)
    inbound.receive_message(sender, tenant, person, "sim-2", "segundo", window_seconds=1)
    time.sleep(turn_seconds * 2 + 3)
    stop.set()
    for th in threads:
        th.join()
    turns = sorted(((s, n, d) for s, n, d in log if d.startswith("TURN")))
    print(f"\n=== {'WITH' if use_lock else 'WITHOUT'} the lock")
    for entry in sorted(log):
        print("  ", entry[1], entry[2])
    spans = []
    for s, n, d in turns:
        a, b = d.split(" ")[-1].split("..")
        spans.append((float(a), float(b), d))
    overlap = any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1))
    with psycopg.connect(DSN) as c:
        done = c.execute("SELECT count(*) FROM inbox WHERE tenant_id = %s AND processed_at IS NOT NULL", (tenant,)).fetchone()[0]
    print(f"   turns: {len(turns)}  overlap: {overlap}  messages processed: {done}/2")


if __name__ == "__main__":
    key_spaces()
    run(use_lock=False)
    run(use_lock=True)

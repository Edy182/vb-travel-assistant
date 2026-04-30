"""Nightly scraper-vs-portal vision judge.

Loops the most recent N conversations with supplier_results, finds the matching
debug screenshot per provider in static/, and feeds (screenshot, scraper JSON)
to scripts/vision_judge.judge_extraction() for the top-K hotels of each provider.

Outputs a JSON report to stdout. Exit code 2 if any P0 found — lets cron callers
gate alerts on real signal.

Designed to run either:
  - On the web service in production (has DB + static/ access locally)
  - Locally during development against DATABASE_PUBLIC_URL with a synced static/

Slack posting is intentionally delegated to the cron caller. The Tier 3 worker
already has SLACK_BOT_TOKEN; the cron prompt formats stdout into a Slack post.
Keeps this script focused.

Usage:
    python scripts/nightly_judge.py
    python scripts/nightly_judge.py --limit 3 --providers hoteldo,xiinbal --top-per-provider 2
    python scripts/nightly_judge.py --static-dir /app/static
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
except ImportError:
    pass

import psycopg2
import psycopg2.extras
import urllib.request
import tempfile

# Ensure sibling-script imports work whether run as `python scripts/nightly_judge.py`
# (where Python adds scripts/ to sys.path) OR as `python -m scripts.nightly_judge`
# from the repo root. Both paths now resolve `vision_judge`.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from vision_judge import judge_extraction  # noqa: E402


PROVIDER_NAMES = {
    "hoteldo": ["HotelDO", "hoteldo"],
    "xiinbal": ["Xiinbal", "xiinbal"],
    "travelinn": ["Travel Inn", "TravelInn", "travelinn"],
}
# Filename glob patterns the scrapers use, by provider. Verified against
# providers/hoteldo_agent.py + providers/xiinbal_scraper.py logging.
SCREENSHOT_PATTERNS = {
    "hoteldo": [
        # Tier 1 (legacy DOM scraper, HOTELDO_USE_AGENT=0) — single overwriting file:
        re.compile(r"debug_hoteldo_results\.png$"),
        # Tier 2 (Computer Use agent path) — timestamped variants:
        re.compile(r"debug_hoteldo_post_fix_(\d+)\.png$"),
        re.compile(r"debug_hoteldo_pre_agent_(\d+)\.png$"),
        re.compile(r"vps_debug_hoteldo_results\.png$"),
    ],
    "xiinbal": [
        re.compile(r"debug_xiinbal_results\.png$"),
        re.compile(r"qa_xiinbal_(?:fh3_03_results|p1_03_results|03_results)\.png$"),
        re.compile(r"debug_xiinbal_(\d+)\.png$"),
    ],
    "travelinn": [
        re.compile(r"debug_travelinn_results\.png$"),
        re.compile(r"debug_travelinn_(\d+)\.png$"),
    ],
}


def _db_url() -> str:
    return (
        os.getenv("DATABASE_URL")
        or os.getenv("DATABASE_PUBLIC_URL")
        or ""
    )


def fetch_recent_conversations(limit: int) -> list[dict]:
    """Most recent conversations that have supplier_results populated."""
    url = _db_url()
    if not url:
        raise RuntimeError(
            "DATABASE_URL / DATABASE_PUBLIC_URL not set in env."
        )
    sql = """
        SELECT session_id, tenant_id, data
        FROM conversations
        WHERE data ? 'supplier_results'
          AND data->'supplier_searched_at' IS NOT NULL
        ORDER BY (data->>'supplier_searched_at') DESC
        LIMIT %s
    """
    with psycopg2.connect(url) as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, (limit,))
            return [dict(r) for r in cur.fetchall()]


def find_screenshot(static_dir: Path, provider: str,
                    target_ts: Optional[float] = None,
                    max_age_s: int = 7200) -> Optional[Path]:
    """Find the most likely portal screenshot for `provider` on the LOCAL
    filesystem. See find_screenshot_remote for the HTTP-fetch path."""
    if not static_dir.exists():
        return None
    patterns = SCREENSHOT_PATTERNS.get(provider, [])
    candidates: list[tuple[float, Path]] = []
    for f in static_dir.iterdir():
        if not f.is_file():
            continue
        for pat in patterns:
            m = pat.search(f.name)
            if not m:
                continue
            # Embedded ts (epoch seconds) if the pattern captured one
            embedded_ts: Optional[float] = None
            if m.groups():
                try:
                    embedded_ts = float(m.group(1))
                except (ValueError, IndexError):
                    embedded_ts = None
            ts = embedded_ts if embedded_ts is not None else f.stat().st_mtime
            candidates.append((ts, f))
            break
    if not candidates:
        return None
    if target_ts is not None:
        # Closest to target, within max_age_s
        candidates.sort(key=lambda x: abs(x[0] - target_ts))
        ts, path = candidates[0]
        if abs(ts - target_ts) <= max_age_s:
            return path
        return None
    # No target — newest wins
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates[0][1]


def find_screenshot_remote(web_url: str, secret: str, provider: str,
                           target_ts: Optional[float] = None,
                           max_age_s: int = 7200,
                           tmp_dir: Optional[Path] = None) -> Optional[Path]:
    """Fetch the best-matching portal screenshot from the web service.

    Hits /api/internal/list-static (gated by WORKER_INTERNAL_SECRET) once
    per provider to enumerate matching files, picks the closest by ts (same
    rule as the local-fs path), then downloads it to a tmp file. Returns
    that tmp path, or None if nothing usable was found.
    """
    patterns = SCREENSHOT_PATTERNS.get(provider, [])
    if not patterns or not web_url:
        return None
    base = web_url.rstrip("/")
    headers = {"X-Internal-Secret": secret}

    candidates: list[tuple[float, str]] = []
    # Use a coarse glob from each pattern: turn the regex into a wildcard
    # by stripping anchors and replacing capture groups with '*'.
    seen_names: set[str] = set()
    for pat in patterns:
        # Pull the literal stem (before the first regex metacharacter)
        regex_str = pat.pattern
        # We send a generous glob to the server then re-filter client-side.
        m = re.match(r"^([\w]+)", regex_str)
        if not m:
            continue
        glob = f"{m.group(1)}*"
        try:
            req = urllib.request.Request(
                f"{base}/api/internal/list-static?pattern={glob}&limit=200",
                headers=headers,
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                listing = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            sys.stderr.write(f"[nightly_judge] list-static err for {glob}: {e}\n")
            continue
        for entry in listing:
            name = entry.get("name", "")
            if name in seen_names:
                continue
            m2 = pat.search(name)
            if not m2:
                continue
            seen_names.add(name)
            embedded_ts: Optional[float] = None
            if m2.groups():
                try:
                    embedded_ts = float(m2.group(1))
                except (ValueError, IndexError):
                    embedded_ts = None
            ts = embedded_ts if embedded_ts is not None else float(entry.get("mtime") or 0)
            candidates.append((ts, name))

    if not candidates:
        return None
    if target_ts is not None:
        candidates.sort(key=lambda x: abs(x[0] - target_ts))
        ts, name = candidates[0]
        if abs(ts - target_ts) > max_age_s:
            return None
    else:
        candidates.sort(key=lambda x: x[0], reverse=True)
        ts, name = candidates[0]

    # Download the chosen file to a tmp path.
    tmp_dir = tmp_dir or Path(tempfile.gettempdir())
    tmp_path = tmp_dir / f"voyage_judge_{provider}_{int(ts)}_{name}"
    try:
        urllib.request.urlretrieve(f"{base}/static/{name}", str(tmp_path))
    except Exception as e:
        sys.stderr.write(f"[nightly_judge] download err for {name}: {e}\n")
        return None
    return tmp_path


def _supplier_matches(supplier_field: str, provider: str) -> bool:
    if not supplier_field:
        return False
    return any(
        n.lower() == supplier_field.lower()
        for n in PROVIDER_NAMES.get(provider, [provider])
    )


def judge_one_quote(convo_data: dict, providers: list[str],
                    top_per_provider: int, static_dir: Path,
                    web_url: str = "", web_secret: str = "",
                    dry_run: bool = False) -> list[dict]:
    """Judge top-K hotels per provider for ONE conversation. Returns one
    verdict-record per (provider, hotel) judged.

    If web_url + web_secret are set, screenshots are fetched over HTTP
    from the web service's /api/internal/list-static endpoint instead of
    looked up on the local filesystem. Used by the nightly-judge sibling
    service which doesn't have access to web's local static/ dir.
    """
    sr = convo_data.get("supplier_results") or []
    searched_at_raw = convo_data.get("supplier_searched_at") or ""
    target_ts: Optional[float] = None
    # supplier_searched_at is ISO8601; convert to epoch
    try:
        from datetime import datetime
        target_ts = datetime.fromisoformat(searched_at_raw.replace("Z", "+00:00")).timestamp()
    except Exception:
        pass

    out: list[dict] = []
    for provider in providers:
        if web_url and web_secret:
            screenshot = find_screenshot_remote(
                web_url, web_secret, provider, target_ts=target_ts,
            )
        else:
            screenshot = find_screenshot(static_dir, provider, target_ts=target_ts)
        if not screenshot:
            out.append({
                "provider": provider,
                "skipped": "no matching screenshot in static/ (within 2h of search)",
                "session_id": convo_data.get("__session_id"),
            })
            continue

        provider_hotels = [
            h for h in sr if _supplier_matches(h.get("supplier", ""), provider)
        ][:top_per_provider]
        if not provider_hotels:
            out.append({
                "provider": provider,
                "skipped": "no top-N hotels from this provider in supplier_results",
            })
            continue

        for h in provider_hotels:
            if dry_run:
                verdict = {"dry_run": True, "would_judge": True}
            else:
                try:
                    verdict = judge_extraction(
                        str(screenshot),
                        h,
                        provider=provider,
                    )
                except Exception as e:
                    verdict = {"error": f"{type(e).__name__}: {e}"}
            out.append({
                "provider": provider,
                "hotel_name": h.get("hotel_name"),
                "rank": h.get("rank"),
                "screenshot": str(screenshot),
                "verdict": verdict,
            })
    return out


def post_to_slack(channel: str, summary: dict) -> bool:
    """Post a formatted summary to Slack via SLACK_BOT_TOKEN.

    Silent (no message) on clean runs (p0 == 0 AND p1 == 0). Posts a
    digest on any finding. Returns True on success.
    """
    token = os.environ.get("SLACK_BOT_TOKEN", "")
    if not token:
        sys.stderr.write("[nightly_judge] SLACK_BOT_TOKEN not set; skipping post\n")
        return False
    if summary["p0_count"] == 0 and summary["p1_count"] == 0 and summary["errors"] == 0:
        # Quiet success. Uncomment if you want a heartbeat post instead.
        return True
    try:
        from slack_sdk import WebClient
        client = WebClient(token=token)
    except ImportError:
        sys.stderr.write("[nightly_judge] slack_sdk not installed; skipping post\n")
        return False

    icon = "✅" if summary["p0_count"] == 0 else "🚨"
    lines = [
        f"{icon} *Nightly judge* — {summary['judged']} judged, "
        f"{summary['skipped']} skipped, {summary['errors']} errors "
        f"({summary['elapsed_s']}s, ${summary['cost_usd']})",
    ]
    if summary["p0_count"]:
        lines.append(f"\n*P0 findings ({summary['p0_count']}):*")
        for line in summary["p0"][:15]:
            lines.append(f"• {line}")
        if summary["p0_count"] > 15:
            lines.append(f"_…and {summary['p0_count'] - 15} more_")
    if summary["p1_count"]:
        lines.append(f"\n_P1 findings ({summary['p1_count']}, suppressed)_")
    text = "\n".join(lines)[:35000]  # Slack limit
    try:
        client.chat_postMessage(channel=channel, text=text)
        return True
    except Exception as e:
        sys.stderr.write(f"[nightly_judge] slack post err: {e}\n")
        return False


def aggregate(records: list[dict]) -> dict:
    """Roll up the per-record verdicts into a Slack-friendly summary."""
    p0 = []
    p1 = []
    skipped = 0
    judged = 0
    errors = 0
    cost = 0.0
    for r in records:
        if r.get("skipped"):
            skipped += 1
            continue
        v = r.get("verdict") or {}
        if v.get("error"):
            errors += 1
            continue
        judged += 1
        meta = v.get("_meta") or {}
        cost += float(meta.get("cost_usd") or 0)
        for d in v.get("discrepancies", []):
            label = (
                f"{r.get('provider')} #{r.get('rank') or '?'} "
                f"{(r.get('hotel_name') or '')[:40]} | "
                f"{d.get('field')}: scraper={d.get('scraper_value')} "
                f"vs portal={d.get('screenshot_value')} — {d.get('note', '')[:160]}"
            )
            sev = (d.get("severity") or "").upper()
            if sev == "P0":
                p0.append(label)
            elif sev == "P1":
                p1.append(label)
    return {
        "judged": judged, "skipped": skipped, "errors": errors,
        "p0_count": len(p0), "p1_count": len(p1),
        "p0": p0, "p1": p1,
        "cost_usd": round(cost, 4),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=3,
                    help="How many recent conversations to judge (default: 3)")
    ap.add_argument("--providers", default="hoteldo,xiinbal,travelinn",
                    help="Comma-sep providers to judge (default: all 3)")
    ap.add_argument("--top-per-provider", type=int, default=1,
                    help="How many top-ranked hotels per provider to judge (default: 1)")
    ap.add_argument("--static-dir", default=os.getenv("STATIC_DIR", "static"),
                    help="Where to look for portal screenshots locally "
                         "(default: ./static). Ignored when --web-url is set.")
    ap.add_argument("--web-url", default=os.getenv("WEB_URL", ""),
                    help="Base URL of the web service (e.g. "
                         "https://web-production-XXXX.up.railway.app). When set, "
                         "screenshots are fetched over HTTP via "
                         "/api/internal/list-static instead of local fs. "
                         "Required env on the cron sibling service.")
    ap.add_argument("--web-secret", default=os.getenv("WORKER_INTERNAL_SECRET", ""),
                    help="Shared secret for /api/internal/list-static; "
                         "must match WORKER_INTERNAL_SECRET on the web service.")
    ap.add_argument("--slack-channel", default=os.getenv("CRON_RESULT_CHANNEL", ""),
                    help="If set, post the summary to this Slack channel via SLACK_BOT_TOKEN. "
                         "Posts only when there are findings (silent on clean runs).")
    ap.add_argument("--dry-run", action="store_true",
                    help="Don't call the Anthropic API or post to Slack. Just resolve "
                         "screenshots + which hotels would be judged, and print the plan. "
                         "Useful for cheap iteration on prompt / patterns.")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    providers = [p.strip().lower() for p in args.providers.split(",") if p.strip()]
    static_dir = Path(args.static_dir)

    convos = fetch_recent_conversations(args.limit)
    print(f"[nightly_judge] fetched {len(convos)} recent conversations", file=sys.stderr)

    records: list[dict] = []
    t0 = time.time()
    for c in convos:
        data = c["data"] or {}
        data["__session_id"] = c["session_id"]
        per = judge_one_quote(
            data, providers, args.top_per_provider, static_dir,
            web_url=args.web_url, web_secret=args.web_secret,
            dry_run=args.dry_run,
        )
        for r in per:
            r["session_id"] = c["session_id"]
            r["tenant_id"] = c["tenant_id"]
        records.extend(per)
    summary = aggregate(records)
    summary["elapsed_s"] = round(time.time() - t0, 1)

    print(json.dumps({
        "summary": summary,
        "records": records,
    }, ensure_ascii=False, indent=2))

    if args.slack_channel and not args.dry_run:
        post_to_slack(args.slack_channel, summary)

    return 2 if summary["p0_count"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())

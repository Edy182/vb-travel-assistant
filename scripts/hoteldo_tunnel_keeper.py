"""
Run cloudflared pointing at the local HotelDO Flask service (port 8081) and
auto-push the tunnel URL to Railway's HOTELDO_VPS_URL every time it changes.

trycloudflare tunnels are ephemeral — the URL rotates on every reconnect (e.g.
after the laptop sleeps and wakes). Without this script, sleeping the laptop
means HotelDO goes dark until you manually grab the new URL and update
Railway. With it running, just leave this one process alive and HotelDO
stays reachable across sleep/wake cycles.

Usage:
    python scripts/hoteldo_tunnel_keeper.py

Requires:
    - cloudflared.exe at repo root (already in place)
    - RAILWAY_API_TOKEN + RAILWAY_{PROJECT,ENVIRONMENT,SERVICE}_ID in .env
    - Flask service (python vps/hoteldo_service.py) already running on :8081
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=True)

CF_EXE = PROJECT_ROOT / "cloudflared.exe"
LOCAL_URL = "http://localhost:8081"

RAIL_TOKEN = os.getenv("RAILWAY_API_TOKEN")
RAIL_PID = os.getenv("RAILWAY_PROJECT_ID")
RAIL_EID = os.getenv("RAILWAY_ENVIRONMENT_ID")
RAIL_SID = os.getenv("RAILWAY_SERVICE_ID")
MUTATION = "mutation variableUpsert($input: VariableUpsertInput!) { variableUpsert(input: $input) }"
# variableUpsert updates the stored config but does NOT restart running
# workers, so os.environ on Railway still holds the previous (dead) URL
# until the service redeploys. Trigger a redeploy of the latest
# deployment so the new URL takes effect immediately.
REDEPLOY_MUTATION = (
    "mutation serviceInstanceRedeploy($serviceId: String!, $environmentId: String!) {"
    " serviceInstanceRedeploy(serviceId: $serviceId, environmentId: $environmentId) }"
)

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def trigger_redeploy():
    """Kick a redeploy so the live workers pick up the new env var."""
    if not all([RAIL_TOKEN, RAIL_EID, RAIL_SID]):
        return
    try:
        resp = requests.post(
            "https://backboard.railway.app/graphql/v2",
            headers={"Authorization": f"Bearer {RAIL_TOKEN}",
                     "Content-Type": "application/json"},
            json={"query": REDEPLOY_MUTATION, "variables": {
                "serviceId": RAIL_SID, "environmentId": RAIL_EID}},
            timeout=30,
        )
        if resp.status_code == 200 and "errors" not in resp.json():
            print("[keeper] Railway redeploy triggered", flush=True)
        else:
            print(f"[keeper] Redeploy failed: {resp.status_code} {resp.text[:200]}", flush=True)
    except Exception as e:
        print(f"[keeper] Redeploy exc: {type(e).__name__}: {e}", flush=True)


def push_railway(url):
    if not all([RAIL_TOKEN, RAIL_PID, RAIL_EID, RAIL_SID]):
        print("[keeper] Railway env incomplete — cannot push URL. Set "
              "RAILWAY_API_TOKEN + *_ID in .env.", flush=True)
        return False
    for attempt in range(3):
        try:
            resp = requests.post(
                "https://backboard.railway.app/graphql/v2",
                headers={"Authorization": f"Bearer {RAIL_TOKEN}",
                         "Content-Type": "application/json"},
                json={"query": MUTATION, "variables": {"input": {
                    "projectId": RAIL_PID, "environmentId": RAIL_EID,
                    "serviceId": RAIL_SID,
                    "name": "HOTELDO_VPS_URL", "value": url}}},
                timeout=60,
            )
            if resp.status_code == 200 and "errors" not in resp.json():
                print(f"[keeper] Railway: HOTELDO_VPS_URL -> {url}", flush=True)
                trigger_redeploy()
                return True
            print(f"[keeper] Railway attempt {attempt+1} failed: "
                  f"{resp.status_code} {resp.text[:200]}", flush=True)
        except Exception as e:
            print(f"[keeper] Railway attempt {attempt+1} exc: "
                  f"{type(e).__name__}: {e}", flush=True)
        time.sleep(5)
    return False


def run_tunnel_once(current_url):
    """Run cloudflared, stream its output, push URL changes. Returns new
    current_url (possibly unchanged). Exits when cloudflared exits."""
    proc = subprocess.Popen(
        [str(CF_EXE), "tunnel", "--url", LOCAL_URL, "--no-autoupdate"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1,
    )
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        m = URL_RE.search(line)
        if m:
            url = m.group(0)
            if url != current_url:
                current_url = url
                push_railway(url)
    proc.wait()
    return current_url, proc.returncode


def main():
    if not CF_EXE.exists():
        print(f"[keeper] cloudflared.exe not found at {CF_EXE}", flush=True)
        sys.exit(1)

    # Quick pre-flight: Flask service reachable?
    try:
        r = requests.get(f"{LOCAL_URL}/health", timeout=3)
        if r.status_code != 200:
            print(f"[keeper] WARN: {LOCAL_URL}/health -> {r.status_code}. "
                  "Start Flask service (python vps/hoteldo_service.py) "
                  "in another terminal.", flush=True)
    except Exception:
        print(f"[keeper] WARN: {LOCAL_URL} not reachable. Start the Flask "
              "service (python vps/hoteldo_service.py) in another terminal.",
              flush=True)

    current_url = None
    while True:
        print("[keeper] Starting cloudflared…", flush=True)
        current_url, rc = run_tunnel_once(current_url)
        print(f"[keeper] cloudflared exited ({rc}). Restarting in 5s…",
              flush=True)
        time.sleep(5)


if __name__ == "__main__":
    main()

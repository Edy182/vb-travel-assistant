"""
Minimal HotelDO scraper service — runs on a Mexican VPS.

Exposes:
    POST /search      — body: quote_request JSON → returns scraper results
    POST /cookies     — body: {"cookies_b64": "..."} → updates cookie file
    GET  /health      — returns {"ok": true, "logged_in": bool}

Runs the existing providers/hoteldo_scraper.py on this machine (Mexican IP)
so HotelDO doesn't reject our session. Railway calls this service when it
needs HotelDO results.

Auth: shared secret in Authorization header. Set VPS_AUTH_TOKEN env var
on both the VPS and on Railway.
"""

import base64
import json
import os
import sys
import time
from functools import wraps
from pathlib import Path

from flask import Flask, request, jsonify

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=True)
except ImportError:
    pass

from providers.hoteldo_scraper import search_hoteldo_scraper, COOKIES_PATH

app = Flask(__name__)
AUTH_TOKEN = os.getenv("VPS_AUTH_TOKEN", "")


def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not AUTH_TOKEN:
            return jsonify({"error": "VPS_AUTH_TOKEN not configured"}), 500
        header = request.headers.get("Authorization", "")
        if header != f"Bearer {AUTH_TOKEN}":
            return jsonify({"error": "Unauthorized"}), 401
        return f(*args, **kwargs)
    return decorated


@app.route("/health", methods=["GET"])
def health():
    cookies_exist = COOKIES_PATH.exists()
    cookie_age_hours = 0
    if cookies_exist:
        cookie_age_hours = (time.time() - COOKIES_PATH.stat().st_mtime) / 3600
    return jsonify({
        "ok": True,
        "service": "hoteldo-vps",
        "cookies_present": cookies_exist,
        "cookie_age_hours": round(cookie_age_hours, 1),
    })


@app.route("/search", methods=["POST"])
@require_auth
def search():
    try:
        quote_request = request.json or {}
        max_results = int(request.args.get("max_results", 10))
        t0 = time.time()
        result = search_hoteldo_scraper(quote_request, max_results=max_results)
        result["vps_time"] = round(time.time() - t0, 1)
        return jsonify(result)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({
            "source": "hoteldo",
            "results": [],
            "errors": [f"VPS error: {str(e)[:200]}"],
        }), 500


@app.route("/cookies", methods=["POST"])
@require_auth
def update_cookies():
    try:
        data = request.json or {}
        b64 = data.get("cookies_b64", "")
        if not b64:
            return jsonify({"error": "Missing cookies_b64"}), 400
        decoded = base64.b64decode(b64)
        COOKIES_PATH.write_bytes(decoded)
        return jsonify({"ok": True, "bytes": len(decoded)})
    except Exception as e:
        return jsonify({"error": str(e)[:200]}), 500


@app.route("/debug-screenshot", methods=["GET"])
@require_auth
def debug_screenshot():
    from flask import send_file
    name = request.args.get("name", "debug_hoteldo_results.png")
    if "/" in name or ".." in name:
        return jsonify({"error": "invalid name"}), 400
    path = PROJECT_ROOT / "static" / name
    if not path.exists():
        return jsonify({"error": f"not found: {name}"}), 404
    return send_file(path, mimetype="image/png")


@app.route("/debug-file", methods=["GET"])
@require_auth
def debug_file():
    from flask import send_file
    name = request.args.get("name", "debug_hoteldo_packages.html")
    if "/" in name or ".." in name:
        return jsonify({"error": "invalid name"}), 400
    path = PROJECT_ROOT / "static" / name
    if not path.exists():
        return jsonify({"error": f"not found: {name}"}), 404
    return send_file(path, mimetype="text/plain; charset=utf-8")


if __name__ == "__main__":
    port = int(os.getenv("PORT", 8081))
    app.run(host="0.0.0.0", port=port)

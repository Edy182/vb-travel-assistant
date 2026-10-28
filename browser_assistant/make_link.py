# -*- coding: utf-8 -*-
"""Prints the one-tap search link for the extension, to test it without the Voyage server (which will build these links later).

Example:
  python browser_assistant/make_link.py --agency ag00098279-hoteldo --mode hotels --destination Cancun --in 2026-11-12 --out 2026-11-17
"""
import argparse
import base64
import json


def link(agency, request):
    token = base64.urlsafe_b64encode(json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    return f"https://{agency}.e-agencias.com/#v={token}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--agency", required=True, help="the subdomain of the agency's portal, e.g. ag00098279-hoteldo")
    ap.add_argument("--mode", choices=["hotels", "packages"], default="hotels")
    ap.add_argument("--destination", required=True)
    ap.add_argument("--origin", default="Ciudad de Mexico", help="only used for packages")
    ap.add_argument("--in", dest="check_in", required=True, help="YYYY-MM-DD")
    ap.add_argument("--out", dest="check_out", required=True, help="YYYY-MM-DD")
    ap.add_argument("--adults", type=int, default=2)
    ap.add_argument("--children", default="", help="ages, comma separated")
    a = ap.parse_args()
    ages = [int(x) for x in a.children.split(",") if x.strip()]
    print(link(a.agency, {"mode": a.mode, "destination": a.destination, "origin": a.origin, "checkIn": a.check_in, "checkOut": a.check_out, "adults": a.adults, "childAges": ages}))

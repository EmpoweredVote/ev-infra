#!/usr/bin/env python3
"""Check the security headers each EV front end sends (security audit 2026-12, F6-03).

Usage:
  python3 scripts/check-headers.py            # the 16 live sites, then the control
  python3 scripts/check-headers.py URL ...    # chosen addresses only

The control serves a bare local page with no security headers and checks it too.
It must come out with every header MISSING. If it does not, the checker is broken
and its answers for the live sites mean nothing, so the script exits 2.

Exit codes: 0 = every live site has HSTS, framing blocked and a CSP; 1 = at least
one does not; 2 = the control failed.
"""
import http.server
import sys
import threading
import urllib.request

SITES = [
    "https://empowered.vote/",
    "https://compass.empowered.vote/",
    "https://essentials.empowered.vote/",
    "https://profile.empowered.vote/",
    "https://accounts.empowered.vote/",
    "https://civicspaces.empowered.vote/",
    "https://ctc.empowered.vote/",
    "https://badges.empowered.vote/",
    "https://listening.empowered.vote/",
    "https://quests.empowered.vote/",
    "https://fallacyfinders.empowered.vote/",
    "https://focusedcommunities.empowered.vote/",
    "https://otr.empowered.vote/",
    "https://readrank.empowered.vote/",
    "https://financials.empowered.vote/",
    "https://ev-context.empowered.vote/",
]

NAMES = [
    "content-security-policy",
    "content-security-policy-report-only",
    "strict-transport-security",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ev-header-check/1"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return {k.lower(): v for k, v in r.headers.items()}


def verdict(h):
    csp = h.get("content-security-policy", "")
    framing = h.get("x-frame-options", "").upper() in ("DENY", "SAMEORIGIN") or "frame-ancestors" in csp
    return {
        "hsts": "strict-transport-security" in h,
        "framing blocked": framing,
        "csp": bool(csp),
    }


def report(url, h):
    v = verdict(h)
    ok = all(v.values())
    print(f"{'OK  ' if ok else 'FAIL'} {url}")
    for n in NAMES:
        print(f"       {n}: {h.get(n, 'MISSING')[:110]}")
    print(f"       -> " + ", ".join(f"{k}: {'yes' if x else 'NO'}" for k, x in v.items()))
    return v


def control():
    class Bare(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<p>control</p>")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Bare)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/"
    print("CONTROL (a bare page; every header must be MISSING):")
    v = report(url, fetch(url))
    srv.shutdown()
    return not any(v.values())


def main():
    urls = sys.argv[1:] or SITES
    failing = 0
    for u in urls:
        try:
            v = report(u, fetch(u))
            failing += 0 if all(v.values()) else 1
        except Exception as e:  # noqa: BLE001 - report and count, never hide
            print(f"FAIL {u}\n       fetch error: {e}")
            failing += 1
    print()
    if not control():
        print("CONTROL FAILED: the bare page was reported as protected. Do not trust the results above.")
        return 2
    print(f"\n{len(urls) - failing} of {len(urls)} sites have HSTS, framing blocked and a CSP.")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Check the security headers each EV front end sends (security audit 2026-12, F6-03).

Usage:
  python3 scripts/check-headers.py            # the 16 live sites, then the controls
  python3 scripts/check-headers.py URL ...    # chosen addresses only

A site passes when it sends HSTS, blocks framing, and ENFORCES a script policy: an
enforced Content-Security-Policy whose script-src (or default-src, if script-src is
absent) does not allow inline script. A report-only policy does not count, because it
blocks nothing.

'unsafe-inline' is ignored by browsers when the same directive also lists a nonce or a
hash, so such a directive counts as strict. A Next.js static export (On the Record)
cannot list per-page hashes in a header, so its header keeps 'unsafe-inline' and a
<meta http-equiv="Content-Security-Policy"> in each page carries the hashes. Both
policies apply, so the page passes when the header allows inline script but the meta
policy in the HTML does not.

Three controls run on a local server after the live sites. Each must get the stated
verdict, or the checker is broken and its answers mean nothing (exit 2):
  bare        no headers at all                       -> every check NO
  weak        HSTS, DENY, script-src 'unsafe-inline'  -> script policy NO
  meta-strict header 'unsafe-inline' + strict <meta>  -> script policy yes

Exit codes: 0 = every live site passes; 1 = at least one does not; 2 = a control failed.
"""
import http.server
import re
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
    """Return (headers, body). Headers map a lower-case name to a LIST of values,
    because a site may send the same header twice (two CSPs both apply)."""
    req = urllib.request.Request(url, headers={"User-Agent": "ev-header-check/2"})
    with urllib.request.urlopen(req, timeout=20) as r:
        h = {}
        for k, v in r.headers.items():
            h.setdefault(k.lower(), []).append(v)
        return h, r.read(400_000).decode("utf-8", "replace")


def directives(policy):
    out = {}
    for part in policy.split(";"):
        words = part.strip().split()
        if words:
            out.setdefault(words[0].lower(), words[1:])
    return out


def script_sources(policy):
    d = directives(policy)
    return d.get("script-src", d.get("default-src"))


def strict_scripts(policy):
    """True when this policy forbids inline script (None/False otherwise)."""
    src = script_sources(policy)
    if src is None:
        return False
    if any(s in ("*", "https:", "http:", "data:", "'unsafe-eval'") for s in src):
        return False
    if "'unsafe-inline'" not in src:
        return True
    return any(s.startswith(("'nonce-", "'sha256-", "'sha384-", "'sha512-")) for s in src)


def meta_policies(body):
    tags = re.findall(r"<meta\b[^>]*http-equiv=[\"']?content-security-policy[^>]*>", body, re.I)
    return [m.group(1) for t in tags if (m := re.search(r"content=\"([^\"]*)\"", t, re.I))]


def verdict(h, body):
    csps = h.get("content-security-policy", [])
    xfo = " ".join(h.get("x-frame-options", [])).upper()
    framing = xfo in ("DENY", "SAMEORIGIN") or any("frame-ancestors" in c for c in csps)
    script = any(strict_scripts(c) for c in csps + meta_policies(body))
    return {
        "hsts": "strict-transport-security" in h,
        "framing blocked": framing,
        "csp": bool(csps),
        "script policy": script,
    }


def report(url, h, body):
    v = verdict(h, body)
    ok = all(v.values())
    print(f"{'OK  ' if ok else 'FAIL'} {url}")
    for n in NAMES:
        for val in h.get(n, ["MISSING"]):
            print(f"       {n}: {val[:110]}")
    for m in meta_policies(body):
        print(f"       <meta> csp: {m[:110]}")
    print("       -> " + ", ".join(f"{k}: {'yes' if x else 'NO'}" for k, x in v.items()))
    return v


CONTROLS = {
    "bare": ({}, "<p>control</p>"),
    "weak": (
        {
            "Strict-Transport-Security": "max-age=31536000",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'",
        },
        "<p>control</p>",
    ),
    "meta-strict": (
        {
            "Strict-Transport-Security": "max-age=31536000",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'",
        },
        "<html><head><meta http-equiv=\"Content-Security-Policy\" "
        "content=\"script-src 'self' 'sha256-AAAA'\"></head><body>control</body></html>",
    ),
}

EXPECT = {
    "bare": lambda v: not any(v.values()),
    "weak": lambda v: v["hsts"] and v["framing blocked"] and v["csp"] and not v["script policy"],
    "meta-strict": lambda v: all(v.values()),
}


def controls():
    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            headers, body = CONTROLS[self.path.strip("/")]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            for k, val in headers.items():
                self.send_header(k, val)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    good = True
    for name in CONTROLS:
        url = f"http://127.0.0.1:{srv.server_port}/{name}"
        print(f"CONTROL {name}:")
        v = report(url, *fetch(url))
        if not EXPECT[name](v):
            print(f"       CONTROL {name} got the wrong verdict.")
            good = False
    srv.shutdown()
    return good


def main():
    urls = sys.argv[1:] or SITES
    failing = 0
    for u in urls:
        try:
            v = report(u, *fetch(u))
            failing += 0 if all(v.values()) else 1
        except Exception as e:  # noqa: BLE001 - report and count, never hide
            print(f"FAIL {u}\n       fetch error: {e}")
            failing += 1
    print()
    if not controls():
        print("A CONTROL FAILED: the checker cannot tell a protected page from an unprotected one. "
              "Do not trust the results above.")
        return 2
    print(f"\n{len(urls) - failing} of {len(urls)} sites have HSTS, framing blocked and an enforced script policy.")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())

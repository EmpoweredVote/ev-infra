# /// script
# dependencies = []
# ///
"""Did migrations-only commits to ev-accounts actually avoid triggering builds?

`render.yaml` gives the 14 services that watch `backend/**` an
`ignoredPaths: [backend/migrations/**, backend/scripts/**]` filter. check-live.py
proves that setting is LIVE. This proves it WORKS: it classifies every commit in a
range and checks whether the migrations-only ones produced any auto-deploy.

    uv run scripts/check-build-suppression.py <ev-accounts-repo> <baseline-sha> [tip]
    uv run scripts/check-build-suppression.py C:/EV-Accounts 035aca3

Exit 0 = every migrations-only commit produced zero builds; 1 = at least one built;
2 = inconclusive (no migrations-only commit in the range — NOT a pass).

🔴 Only `trigger == "new_commit"` counts as a build. A hand deploy (`trigger == "api"`,
from `curl POST /deploys` or the dashboard) attaches to whatever commit was current
when it ran, so counting it would blame an unrelated commit for a deploy a human
asked for. Seven crons now deploy deliberately, so hand deploys are routine; without
this split the check cries wolf. It did exactly that on 2026-12-09.

VALIDATE IT BEFORE TRUSTING A PASS: run it over a range that ENDS BEFORE the filter
was merged. A broken query also returns zero and looks like success. Over the
pre-filter window it must report every migrations-only commit as built:

    uv run scripts/check-build-suppression.py C:/EV-Accounts 6f01b0e d0c4e1c
    -> 11 tested | 0 zero-build | 11 built anyway   (correct for a PRE-fix range)
"""
import json, os, re, subprocess, sys, urllib.request

IGNORED_PREFIXES = ("backend/migrations/", "backend/scripts/")
WATCHED_PATHS = ["backend/**"]

if len(sys.argv) < 3:
    sys.exit(__doc__)
REPO, BASE = sys.argv[1], sys.argv[2]
TIP = sys.argv[3] if len(sys.argv) > 3 else "origin/master"

# Same convention as check-live.py: key from ~/.render/cli.yaml, never printed.
try:
    cli = open(os.path.expanduser("~/.render/cli.yaml")).read()
    key = re.search(r"^\s*key:\s*\"?([^\"\s]+)", cli, re.M).group(1)
except Exception:
    key = os.environ.get("RENDER_API_KEY")
    if not key:
        sys.exit("No API key: need ~/.render/cli.yaml or RENDER_API_KEY.")


def api(path):
    req = urllib.request.Request(
        "https://api.render.com/v1" + path, headers={"Authorization": f"Bearer {key}"}
    )
    return json.load(urllib.request.urlopen(req))


def git(*args):
    return subprocess.run(
        ["git", "-C", REPO, *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def classify(sha):
    """migrations-only = touches backend/, but nothing outside the ignored prefixes."""
    files = [f for f in git("show", "--name-only", "--format=", sha, "--", "backend/").split("\n") if f]
    if not files:
        return "no-backend", files
    outside = [f for f in files if not f.startswith(IGNORED_PREFIXES)]
    return ("builds" if outside else "migrations-only"), files


git("fetch", "origin", "--quiet")
shas = [s for s in git("rev-list", "--reverse", f"{BASE}..{TIP}").split("\n") if s]
if not shas:
    print(f"No commits between {BASE} and {TIP}. Nothing to judge - this is NOT a pass.")
    sys.exit(2)

# Discover the watched services rather than trusting a cached list.
# NOTE: buildFilter is TOP-LEVEL on the service object, not under serviceDetails.
services = []
for e in api("/services?limit=100"):
    s = e["service"]
    if "ev-accounts" not in (s.get("repo") or ""):
        continue
    if (s.get("buildFilter") or {}).get("paths") == WATCHED_PATHS:
        services.append((s["name"], s["id"]))
print(f"{len(services)} services watch backend/**; {len(shas)} commits in {BASE}..{TIP}\n")

auto, manual = {}, {}
for name, sid in services:
    for e in api(f"/services/{sid}/deploys?limit=100"):
        d = e["deploy"]
        sha = (d.get("commit") or {}).get("id", "")[:9]
        (auto if d.get("trigger") == "new_commit" else manual).setdefault(sha, []).append(name)

tested = built = 0
for sha in shas:
    kind, files = classify(sha)
    short, subj = sha[:9], git("log", "-1", "--format=%s", sha)[:58]
    hits, hand = auto.get(short, []), manual.get(short, [])
    if kind != "migrations-only":
        print(f"  {kind:<14} {short} {len(hits)} build(s)  {subj}")
        continue
    tested += 1
    ok = not hits
    built += 0 if ok else 1
    print(f"  {'OK   ZERO BUILDS' if ok else 'FAIL BUILT     '} {short} {len(hits)} build(s)  {subj}")
    print(f"       files: {', '.join(files)[:200]}")
    if hand:
        print(f"       note: {len(hand)} MANUAL (trigger=api) deploy(s) here - a human asked for"
              f" these, NOT a filter failure: {', '.join(hand)}")
    for h in hits[:4]:
        print(f"       -> auto-deployed by {h}")

print(f"\n=== migrations-only tested: {tested} | zero-build: {tested - built} | built anyway: {built} ===")
if not tested:
    print("VERDICT: INCONCLUSIVE - no migrations-only commit in this range. Not a pass.")
    sys.exit(2)
if built:
    print("VERDICT: the filter is NOT suppressing builds.")
    sys.exit(1)
print("VERDICT: the filter WORKS - every migrations-only commit produced zero builds.")

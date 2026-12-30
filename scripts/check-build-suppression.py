# /// script
# dependencies = []
# ///
"""Did migrations-only commits to ev-accounts actually avoid triggering builds?

`render.yaml` gives the 14 services that watch `backend/**` an
`ignoredPaths: [backend/migrations/**, backend/scripts/**,
backend/data/source-store/**, ...]` filter (full list: render.yaml). check-live.py
proves that setting is LIVE. This proves it WORKS: it classifies every commit in a
range and checks whether the migrations-only ones produced any auto-deploy.

    uv run scripts/check-build-suppression.py <ev-accounts-repo> <baseline-sha> [tip]
    uv run scripts/check-build-suppression.py C:/EV-Accounts d944f224c

The baseline is an EV-ACCOUNTS commit, never an ev-infra one. Current baseline:
d944f224c (2026-12-09T23:23Z), moved forward from d0c4e1c on 2026-12-10.

Exit 0 = every migrations-only commit produced zero builds; 1 = at least one built;
2 = inconclusive - no migrations-only commit in the range, or the range starts before
the evidence window. Neither is a pass.

THE EVIDENCE WINDOW IS WHY THE BASELINE HAS TO KEEP MOVING. The deploys API returns
100 records per service. Once a commit is older than a service's oldest visible deploy,
its builds have aged out: it scores zero whether or not it built. This script measures
that floor itself and refuses to return 0 for a range that starts before it.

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

That control window is FIXED. Never move it forward with the baseline - its job is to
keep failing. It is itself on the clock: on 2026-12-10 it still began only +4.3h inside
the evidence window. When it finally ages out the script says WINDOW TOO SHALLOW and
exits 2 instead of reporting a tidy zero. Every ordinary run carries a live control
anyway: the code commits in range must show builds.
"""
import calendar, json, os, re, subprocess, sys, time, urllib.request

# "migrations-only" below means: every backend/ file in the commit is under one of these.
# The backend/data/ entries joined on 2026-12-30 (source-store first, the rest later that
# day), so use a baseline LATER than both merges: before them, such commits did build, and
# would be reported as failures.
IGNORED_PREFIXES = ("backend/migrations/", "backend/scripts/", "backend/data/source-store/",
                    "backend/data/county-banners/", "backend/data/in-county-deep-dive/", "backend/data/in-municipal-deep-dive/",
                    "backend/data/legislative-service/", "backend/data/legislatures/", "backend/data/office-since/", "backend/data/transition-tracker/")
# `backend/data/*.json` is ignored too, but only at the top level of backend/data/.
IGNORED_TOP_JSON = re.compile(r"backend/data/[^/]+\.json")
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
    outside = [f for f in files if not (f.startswith(IGNORED_PREFIXES) or IGNORED_TOP_JSON.fullmatch(f))]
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

auto, manual, floors = {}, {}, []
for name, sid in services:
    deploys = api(f"/services/{sid}/deploys?limit=100")
    if len(deploys) >= 100:
        # A full page means this service's history is TRUNCATED: it can only vouch for
        # commits after its oldest visible deploy.
        floors.append((min(d["deploy"]["createdAt"] for d in deploys), name))
    for e in deploys:
        d = e["deploy"]
        sha = (d.get("commit") or {}).get("id", "")[:9]
        (auto if d.get("trigger") == "new_commit" else manual).setdefault(sha, []).append(name)


def epoch(stamp):
    """Render's createdAt -> UTC seconds. Offsets differ, so compare numbers, not text."""
    return calendar.timegm(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))


# The evidence window is only as deep as the SHALLOWEST service: one service that
# cannot see a commit is enough to turn a zero into a lie.
range_start = int(git("show", "-s", "--format=%ct", shas[0]))
floor = max(floors) if floors else None
if floor:
    margin = (range_start - epoch(floor[0])) / 3600
    where = f"{margin:.1f}h inside it" if margin > 0 else f"{-margin:.1f}h BEFORE it"
    print(f"evidence window: shallowest floor {floor[0][:19]}Z ({floor[1]});"
          f" range starts {where}\n")
else:
    margin = None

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
    # Seeing a build is positive evidence, and a shallow window cannot fake one.
    print("VERDICT: the filter is NOT suppressing builds.")
    sys.exit(1)
if margin is not None and margin <= 0:
    # A zero only means something if those builds would still be visible. Checked
    # LAST, so a real failure is still reported as a failure.
    print("VERDICT: INCONCLUSIVE - WINDOW TOO SHALLOW. The range starts before the"
          " oldest deploy\nthat service can still show, so its builds have aged out"
          " of the 100-record API page\nand this zero proves NOTHING. Move the"
          " baseline forward and re-run.")
    sys.exit(2)

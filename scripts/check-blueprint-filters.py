# /// script
# dependencies = ["pyyaml"]
# ///
"""Can one commit to ev-accounts still rebuild every backend service?

#35 put `ignoredPaths: [backend/migrations/**, backend/scripts/**]` on every service
watching `backend/**`, taking one commit from 14 builds to 7. Nothing stopped that
being deleted again, and the regression is invisible: it shows up as a slow rise in
the bill, not as a failure.

    uv run scripts/check-blueprint-filters.py render.yaml

A service with a `rootDir` outside backend/ is exempt from needing `paths`: Render
only builds it when that directory changes. Verified 2026-12-10 against the
`ev-accounts` admin static site (rootDir: admin) - its last 10 deploys each touched
admin/, and it has not deployed since the last admin/ commit, through dozens of
backend ones.

Static. No API key, no network, no secrets - so it runs while you edit the blueprint,
and it cannot rot. It answers a different question from its neighbours:
  check-live.py                - did a change to the file actually reach Render?
  check-build-suppression.py   - is the filter really stopping builds? (needs the API)
  this script                  - is the file itself still correct?

Exit 0 = clean, 1 = violations, 2 = a CONTROL failed, meaning the checker is broken
and nothing it printed can be trusted.
"""
import sys

import yaml

REQUIRED = {"backend/migrations/**", "backend/scripts/**"}
WATCHED = ["backend/**"]
REPO = "ev-accounts"


def _svc(name, repo=f"https://github.com/EmpoweredVote/{REPO}", rootDir=None, **bf):
    s = {"name": name, "type": "cron"}
    if repo is not None:
        s["repo"] = repo
    if rootDir is not None:
        s["rootDir"] = rootDir
    if bf:
        s["buildFilter"] = {k: v for k, v in bf.items() if v is not None}
    return s


BOTH = ["backend/migrations/**", "backend/scripts/**"]

# (name, blueprint spec, must_be_flagged). These ARE the tests: this repo has no
# pytest and no tests/ directory, following check-headers.py.
CONTROLS = [
    ("good", {"services": [_svc("ok", paths=WATCHED, ignoredPaths=BOTH)]}, False),
    ("deleted", {"services": [_svc("bare", paths=WATCHED)]}, True),
    ("partial", {"services": [_svc("half", paths=WATCHED,
                                   ignoredPaths=["backend/migrations/**"])]}, True),
    ("sidestep", {"services": [_svc("sneaky", paths=["backend/src/**"],
                                    ignoredPaths=BOTH)]}, True),
    ("no_filter", {"services": [_svc("unfiltered")]}, True),
    ("ignored_only", {"services": [_svc("no-paths", ignoredPaths=BOTH)]}, True),
    ("nested", {"projects": [{"name": "p", "environments": [
        {"name": "prod", "services": [_svc("buried", paths=WATCHED)]}]}]}, True),
    ("unrelated", {"services": [_svc("app", paths=["app/**"])]}, False),
    ("other_repo", {"services": [_svc(
        "compass", repo="https://github.com/EmpoweredVote/CompassV2",
        ignoredPaths=BOTH)]}, False),
    ("no_repo", {"services": [_svc("orphan", repo=None)]}, False),
    ("root_dir", {"services": [_svc("admin-site", rootDir="admin")]}, False),
    ("root_backend", {"services": [_svc("api", rootDir="backend")]}, True),
]


def services(spec):
    """Every service in the file: the projects tree AND the top-level list.

    All 14 watched services are top-level today. A walker that reads only
    `services:` would pass on the real file while guarding nothing, so the
    projects tree is walked first and on purpose.
    """
    out = []
    for proj in spec.get("projects") or []:
        for env in (proj or {}).get("environments") or []:
            out += [s for s in ((env or {}).get("services") or []) if isinstance(s, dict)]
    out += [s for s in (spec.get("services") or []) if isinstance(s, dict)]
    return out


def violations(spec):
    """One readable line per thing wrong with the blueprint. Empty list = clean."""
    found = []
    for s in services(spec):
        if REPO not in (s.get("repo") or ""):
            continue
        name = s.get("name", "<unnamed>")
        bf = s.get("buildFilter") or {}
        paths = bf.get("paths") or []
        root = (s.get("rootDir") or "").strip("/")
        if not paths:
            if root and not root.startswith("backend"):
                # Render only builds a service with a rootDir when that directory
                # changes, so this one is already scoped and needs no paths filter.
                continue
            found.append(f"{name}: no buildFilter.paths and no rootDir to stand in for"
                         f" one - it rebuilds on EVERY commit to {REPO}, which is worse"
                         " than a wrong filter")
            continue
        if not any("backend" in p for p in paths):
            continue
        if paths != WATCHED:
            found.append(f"{name}: paths {paths} is not {WATCHED} - a non-standard"
                         " spelling sidesteps this rule and the next reader's eye")
        missing = sorted(REQUIRED - set(bf.get("ignoredPaths") or []))
        if missing:
            found.append(f"{name}: watches {WATCHED} but ignoredPaths is missing"
                         f" {', '.join(missing)} - every migration would rebuild it")
    return found


def controls():
    """Run the rule over known-bad and known-good specs. False = do not trust a pass."""
    good = True
    for name, spec, must_flag in CONTROLS:
        found = violations(spec)
        if bool(found) != must_flag:
            want = "a violation" if must_flag else "no violation"
            print(f"  CONTROL {name}: WRONG VERDICT - expected {want}, got {found or 'none'}")
            good = False
        else:
            print(f"  CONTROL {name}: ok ({'flagged' if found else 'clean'})")
    return good


def describe(s):
    """How this one service reads to the rule - the SAME rule, never a second copy."""
    if REPO not in (s.get("repo") or ""):
        return "--", "other repo"
    paths = (s.get("buildFilter") or {}).get("paths") or []
    root = (s.get("rootDir") or "").strip("/")
    if violations({"services": [s]}):
        return "FAIL", f"paths {paths or 'absent'}"
    if any("backend" in path for path in paths):
        return "OK", "backend/** with both ignoredPaths"
    if not paths:
        return "--", f"rootDir {root}/ - Render only builds it when that changes"
    return "--", f"paths {paths} - not a backend watcher"


def main():
    if not controls():
        print()
        print("A CONTROL FAILED: the checker cannot tell a blueprint that kept the"
              " filter from one that lost it.")
        print("Nothing below would mean anything. Fix the checker.")
        return 2
    print(f"  {len(CONTROLS)} controls passed - the rule can still fail, so a clean"
          " result below means something.")
    print()

    # Default like check-headers.py does, so a bare run in the repo root works.
    path = sys.argv[1] if len(sys.argv) > 1 else "render.yaml"
    spec = yaml.safe_load(open(path, encoding="utf-8"))
    watched = 0
    for s in services(spec):
        mark, why = describe(s)
        watched += 1 if mark == "OK" else 0
        print(f"  {mark:<4}  {s.get('name', '<unnamed>'):<34} {why}")

    found = violations(spec)
    print()
    for v in found:
        print(f"  VIOLATION  {v}")
    if found:
        print()
        print(f"{len(found)} violation(s). One commit to {REPO} would rebuild more than"
              " it should.")
        return 1
    print(f"{watched} {REPO} services watch {WATCHED[0]}, and every one of them ignores"
          " migrations and scripts.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Static guard on render.yaml's build filters

Approved design + implementation plan. Chris approved the design on 2026-12-09 and
chose Native execution. Nothing in this file has been built yet.

---

# Part 1 — Design (APPROVED)

**Why.** #35 cut one commit from 14 builds to 7 by adding `ignoredPaths` to every
service watching `backend/**`. Nothing stops that being deleted, or a fifteenth cron
being added without it, and the regression is invisible — it shows up as a slow rise in
the bill, not as a failure. `check-live.py` compares the file to live Render, so it
tells you the drift *stuck*; it never says the file itself became wrong.

**Goals.** Catch three regressions in review: `ignoredPaths` deleted from a backend
service; a new ev-accounts backend service added without it; a path spelled to sidestep
the rule (`backend/src/**`). No API key, no network, no secrets — so it cannot rot, and
it runs locally while editing the blueprint.

**Non-goals.** Not the behavioural check (`check-build-suppression.py` already does
that, and needs the API). Not a guard on `autoDeployTrigger` — those are deliberate
per-service choices that legitimately change, as #37 did. Not branch protection.

**Anti-goal.** A check that passes for the wrong reason. It must be unable to go green
on a blueprint that has lost the filter.

**Approach chosen.** New `scripts/check-blueprint-filters.py` + a workflow.
Rejected: folding into `check-headers.py` (a live-site security checker, not a YAML
parser); into `check-live.py` (would drag the Render API key into a check whose value is
not needing one); inlining in the workflow YAML (not runnable locally, which is where
you want it when editing the blueprint).

**The rule.** For every service in the file — both the `projects:` tree and top-level
`services:` — whose repo is `ev-accounts`: if any `buildFilter.paths` entry mentions
`backend`, require `paths == ["backend/**"]` *and* `ignoredPaths` to contain both
`backend/migrations/**` and `backend/scripts/**`. 14 services pass today;
`empowered-vote-app` (`paths: [app/**]`) is untouched.

**Decided by Claude, flagged to Chris and not objected to:** an ev-accounts service with
no `buildFilter.paths` at all also fails. That is strictly worse than the sidestep — it
rebuilds on every commit to the whole repo — so letting it through would leave the
bigger hole open. Cost: any new ev-accounts service must declare a filter.

**Self-test.** Like `check-headers.py`'s controls, the script runs its rule against
synthetic bad specs and exits 2 if it fails to reject any. A green result means the rule
can still fail.

**Trigger.** `pull_request` + `push` to `main`, every PR, no `paths:` filter — so it
stays eligible to become a required check later. Reports only; merges are not blocked.

**Left to the builder.** Output format and exact wording.

---

# Part 2 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to
> implement this plan task-by-task (Chris chose Native execution). Steps use checkbox
> (`- [ ]`) syntax for tracking.

**Goal:** A static check that fails when `render.yaml` loses the `ignoredPaths` filter
that keeps one ev-accounts commit from rebuilding every backend service.

**Architecture:** One pure function over the parsed blueprint returns a list of
violation strings; `main` runs built-in controls first, then the real file. A GitHub
workflow runs it on every PR and push to main. No network, no API key, no secrets.

**Tech Stack:** Python via `uv run` with an inline `# /// script` dependency block
(pyyaml), matching `scripts/check-live.py`. GitHub Actions, `ubuntu-latest`,
`astral-sh/setup-uv`.

**Spec:** Part 1 of this file.

**Repo / branch:** `C:/ev-infra`, branch `chore/blueprint-filter-guard`, already created
off `origin/main` and pushed. This plan file is its first commit.

## Global Constraints

- Script path: `scripts/check-blueprint-filters.py`. Invocation:
  `uv run scripts/check-blueprint-filters.py render.yaml`.
- Required ignored paths, exact strings: `backend/migrations/**`, `backend/scripts/**`.
- The watched-service spelling, exact: `paths == ["backend/**"]`.
- Repo match: `"ev-accounts" in (service.get("repo") or "")`.
- Exit codes: `0` clean, `1` violations found, `2` a control failed (the checker is
  broken and its answers mean nothing).
- Printed output is ASCII only — this runs in a Windows console where em-dashes render
  as `?`. (Learned the hard way in #38.)
- The repo has no pytest and no `tests/`. **Do not add one.** The built-in controls are
  the tests, following `check-headers.py`.
- 14 services in the current `render.yaml` must pass; `empowered-vote-app`
  (`paths: [app/**]`) and `compass-frontend` (other repo) must not be flagged.
- `uv` is installed on this machine; bare `python` is NOT. Always `uv run`.

## Review Focus

- **Services nested under `projects:` are skipped.** All 14 watched services are
  top-level today, so a walker that only reads top-level `services:` passes on the real
  file while guarding nothing. Covered by control `nested` in Task 1.
- **`ignoredPaths` present but incomplete.** Dropping one of the two entries is the
  likeliest hand-edit regression and must fail, not pass. Covered by control `partial`.
- **`buildFilter` present with `ignoredPaths` but no `paths`.** Equivalent risk to no
  filter at all, and must not slip through the `any("backend" in p)` branch. Covered by
  control `ignored_only`.
- **A service with no `repo` key.** Must be skipped without raising, so one odd entry
  cannot crash the guard into a non-verdict. Covered by control `no_repo`.
- **Exit code 2 swallowed by CI.** A broken checker must fail the job, not report green.
  Covered by the workflow assertion step in Task 2.

---

### Task 1: The checker and its controls

**Files:**
- Create: `scripts/check-blueprint-filters.py`

**Interfaces:**
- Produces: `violations(spec: dict) -> list[str]` — takes a parsed `render.yaml`,
  returns one human-readable string per violation, empty when clean. Task 2 calls only
  the script, not this function.

- [ ] **Step 1: Write the failing controls**

In the script, a module-level `CONTROLS` list of `(name, spec_dict, should_fail: bool)`
and a `controls() -> bool` that runs `violations()` over each and returns False if any
verdict is wrong. Each spec is a minimal blueprint dict. Required cases and expected
verdicts:

```python
("good",         paths ["backend/**"] + both ignoredPaths,              False)
("deleted",      paths ["backend/**"], no ignoredPaths,                 True)
("partial",      paths ["backend/**"], ignoredPaths migrations only,    True)
("sidestep",     paths ["backend/src/**"] + both ignoredPaths,          True)
("no_filter",    repo ev-accounts, no buildFilter at all,               True)
("ignored_only", repo ev-accounts, ignoredPaths but no paths,           True)
("nested",       same as "deleted" but under projects[].environments[].services[], True)
("unrelated",    repo ev-accounts, paths ["app/**"],                    False)
("other_repo",   repo CompassV2, ignoredPaths only, no paths,           False)
("no_repo",      service with no repo key at all,                       False)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run scripts/check-blueprint-filters.py render.yaml`
Expected: FAIL — `NameError`/`TypeError` from `violations` not existing yet.

- [ ] **Step 3: Implement `violations(spec: dict) -> list[str]`**

Walk both `spec["projects"][*]["environments"][*]["services"]` and `spec["services"]`.
For each service where `"ev-accounts" in (s.get("repo") or "")`:

```
paths = (s.get("buildFilter") or {}).get("paths") or []
if not paths                     -> violation: builds on every commit, no paths filter
elif any("backend" in p for p in paths):
    if paths != ["backend/**"]   -> violation: non-standard spelling sidesteps the rule
    missing = REQUIRED - set(ignoredPaths or [])
    if missing                   -> violation: naming each missing entry
```

Every violation string names the service and what is wrong. Treat missing keys as
empty; never raise on a malformed service.

- [ ] **Step 4: Implement `main()`**

Run `controls()` first. If a control fails, print which one and `sys.exit(2)`. Otherwise
parse `sys.argv[1]`, print one line per service checked and one per violation, print the
count, and exit `1` if any violation else `0`.

- [ ] **Step 5: Verify all three exit paths**

```bash
uv run scripts/check-blueprint-filters.py render.yaml ; echo "exit=$?"   # expect 0, 14 pass
```
Then temporarily delete `ignoredPaths` from one service, re-run (expect `exit=1` naming
that service), and restore with `git checkout -- render.yaml`.

- [ ] **Step 6: Commit**

```bash
git add scripts/check-blueprint-filters.py
git commit -m "chore(scripts): fail when a backend service loses its ignoredPaths filter"
```

---

### Task 2: CI wiring and the README section

**Files:**
- Create: `.github/workflows/blueprint.yml`
- Modify: `README.md` — new section before "Checking the file against live Render"

**Interfaces:**
- Consumes: `scripts/check-blueprint-filters.py` from Task 1, invoked as
  `uv run scripts/check-blueprint-filters.py render.yaml`.

- [ ] **Step 1: Write the workflow**

`name: blueprint`, triggers `pull_request:` and `push: {branches: [main]}` with **no
`paths:` filter**, so the check stays eligible to become a required status check later.
One job on `ubuntu-latest`: `actions/checkout`, `astral-sh/setup-uv`, then the script.
No `secrets:` anywhere in the file. NOTE: ev-infra has no `.github/` directory at all
today — this is its first workflow.

- [ ] **Step 2: Assert CI cannot swallow a failure**

The script step must carry no `continue-on-error`, no `|| true`, and no `|` pipe (a pipe
reports the exit of the last command, not the script).

Run: `grep -nE "continue-on-error|\|\| true|\| " .github/workflows/blueprint.yml`
Expected: no match on the line that runs the script.

- [ ] **Step 3: Write the README section**

Insert before `## Checking the file against live Render`, titled
`## The build filter cannot be quietly removed`. Cover, from Part 1: why (#35 cut 14
builds to 7 and nothing stopped it being deleted); the three regressions caught; the
rule in one sentence; that it needs no API key and runs locally; that `check-live.py`
answers a different question (did drift stick) and `check-build-suppression.py` a third
(is the money actually saved); and that the controls mean a green result still proves
the rule can fail. State the non-goal: it does not guard `autoDeployTrigger`, because
those are deliberate per-service choices that legitimately change.

- [ ] **Step 4: Verify locally**

Run: `uv run scripts/check-blueprint-filters.py render.yaml` — expect exit 0.
Run: `node -e "require('C:/EV-CompassV2/node_modules/js-yaml').load(require('fs').readFileSync('.github/workflows/blueprint.yml','utf8'))"`
— expect no output (valid YAML).

- [ ] **Step 5: Commit, push, open the PR**

```bash
git add .github/workflows/blueprint.yml README.md
git commit -m "ci: run the blueprint filter guard on every PR"
```

- [ ] **Step 6: Confirm the workflow actually ran green on the PR**

Run: `gh pr checks <n>` — expect the `blueprint` check present and passing. A workflow
added in a PR must be observed running; do not report success from the file alone.

---

## Standing rules that apply to this work

- **Check the migration number before merging.** `git fetch --all` first, inspect the
  diff for migrations, say out loud what was found. (This change has none, but the rule
  is unconditional.)
- Render settings change only through a PR to ev-infra; Render syncs `main`
  automatically. This change does not touch `render.yaml`, so the sync is inert.
- Attribution: commits end with `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`;
  PR bodies end with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

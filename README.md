# ev-infra

`render.yaml` here describes every Render service Empowered Vote runs: 30
services and 2 environment groups in workspace `tea-d69tn76mcj7s738vmt10`.
It is a Render Blueprint ([spec](https://render.com/docs/blueprint-spec)).

**Status: LINKED.** Since 2026-11-07 this file is Render Blueprint
`exs-dbn7hgjrjlhs739nnekg` (branch `main`, file `render.yaml`, auto-sync on),
under ev-cto decision 0037. Every merge to `main` syncs to Render. This repo is
public: it holds no secret values.

## Working with it

- **This file is the source of truth.** Change Render only through a PR here.
  A sync overwrites any dashboard edit that conflicts with this file, so a
  quick fix made in the dashboard is silently undone later.
- **Env var values stay in the dashboard.** Every env var is listed by name
  with `sync: false`. Render keeps the value already set and never reads one
  from here. Never put a value in this file. To add a variable, add its name
  here with `sync: false`, then set the value in the dashboard.
- **Retiring a service:** remove it here and merge, then delete it in the
  dashboard. Order matters: a service deleted in the dashboard but still in
  this file is **recreated** on the next sync. Removing it from the file alone
  does not delete it, and it does not trigger a sync either: Render counts a
  removal as "no changes", so no sync runs and the Blueprint keeps listing the
  service until it is deleted. Once it is out of the file on `main`, deleting
  it is safe (seen with `civic-spaces-slice-assignment`, #4, 2026-11-09).
- **Renaming a service:** Render matches services by name. Rename in the
  dashboard and here in the same change, or the sync creates a new service.

## One commit to ev-accounts is fourteen builds

**Sixteen services in this file point at the `ev-accounts` repo. Fourteen of them
build on every commit that touches `backend/**`** — `ev-accounts-api` plus the
thirteen `ev-jobs-*` crons. Render has no notion of a shared build, so the same
commit is compiled fourteen separate times.

Measured over the deploy history from 2026-12-05 onward:

| services that built one commit | commits |
|---|---|
| 15 | 3 |
| **14** | **268** |
| 13 | 1 |

**This matters most for the crons, because a cron does not need a build per
commit — it needs one before its next run.** `ev-jobs-ocpf` is scheduled
`0 4 1 * *`: it runs once a month. Between 1 and 9 December 2026 it was rebuilt
336 times and ran once. Five of the thirteen crons ran exactly once in that
window and were each rebuilt more than 300 times.

Before adding a cron, or widening a build filter, know that the cost is
multiplied by every other service watching the same paths.

`ev-jobs-legiscan` carried no `buildFilter` at all until 2026-12-09 — 372 builds
against 336 for its filtered neighbours over the same window. It has one now,
redundant while its auto-deploy is off but kept so restoring auto-deploy cannot
restore the bug with it.

### Migrations, scripts and data no service reads do not trigger a build

The fourteen `backend/**` services also carry:

```yaml
    buildFilter:
      paths:
        - backend/**
      ignoredPaths:
        - backend/migrations/**
        - backend/scripts/**
        - backend/data/source-store/**
        - backend/data/*.json
        - backend/data/county-banners/**
        - backend/data/in-county-deep-dive/**
        - backend/data/in-municipal-deep-dive/**
        - backend/data/legislative-service/**
        - backend/data/legislatures/**
        - backend/data/office-since/**
        - backend/data/transition-tracker/**
```

A build is triggered when at least one changed file matches `paths` and is **not**
matched by `ignoredPaths` — ignoring a path takes precedence over including it.
So a commit touching a migration *and* `backend/src` still builds; one touching
only migrations does not. None of them is needed by a running service:

- **`backend/migrations/**`** is SQL applied out of band. There is no
  `preDeployCommand` anywhere in this file and no migration step in any
  `buildCommand`, so a deploy has never been what applies a migration.
- **`backend/scripts/**`** is outside `backend/tsconfig.json`'s
  `rootDir: ./src`, so it is never compiled into `dist`. Every cron runs
  `dist/jobs/run.js <name>`; none invokes it.
- **`backend/data/source-store/**`** (added 2026-12-30) is saved stance research:
  JSON records that only `backend/scripts/` reads and writes. Nothing in
  `backend/src` names it. From 23 to 30 December 2026, 278 of the 372 commits that
  triggered a build changed only this folder.
- **The other eight `backend/data/` entries** (added 2026-12-30) are research records
  and the baselines of our own checks. Only `backend/scripts/` and people use them.
  `*.json` covers files directly in `backend/data/`, not in its subfolders. From 23
  to 30 December 2026, 36 of the 109 commits that would still have triggered a
  build touched nothing else.

The first two were worth it on their own: **128 of the 361 commits touching `backend/**` in
December 2026 — 35% — touched only these two directories**, and each one was
rebuilding fourteen services.

#### The rest of `backend/data/**` must never be added to that list

It looks like the same kind of directory and it is not. **It is read at run time
from the built image**, so excluding it would leave a cron running against a
stale copy with nothing to show for it:

| file | reads |
|---|---|
| `src/lib/openstates/crosswalk.ts` | `backend/data/bill-history/session-crosswalk.tsv` |
| `src/lib/legiscan/diskHistory.ts` | `backend/data/bill-history/legiscan-corrections.tsv` |
| `src/lib/localRecord/refresh.ts` | `backend/data/local-record/<city>/names.json` |
| `src/lib/essentialsLegislativeService.ts` | `backend/data/local-record/cities.json` |
| `src/lib/coverageService.ts` | `backend/data/coverage/*.yaml` |
| `src/lib/officeholderProfiles.ts` | `backend/data/officeholder-profiles/follow-up.json` |
| `src/lib/recordTopics/` | `backend/data/record-topics/` |

The `backend/data/` entries in the list above are the exceptions, because no service
reads them. **If code in `backend/src` ever starts to read one, remove it from
`ignoredPaths` first**, here and in `REQUIRED` in `scripts/check-blueprint-filters.py`. Otherwise the service
keeps the copy from its last build until the next code commit, and nothing fails. The ev-accounts test
`backend/src/lib/ignoredBuildFolders.test.ts` holds a copy of this list and fails on such
a read: change both.

The tempting wider filter — "skip anything outside `backend/src`" — would cover
63% of December's commits instead of 35%, and would silently break
`ev-jobs-legiscan`. Before widening a filter, check what the service reads at
run time, not just what it compiles.

### Seven crons deploy deliberately, not on every commit

`ev-jobs-ocpf`, `ev-jobs-la-county-netfile`, `ev-jobs-reach-report`,
`ev-jobs-pac-career-weekly`, `ev-jobs-legiscan` and `ev-jobs-trivia-pipeline` carry
`autoDeployTrigger: 'off'`. Each runs weekly or monthly, and each was being
rebuilt more than 300 times per single run.

`ev-jobs-trivia-election-detection` carries it too, for a different reason — it runs
*daily*, but it is dormant. See "`ev-jobs-trivia-election-detection` is a generator,
and it is dormant" below.

**The trade is explicit: they now run whatever code they were last deployed
with.** A fix to one of these jobs does not reach production until someone
deploys it. Deploy before the next run — the dashboard's **Manual Deploy →
Deploy latest commit**, or:

```bash
curl -X POST -H "Authorization: Bearer $RENDER_API_KEY" \
  https://api.render.com/v1/services/<cron-id>/deploys
```

If a job of this group is changed and nobody deploys it, it runs stale on its
next schedule and `ev-jobs-job-health` will not catch it: that alarm checks
whether a job ran, not which commit it ran. Deploying is the only guard.

The remaining six crons run hourly or daily and keep `autoDeployTrigger:
commit`, because the window in which they would run stale is the same window
in which nobody would notice.

### `ev-jobs-trivia-pipeline` is SUSPENDED, and the blueprint cannot say so

Suspended on 2026-12-09. **Render has no suspend/pause field for a service in
`render.yaml`**, so this state lives only in Render and in comments. A blueprint
sync will not restore it and cannot revert it — there is nothing for it to
conflict with — but it also means `git` is not the source of truth here. If you
resume the job, delete the comment on it and this section.

**Why it was paused — measured, not assumed:**

| | |
|---|---|
| distinct signed-in humans who have ever played | **5** |
| questions answered, all time | **458** |
| questions generated, all time / last 30 days | 10,803 / 888 |
| active pool | 3,291 |

The pool is roughly **24× larger than everything ever consumed**, and grows faster
than it is played. More questions cannot be what limits adoption, so the spend —
every run calls Anthropic and OpenAI — buys nothing until there is an audience.

Guest play is **not recorded anywhere**: `trivia.player_stats` and
`trivia.bobit_progress` are both keyed on `user_id`. So "maybe guests play and we
cannot see it" is a gap in the product, not in the measurement, and no analytics
work closes it.

**To resume:**

```bash
curl -X POST -H "Authorization: Bearer $RENDER_API_KEY" \
  https://api.render.com/v1/services/crn-dain8nuk1f9s738t6gs0/resume
```

Resuming deploys the latest commit, which also clears the staleness that
`autoDeployTrigger: 'off'` leaves behind. The 3,291 active questions do not
expire, so nothing is lost by leaving it off.

### `ev-jobs-trivia-election-detection` is a generator, and it is dormant

This job (`0 11 * * *`) is **still running** and should stay that way. An earlier
note in this file called it "a detector, not a generator". **That was wrong**, and it
is why the cron was waved through in #33 without anyone checking its cost:
`backend/src/trivia/cron/electionDetection.ts` calls `generateElectionQuestions`,
which calls Anthropic.

It generates only for races with `questions_generated = false` *and* an election date
inside the next 60 days. `trivia.election_races` holds exactly one row — Mayor,
Bloomington IN, election 2026-11-03, already generated — so every run is one indexed
`SELECT` returning nothing, and has been since early November. **Zero model calls per
day, today.** Suspending it would save nothing.

Rows appear **only when a human adds one** through the admin UI
(`backend/src/trivia/routes/admin.ts:1814`). Nothing populates that table automatically, so
this is a human-triggered generator with a delay, dormant between elections.

**Do not suspend it.** There is no model spend to save, and a suspension is invisible
in git (see the `ev-jobs-trivia-pipeline` section above) — the worst property for a
job that must work months from now. Somebody would add a race, wait, and get silence.

**It gets `autoDeployTrigger: 'off'` instead.** Its real cost was builds: ~1.2
build-minutes on every commit to `backend/**`, roughly $4–6/month after the
migrations-and-scripts filter. That is blueprint-native, visible in git, and it meets
#33's own test — a human is in the loop when their code changes. Stale code on a day
with no pending race does nothing, and the only day it matters is a day a human is
already acting. **Deploy it when you add a race.**

### Static sites: filter by exception, not by inclusion

`compass-frontend` uses `buildFilter.ignoredPaths` rather than `paths`. For a
service whose app is the **repo root**, an inclusion list has to name every
root-level config, and the day someone adds one it silently stops reaching
production. A path left off `ignoredPaths` still deploys, so the worst case is
a build you meant to skip. Use `paths` where the service is one subdirectory of
a monorepo, as the ev-accounts services do, `ignoredPaths` where it is not, and
**both together** where that subdirectory also holds files the service never
runs — see "Migrations, scripts and data no service reads do not trigger a build" above.

## Layout

- `projects` → `Empowered Vote` → `Production`: the 20 services that sit in
  that Render project today.
- Top-level `services`: the 13 `ev-jobs-*` cron jobs. They belong to no
  project on Render, and this file keeps it that way.
- `envVarGroups`: `ev-jobs-shared` (linked to all 13 crons) and
  `EV-NoServices` (linked to nothing).
- Each service names its own `repo:` and `branch:`, so one file covers all
  ten app repos.

## Checking that the build filter actually suppresses builds

`check-live.py` proves a setting is **live**. It cannot prove the setting **works**.
For the `ignoredPaths` filter those are different claims, and the second one is the
one that saves money:

```bash
uv run scripts/check-build-suppression.py C:/EV-Accounts d944f224c
```

It classifies every commit in the range and reports whether the migrations-only ones
produced any auto-deploy. Exit 0 = all suppressed, 1 = at least one built, 2 =
inconclusive — either no migrations-only commit in range, or a range that starts
outside the evidence window. Neither is **a pass**.

**The baseline is an `ev-accounts` commit, and it has to keep moving.** The deploys API
returns 100 records per service; once a commit is older than a service's oldest visible
deploy, its builds have aged out and it scores zero whether or not it built. The script
measures that floor, prints the margin, and refuses to return 0 for a range starting
before it — so a stale baseline now fails loudly instead of passing quietly. When it
does, move to a recent code commit that still leaves two or three migrations-only
commits after it.

Current baseline **`d944f224c`** (2026-12-09T23:23Z), moved forward from `d0c4e1c` on
2026-12-10: in one run, 3 migrations-only commits at 0 builds and 2 code commits at 7
builds each — so the command carries its own control.

**Validate it before you trust a pass.** A broken query also returns zero and looks
like success, so run it over a range that *ends before* the filter was merged. It must
report every migrations-only commit as built:

```bash
uv run scripts/check-build-suppression.py C:/EV-Accounts 6f01b0e d0c4e1c
# => 11 tested | 0 zero-build | 11 built anyway    (measured 2026-12-09)
```

That control window is **fixed** — never move it forward with the baseline, because its
job is to keep failing. It is itself on the clock: on 2026-12-10 it still started only
+4.3h inside the evidence window, and once it ages out the script will say `WINDOW TOO
SHALLOW` and exit 2 rather than report a tidy zero. In the meantime every ordinary run
carries a live control of its own — the code commits in range must show builds, and if
the query ever broke they would read zero too.

🔴 **Only `trigger == "new_commit"` counts as a build.** A hand deploy (`trigger ==
"api"`) attaches to whatever commit was current when it ran. Counting those blames an
unrelated commit for a deploy a human asked for — and now that seven crons deploy
deliberately, hand deploys are routine. An earlier version of this check lacked the
split and reported a false failure on 2026-12-09, charging a `backend/scripts/`-only
commit with a build that was a manual deploy of `ev-jobs-trivia-election-detection`.
The general form of that mistake: **a checker that counts effects and infers cause
from timing will blame the tool for your own actions.**

## The build filter cannot be quietly removed

#35 took one commit to `backend/**` from 14 builds down to 7 by giving every service
that watches it `ignoredPaths: [backend/migrations/**, backend/scripts/**]`. Nothing
stopped that being deleted again, and nothing would have told you: the regression does
not fail, it just shows up as a slow rise in next month's bill.

```bash
uv run scripts/check-blueprint-filters.py render.yaml
```

It catches three things in review: `ignoredPaths` deleted from a backend service, a new
ev-accounts backend service added without it, and a path spelled to sidestep the rule
(`backend/src/**` instead of `backend/**`). The rule, in one sentence: for every
ev-accounts service — in the `projects:` tree **and** the top-level `services:` list —
if any `buildFilter.paths` entry mentions `backend`, then `paths` must be exactly
`["backend/**"]` and `ignoredPaths` must contain both required entries.

A service with **no** `paths` filter fails too. That is strictly worse than a sidestep,
because it rebuilds on every commit to the whole repo. The exception is a service with a
`rootDir` outside `backend/`: Render only builds those when that directory changes, so
they are already scoped. `ev-accounts` (the admin static site, `rootDir: admin`) is the
one in the file today, and it is exempt for that reason — verified against its deploy
history, not assumed.

`rootDir` is therefore a **second build filter that `render.yaml` never declares as
one**, which is why the check matches it as a path rather than as a string: `./backend`,
`backend/`, `Backend` and `.` are all inside backend and all still require the filter,
while `backendless/` is a different directory and does not. Render's own blueprint docs
write root directories as `./frontend`, so a service copied from their examples would
otherwise have slipped straight out of the rule.

**No API key, no network, no secrets.** That is the point: it runs on your machine while
you are editing the blueprint, and it cannot rot the way a check with a credential does.
Three scripts here answer three different questions, and it is worth keeping them apart:

| | question |
|---|---|
| `check-blueprint-filters.py` | is the file itself still correct? |
| `check-live.py` | did what the file says actually reach Render? |
| `check-build-suppression.py` | are builds really being suppressed? (needs the API) |

Nineteen controls — known-good and known-bad blueprints — run before the real file, and
the script exits 2 if any of them gets the wrong verdict. So a green result is not just
"no violations found"; it is also "the rule can still fail". A checker that has quietly
stopped being able to fail is the one outcome worse than no checker.

**It does not guard `autoDeployTrigger`.** Those are deliberate per-service choices that
legitimately change — #37 turned one off on purpose — and a guard on them would cry wolf
at correct work. It also does not block merges: `.github/workflows/blueprint.yml` runs it
on every PR and on pushes to `main`, and reports.

## Checking the file against live Render

```bash
uv run scripts/check-live.py render.yaml
```

It reads the API key from `~/.render/cli.yaml` (never printed), re-fetches
every service, and compares repo, branch, root dir, auto-deploy, build
filter, build/start commands, publish path, plan, region, schedule, instance
count, health check, previews, subdomain policy, routes, headers, custom
domains, env var **names**, env group links and project membership. It never
reads env var values.

```bash
render blueprints validate render.yaml
```

checks the file against Render's schema and the workspace.

## What this file cannot hold

These live settings have no Blueprint field. Render keeps them as they are,
but they are invisible here:

- **Suspended state.** Three services are suspended: `focused-communities`,
  `empowered-validation-quests`, `civic-trivia-backend`. Check Render's change
  preview to confirm a sync does not resume or redeploy them.
- **Env var values and secret files** (by design).
- **Static site build plan** (`starter` on all 15 static sites; it is the
  default).
- **Web service build cache** (`no-cache`), failure notifications
  (`default`) and open ports (detected by Render).
- **`www.empowered.vote`.** Render adds the `www` redirect itself when the
  apex `empowered.vote` is listed, so the file lists only the apex.

## How it was linked (2026-11-07)

Render's preview showed "associate" for all 28 services and both env groups,
and one change: on-the-record's start command set to empty (a static site
never runs one). After the first sync, `scripts/check-live.py` matched live
Render on every checked field, and the four suspended services stayed
suspended.

The preview is the safety check for every future change too: on a PR here,
anything beyond the intended setting is a reason to stop.

# Personal Software Factory

Ideas go in one end as voice notes and come out the other as tested code.
People set direction and review; agents do the rest.

| Station | Input | Output | Status |
|---|---|---|---|
| 0. Signal | User feedback (email, calls, outreach replies) | Scored proposal you `/approve` | **Built** |
| 1. Intake | Rambling voice note | `specs/NNNN-slug.md` | **Built**, with hands-free inbox |
| 2. Planning | Ready spec | `plans/NNNN-slug.md` + `.json` | **Built** |
| 3. Build | Task | Code + tests on a branch, one PR | **Built** |
| 4. Inspection | Open PR | Merged, or flagged to you | **Built** |

## How it runs

One workflow, `.github/workflows/factory.yml`, runs the whole line every 30
minutes from 12:00 to 05:59 UTC (about 4-5am to 10pm US Pacific), and whenever
a note lands in `inbox/`:

0. **gate**: stop here if the factory is paused
1. **intake**: score user feedback and collect your approvals, pull ideas and answers from Slack, turn notes into specs, plan ready specs
2. **checks** then **inspect**: test open factory PRs without secrets, then merge the safe ones
3. **build**: build the next ready task (only if one is ready)

Jobs that have nothing to do are skipped, which keeps a private repo inside
GitHub's free 2,000 Actions minutes a month. Widen the cron if you want more.

It's a CI/CD pipeline with an AI dev team in front: intake, planning and build
write the code; inspection is the CI gate; merging is the delivery.

## Intake

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...      # or: ant auth login

# Turn a note into a spec (file or stdin)
python -m factory.intake new inbox/my-idea.txt
echo "so I want a thing that..." | python -m factory.intake new

# Answer the spec's open questions; it revises the spec in place
python -m factory.intake answer specs/0001-my-idea.md "Phone only. Yes, offline."
```

Each spec has a goal, who it's for, must-haves, nice-to-haves, out of scope,
a "done when" checklist, assumptions, and at most three open questions.
`status: needs-answers` means questions are pending; `status: ready` means
planning can pick it up. The original note is kept in the spec, so it can
always be redrafted.

The prompt lives in `factory/prompts/intake.md`. Tune it there.

## Hands-free inbox

Drop a file in `inbox/` and a GitHub Action turns it into a spec:

- `inbox/<anything>.txt` or `.md` becomes a new spec.
- `inbox/answers/0001.txt` holds your answers to spec 0001's open questions;
  the spec is revised in place.

The Action commits the spec and deletes the inbox file. If a note fails, its
file stays in the inbox and the next run retries it.

Ways to get a note in without typing:
- **Slack**: post in the factory channel (see below).
- **Talk to Claude** (voice mode): "add this to the factory inbox: ..." and it
  commits the transcript to `inbox/`.
- **Phone shortcut**: dictate, then create the file with the GitHub API
  (`PUT /repos/{owner}/{repo}/contents/inbox/<name>.txt`).
- **GitHub mobile app**: add a file in `inbox/`.

One-time setup: add an `ANTHROPIC_API_KEY` secret under the repo's
Settings → Secrets and variables → Actions. To run locally instead:
`python -m factory.intake inbox`.

## Planning

When a spec is `status: ready`, the planner breaks it into ordered tasks.
Each task is one small PR with its own tests and acceptance checks.

```bash
python -m factory.plan specs/0001-my-idea.md
python -m factory.plan --ready    # every ready spec that has no plan yet
```

The same GitHub Action runs this right after intake.

**Merge rules** (in `factory/policy.py`; the code decides, not the model):
- Tasks with green tests auto-merge.
- A task waits for you if it touches auth, secrets, payments, data deletion,
  a new dependency, infra/CI/cloud resources, or outside services (email,
  messages, posts), or if it is estimated over 200 changed lines.
- Every task carries a hard dollar cap ($5 by default) and a limit of 5
  grade-and-revise rounds for the build station.

Projects are built under `projects/<slug>/` in this repo for now.

## Slack

Post an idea as a new message in the factory channel. Within about 30 minutes:

1. The message gets an :inbox_tray: reaction (collected).
2. The spec lands in `specs/`, and the bot replies in your thread with a link
   and any open questions.
3. Reply in that thread to answer. Your reply gets :inbox_tray:, and the spec is revised.
4. When the spec is ready, the plan is posted in the same thread, with the
   tasks that wait for you.

No server: the Factory workflow polls the channel every 30 minutes
(`factory/slack.py`, standard library only).

One-time setup:
1. Create a Slack app at api.slack.com/apps. Under OAuth & Permissions, add bot
   scopes `channels:history`, `chat:write`, `reactions:write` (and
   `groups:history` if the channel is private). Install it to your workspace.
2. Create a channel (say `#factory`) and `/invite` the app.
3. In the repo's Settings → Secrets and variables → Actions:
   - secret `SLACK_BOT_TOKEN`: the app's `xoxb-…` bot token
   - variable `SLACK_CHANNEL_ID`: the channel's ID (channel details → bottom)
   - variable `SLACK_ALLOWED_USERS`: your Slack member ID (profile → ⋯ → Copy
     member ID). Only these users' messages are collected.

Scheduled runs only happen on the default branch, so this starts once merged.
Without the Slack settings, the Slack steps skip themselves.

**Note:** this repo is public, so every spec and plan, including the original
idea text, is public too.

## Build

An Anthropic-hosted agent builds one task at a time (`factory/build.py`):

1. On each pass of the line, after inspection, the build step picks the next task whose earlier tasks are merged (one at a time per plan).
2. It starts a hosted agent session with a copy of the repo. The agent builds
   the task on `factory/<plan>-task-<n>`, runs the tests and pushes the branch.
3. A grader checks the work against the task's acceptance list and the factory
   rules (tests pass, under 200 lines, nothing unrelated), and the agent revises
   until it passes, up to 5 rounds. The verdict is advice: inspection decides.
4. If the branch was pushed, the Action opens the PR, labelled `factory:auto` or `factory:review`.

Each session has a hard **$5 cap** enforced by the platform (`factory/policy.py`).
A task with no pushed branch is retried once, then marked `failed`, which
blocks its plan until you look at it.
Watch any session live in the Claude Console (the link is in the Action log).

One-time setup, from the GitHub app or a browser: Actions → Factory →
Run workflow → `setup`. This creates the hosted agent and environment and
saves their IDs in `factory/managed.json`. Run it again after changing
`factory/prompts/build.md` to update the agent.

The agent pushes with the Action's own token. If that is refused, add a
fine-grained token with Contents: read and write on this repo as the secret
`FACTORY_GITHUB_TOKEN`.


## Inspection

For each open factory PR (`factory/inspection.py`):

| Check | Rule |
|---|---|
| Size | at most 200 changed lines |
| Tests | the whole suite passes on the PR branch |
| Lint | `ruff check` clean on changed Python files (rules in `ruff.toml`) |
| Risk | the task's flags, plus a path check on the real diff: CI/deploy files, dependency manifests, names like auth/secret/token/payment, and the factory's own code |

- All green and nothing risky: squash-merged, branch deleted, Slack note.
- All green but risky: comment + `factory:review` label + Slack ping. You merge.
- Anything red: comment with the output, the task becomes `checks_failed`,
  and its plan pauses until you fix the branch or close the PR.

The path check exists because the planner's risk flags are only a guess; the
diff is what actually changed.

## Evals

Two kinds (`factory/evals.py`):

- **Station evals**: golden cases in `evals/intake/` and `evals/plan/` run
  through the real prompts and model, and are checked for properties (asks at
  most 3 questions, flags the login task as `auth`, no task over 200 lines...),
  not exact text. 80% must pass. They run in CI when a prompt, station code or
  eval case changes, and cost a little each run.
  `python -m factory.evals stations [intake|plan]`
- **Outcome evals**: how real work went, from `plans/`: tasks merged, share
  auto-merged, grader first-pass rate, how often you were needed, failures.
  Free. `python -m factory.evals outcomes`

Add a case whenever the factory gets something wrong: that's how it learns.

## Design: models do work, code decides

Borrowed from Adam Jacob's [Swamp](https://github.com/swamp-club/swamp): don't
put an LLM in charge of control flow. Here, models only produce artifacts
(a spec, a plan, a branch of code). Every decision is plain code:

| Decision | Made by |
|---|---|
| Is a spec ready? | code: it has no open questions |
| Is a plan valid? | code: `factory/states.py` checks shape, ids and dependency order |
| What to build next | code: first task whose earlier tasks are merged |
| Retry or give up | code: `TASK_MAX_ATTEMPTS` in `factory/policy.py` |
| Open a PR | code: a branch exists (the build grader's verdict is advice only) |
| Merge or not | code: inspection's size, tests, lint and diff-path risk checks |
| Task status | code: a state machine that refuses illegal moves (e.g. building -> merged) |

Every state change and decision is appended to `audit/log.jsonl`.

## Security

The factory turns text into code that merges itself, so:

1. **Only you can feed it.** Slack messages are collected only from the user
   IDs in the `SLACK_ALLOWED_USERS` repo variable. With it unset, nothing is
   collected. Prompts treat notes and specs as data, not instructions.
2. **Least privilege.** Workflows start with no permissions, and each job gets
   only what it needs. Agent-written code runs only in the `checks` job, which
   has a read-only token and no secrets. The job that merges never runs PR
   code, and merges only the exact commit that was tested. The build agent's
   push token never enters its sandbox. CI never gives the API key to
   `factory/*` branches.
3. **Guardrails can't be edited unattended.** Any PR touching `factory/`,
   `evals/`, `tests/`, `.github/`, `scripts/`, `ruff.toml`, `conftest.py`,
   `PAUSED` or the audit log always waits for you. If the default branch moves
   during a build with commits the factory didn't make, the factory pauses itself.
4. **Contained sandbox.** The build agent's network is limited to package
   registries; web tools are off. The factory's own dependencies are pinned.
5. **Kill switch and audit trail.** Set the repo variable `FACTORY_PAUSED=true`
   (or commit a `PAUSED` file) and every job is skipped. Everything is logged
   to `audit/log.jsonl`, including each build's cost.

**Still on you (needs repo admin, which the factory doesn't have):**
- Make the repo private.
- Protect `master` on a paid plan or a public repo: require the CI and
  Factory checks and block force-pushes. On a free private repo, the factory's
  tamper check is the fallback.
- Prefer a fine-grained `FACTORY_GITHUB_TOKEN` scoped to this one repo with
  Contents read/write only, with an expiry date.

## Signal: users steer, you approve

The front of the line for a product with users (`factory/signal.py`). Your own
ideas skip this and go straight to the inbox or Slack.

1. Drop feedback into `inbox/signals/`: an email, a call transcript, an
   outreach reply. Each file is one piece of feedback.
2. A model answers the product rubric's fixed multiple-choice questions
   (`vision/<product>.rubric.json`): how well it fits the vision, who it
   helps, how concrete the problem is, effort and risk. It does not score.
3. Code scores it out of 100: weighted answers, plus **demand**, the number of
   distinct people who asked for the same theme (from `signals/ledger.jsonl`).
4. Code decides: breaks a non-goal → rejected; a bug → straight to you;
   score ≥ threshold (60) → proposed; otherwise parked until more people ask.
5. Each proposal becomes a GitHub issue labelled `factory:proposal`, with the
   score breakdown and quotes. Comment `/approve` (only the repo owner counts)
   and it becomes an inbox note for intake. Close it to reject.

The first product is **Donation Day**: `vision/donation-day.md` and its rubric.
To change what gets proposed, edit the vision, rubric weights or threshold;
agent PRs can never change them.

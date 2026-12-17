# Personal Software Factory

Ideas go in one end as voice notes and come out the other as tested code.
People set direction and review; agents do the rest.

| Station | Input | Output | Status |
|---|---|---|---|
| 1. Intake | Rambling voice note | `specs/NNNN-slug.md` | **Built**, with hands-free inbox |
| 2. Planning | Ready spec | `plans/NNNN-slug.md` + `.json` | **Built** |
| 3. Build | Task | Code + tests on a branch, one PR | **Built** |
| 4. Inspection | Branch | Test results + review flags | Not started |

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

Post an idea as a new message in the factory channel. Within about 10 minutes:

1. The message gets an :inbox_tray: reaction (collected).
2. The spec lands in `specs/`, and the bot replies in your thread with a link
   and any open questions.
3. Reply in that thread to answer. Your reply gets :inbox_tray:, and the spec is revised.
4. When the spec is ready, the plan is posted in the same thread, with the
   tasks that wait for you.

No server: a scheduled GitHub Action polls the channel every 10 minutes
(`factory/slack.py`, standard library only).

One-time setup:
1. Create a Slack app at api.slack.com/apps. Under OAuth & Permissions, add bot
   scopes `channels:history`, `chat:write`, `reactions:write` (and
   `groups:history` if the channel is private). Install it to your workspace.
2. Create a channel (say `#factory`) and `/invite` the app.
3. In the repo's Settings → Secrets and variables → Actions:
   - secret `SLACK_BOT_TOKEN`: the app's `xoxb-…` bot token
   - variable `SLACK_CHANNEL_ID`: the channel's ID (channel details → bottom)

Scheduled runs only happen on the default branch, so this starts once merged.
Without the Slack settings, the Slack steps skip themselves.

**Note:** this repo is public, so every spec and plan, including the original
idea text, is public too.

## Build

An Anthropic-hosted agent builds one task at a time (`factory/build.py`):

1. Every 30 minutes, the Factory build Action marks tasks whose PRs merged,
   then picks the next task whose earlier tasks are merged (one at a time per plan).
2. It starts a hosted agent session with a copy of the repo. The agent builds
   the task on `factory/<plan>-task-<n>`, runs the tests and pushes the branch.
3. A grader checks the work against the task's acceptance list and the factory
   rules (tests pass, under 200 lines, nothing unrelated), and the agent revises
   until it passes, up to 5 rounds.
4. The Action opens the PR, labelled `factory:auto` or `factory:review`.

Each session has a hard **$5 cap** enforced by the platform (`factory/policy.py`).
A task that fails is marked `failed` and blocks its plan until you look at it.
Watch any session live in the Claude Console (the link is in the Action log).

One-time setup, from the GitHub app or a browser: Actions → Factory build →
Run workflow → `setup`. This creates the hosted agent and environment and
saves their IDs in `factory/managed.json`. Run it again after changing
`factory/prompts/build.md` to update the agent.

The agent pushes with the Action's own token. If that is refused, add a
fine-grained token with Contents: read and write on this repo as the secret
`FACTORY_GITHUB_TOKEN`.

Merging is still yours until the inspection station is built.

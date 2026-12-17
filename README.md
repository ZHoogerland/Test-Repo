# Personal Software Factory

Ideas go in one end as voice notes and come out the other as tested code.
People set direction and review; agents do the rest.

| Station | Input | Output | Status |
|---|---|---|---|
| 1. Intake | Rambling voice note | `specs/NNNN-slug.md` | **Built**, with hands-free inbox |
| 2. Planning | Ready spec | `plans/NNNN-slug.md` + `.json` | **Built** |
| 3. Build | Task | Code + tests on a branch | Not started |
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
- Every task carries a token budget and iteration cap for the build station.

Projects are built under `projects/<slug>/` in this repo for now.

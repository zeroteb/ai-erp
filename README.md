# ai-erp

> Move AI-assisted engineering from **"token maxing"** to **"ROI maxing"**.
>
> Don't just ask "how many tokens did we burn?" — ask "what did each dollar of
> tokens actually produce?"

`ai-erp` links **Claude Code session logs** (the cost side) to **Git commits**
(the outcome side), so for every task you can see the cost next to what it
produced. It surfaces **outcome context** and leaves the value call to you.

### What it does NOT do

This tool deliberately **does not quantify results**. It won't tell you "9 tasks
shipped" or count commits/lines — quantifying the result is a human's job. A
refactor that was later reverted, an exploration that informed a decision, or a
two-line fix to a nasty bug can all be valuable in ways a number can't capture.

The only thing it quantifies is the **money** (cost). For a chunk of spend it
tells you, in plain bullet points, **what that money produced** — and lets you
zoom in or out across levels. You decide whether the effect was worth it. The
one case it singles out for review is real spend that left **no recorded outcome
at all** (framed as "worth a look", not "worthless").

```
  Effect of this spend (you decide if it was worth it):
    • $3.43 — Rewrite REST as GraphQL (exploration): explored a direction — nothing landed  ⚫ worth a review
    • $0.18 — Implement OAuth login: add OAuth login; OAuth token refresh
    • $0.15 — Refactor cache layer: changes were made, then reverted  🔄 reverted
```

---

## 30-second start

```bash
# Use the bundled sample data — every report at once, no real data needed
python -m ai_erp.cli all --demo

# Or install the command
pip install -e .
aierp all --demo
```

Against real data:

```bash
# Claude logs (default ~/.claude/projects) + your git repos
aierp summary --repo /path/to/repoA --repo /path/to/repoB --since "30 days ago"

# Snapshot first (handy for CI / reuse), then analyze
aierp ingest -o snapshot.json --repo /path/to/repo
aierp all --dataset snapshot.json
```

---

## Features ↔ commands

| Requirement | Command | What it does |
|------|------|------|
| **1a** Track cost vs actual results | `aierp summary` | Spend + bullet points describing what the money produced |
| **1b** Summaries from Claude headers / Git commits | (automatic) | Effect bullets are built from commit subjects + session intent |
| **1c** Zoom In / Zoom Out at different levels | `aierp zoom` | `--level portfolio/project/task`; `--into <project\|task>` to drill in |
| **2** Analyze high-consumption tasks, suggest improvements | `aierp optimize` | Low cache hit / output blow-up / over-iteration / no-outcome, each with a paste-ready prompt |
| **3a** Grade difficulty, judge cheaper models | `aierp tier` | Scores T1–T4 from objective signals; flags low difficulty on an expensive model and estimates savings |
| **3b** A/B test routine tasks | `aierp abtest` | Groups recurring tasks, splits by model tier, compares **cost** (quality stays a human call) |
| **Flag tasks with no recorded outcome** | `aierp flag` | ⚫ spend that produced nothing landed — surfaced for review |

---

## How effects are described

Internally each task gets a **factual, qualitative** outcome label (used to color
the bullets and to decide what's worth a review) — never a value judgment and
never a count:

| Outcome | Marker | How it reads in a bullet |
|---|---|---|
| `SHIPPED` | (plain) | described from its commit subjects, e.g. "add OAuth login; token refresh" |
| `REVERTED` | 🔄 | "changes were made, then reverted" — neutral; refactors/experiments still have value |
| `NO_OUTPUT` | ⚫ | "explored a direction — nothing landed" — **the one thing surfaced for review** |
| `QA_ONLY` | 💬 | "investigation / Q&A — no code changes" |
| `NEGLIGIBLE` | · | excluded from effect bullets (cost nothing) |

The bullet is `• $<cost> — <task>: <what it produced>`. Zoom into a task to see
the commit-level detail (`✓ add OAuth login`).

---

## Architecture

```
ai_erp/
  pricing.py        model pricing table + token→$ (override with your own rates)
  models.py         Session / Commit / Task / Dataset / Outcome
  ingest/
    claude_logs.py  parse ~/.claude/projects/**/*.jsonl
    git_commits.py  parse git log --numstat + revert/trailer detection
  correlate.py      link sessions ↔ commits into Tasks (trailer first, then time window)
  outcomes.py       factual outcome label + no-outcome flagging
  effects.py        describe "what did this money produce" as bullets → req 1a/1b
  zoom.py           portfolio/project/task levels (cost + effects)   → req 1c
  optimize.py       probes for costly tasks + improvement prompts    → req 2
  tiering.py        difficulty grading + downgrade suggestions       → req 3a
  abtest.py         A/B testing for routine tasks (cost)             → req 3b
  analyze.py        pipeline orchestration
  report.py         terminal / Markdown reports
  cli.py            command-line entry point
```

Data flow: `ingest → correlate → tiering → outcomes → (effects / zoom / optimize / abtest) → report`

---

## Two notes for real data

1. **Cost basis**: `pricing.py` holds approximations of public reference prices,
   for cross-task comparison only. For exact figures, inject your negotiated
   rates with `pricing.set_pricing()`.
2. **Link accuracy**: add a `Session-Id: <id>` line (or `Task-Id:`) to your
   commit messages for a **strong** session↔commit link. Without a trailer it
   falls back to "same project + time window".

---

## Development

```bash
pip install -e ".[dev]"
pytest -q
python examples/generate_sample.py   # regenerate the sample data
```

See [LICENSE](./LICENSE).

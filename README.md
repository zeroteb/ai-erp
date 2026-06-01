# ai-erp

> Move AI-assisted engineering from **"token maxing"** to **"ROI maxing"**.
>
> Don't just ask "how many tokens did we burn?" — ask "what did each dollar of
> tokens actually produce?"

`ai-erp` links **Claude Code session logs** (the cost side) to **Git commits**
(the outcome side), so for every task you can see the cost next to what it
produced. It surfaces **outcome context** and leaves the value call to you.

### Why no "value score"?

This tool deliberately **does not compute a value or ROI score**. A refactor
that was later reverted, an exploration that informed a decision, or a two-line
fix to a nasty bug can all be valuable in ways a number can't capture. Scoring
them would punish exactly the work that's often worth the most. Instead we
report the facts — cost, commits landed, lines changed, reverts, no-outcome
spend — and you judge. The only thing we single out for review is the clear-cut
case: real spend that left **no recorded outcome at all** (and even then it's
framed as "worth a look", not "worthless").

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
| **1a** Track cost vs actual results | `aierp summary` | Total cost, commits landed, no-outcome spend, outcome breakdown |
| **1b** Summaries from Claude headers / Git commits | (automatic) | Parses session `usage` + commit `--numstat`, links via `Session-Id:` trailer |
| **1c** Zoom In / Zoom Out at different levels | `aierp zoom` | `--level portfolio/project/task/session`; `--into <project>` to drill in |
| **2** Analyze high-consumption tasks, suggest improvements | `aierp optimize` | Low cache hit / output blow-up / over-iteration / no-outcome, each with a paste-ready prompt |
| **3a** Grade difficulty, judge cheaper models | `aierp tier` | Scores T1–T4 from objective signals; flags low difficulty on an expensive model and estimates savings |
| **3b** A/B test routine tasks | `aierp abtest` | Groups recurring tasks, splits by model tier, compares cost per landed commit |
| **Flag tasks with no recorded outcome** | `aierp flag` | ⚫ spend that produced nothing landed — surfaced for review |

---

## How outcomes are classified

Each task is labeled with a **factual** outcome — never a value judgment
(`outcomes.py`):

| Outcome | Meaning |
|---|---|
| 🟢 `SHIPPED` | produced commits that are still in the tree |
| 🔄 `REVERTED` | produced commits that were later reverted — neutral, refactors/experiments still have value |
| ⚫ `NO_OUTPUT` | spent money and ran tools, but nothing landed — **the one thing we surface for review** |
| 💬 `QA_ONLY` | no tool calls; a question/answer session (no code expected) |
| · `NEGLIGIBLE` | spend below the floor; not worth analyzing |

The outcome context string is just facts, e.g.
`$0.18 · 2 commit(s) landed (+460/-16, 9 files)` or
`$3.43 · 38 tool calls · 0 commits landed`.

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
  outcomes.py       factual outcome context + no-outcome flagging
  zoom.py           portfolio/project/task/session levels       → req 1c
  optimize.py       probes for costly tasks + improvement prompts → req 2
  tiering.py        difficulty grading + downgrade suggestions    → req 3a
  abtest.py         A/B testing for routine tasks                 → req 3b
  analyze.py        pipeline orchestration
  report.py         terminal / Markdown reports
  cli.py            command-line entry point
```

Data flow: `ingest → correlate → tiering → outcomes → (zoom / optimize / abtest) → report`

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

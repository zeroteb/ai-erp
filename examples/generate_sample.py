"""Generate the bundled sample data: examples/sample_dataset.json.

Deliberately constructs a few typical scenarios so every feature has something
to demonstrate:
  - shipped work: reasonable spend -> several surviving commits
  - no recorded outcome: spend + many tool calls, but zero commits
  - reverted work: commits produced, then reverted (still has value!)
  - low difficulty on an expensive model: a trivial task run on opus
  - routine repeated task: many "run tests" tasks across models (for A/B testing)

Run: python examples/generate_sample.py
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

BASE = datetime(2026, 5, 20, 9, 0, 0)


def turn(offset_min, model, inp=0, out=0, cw=0, cr=0):
    return {
        "timestamp": (BASE + timedelta(minutes=offset_min)).isoformat(),
        "model": model,
        "input_tokens": inp,
        "output_tokens": out,
        "cache_write_tokens": cw,
        "cache_read_tokens": cr,
    }


def session(sid, project, off, turns, prompts, tools=0, retries=0, task_title=None):
    return {
        "session_id": sid,
        "project": project,
        "cwd": f"/work/{project}",
        "turns": turns,
        "user_prompts": prompts,
        "tool_calls": tools,
        "retries": retries,
        "task_title": task_title,
        "task_id": sid,
    }


def commit(sha, project, off, msg, ins, dele, files, session_id=None, reverted=False):
    return {
        "sha": sha,
        "author": "dev",
        "timestamp": (BASE + timedelta(minutes=off)).isoformat(),
        "message": msg,
        "insertions": ins,
        "deletions": dele,
        "files_changed": files,
        "project": project,
        "reverted": reverted,
        "session_id": session_id,
    }


sessions = []
commits = []

# 1) Shipped: implement a feature with reasonable spend -> surviving commits.
sessions.append(session(
    "feat-auth-001", "ai-erp", 0,
    [turn(0, "claude-sonnet-4-6", inp=4000, out=3500, cw=8000, cr=20000),
     turn(15, "claude-sonnet-4-6", inp=2000, out=4200, cw=0, cr=30000)],
    ["Implement OAuth login with token refresh and unit tests"],
    tools=14, task_title="Implement OAuth login",
))
commits.append(commit("a1b2c3d4e5", "ai-erp", 20, "feat: add OAuth login\n\nSession-Id: feat-auth-001",
                      320, 12, 6, "feat-auth-001"))
commits.append(commit("a1b2c3d4e6", "ai-erp", 40, "test: OAuth token refresh\n\nSession-Id: feat-auth-001",
                      140, 4, 3, "feat-auth-001"))

# 2) No outcome: burned a lot on opus, many tool calls, but nothing landed.
sessions.append(session(
    "explore-graphql-bad", "ai-erp", 60,
    [turn(60, "claude-opus-4-8", inp=15000, out=12000, cw=40000, cr=10000),
     turn(90, "claude-opus-4-8", inp=8000, out=9000, cw=0, cr=20000),
     turn(120, "claude-opus-4-8", inp=6000, out=8000, cw=0, cr=15000)],
    ["Rewrite the whole REST layer as GraphQL; explore feasibility first"],
    tools=38, retries=4, task_title="Rewrite REST as GraphQL (exploration)",
))
# Note: no corresponding commit.

# 3) Reverted: made changes that were later reverted (still has value).
sessions.append(session(
    "risky-refactor", "ai-erp", 180,
    [turn(180, "claude-sonnet-4-6", inp=5000, out=6000, cw=10000, cr=15000)],
    ["Refactor the cache layer"], tools=10, task_title="Refactor cache layer",
))
commits.append(commit("ref11111", "ai-erp", 195, "refactor: cache layer\n\nSession-Id: risky-refactor",
                      200, 150, 5, "risky-refactor", reverted=True))
commits.append(commit("rev22222", "ai-erp", 400, "Revert \"refactor: cache layer\"\n\nThis reverts commit ref11111",
                      150, 200, 5))

# 4) Low difficulty on an expensive model: a typo fix run on opus (downgrade candidate).
for i in range(2):
    sid = f"typo-fix-{i}"
    off = 240 + i * 20
    sessions.append(session(
        sid, "ai-erp", off,
        [turn(off, "claude-opus-4-8", inp=800, out=300, cw=0, cr=2000)],
        ["Fix a typo in the README"], tools=2,
        task_title="Fix README typo",
    ))
    commits.append(commit(f"typo{i}aaaa", "ai-erp", off + 5,
                          f"docs: fix typo\n\nSession-Id: {sid}", 3, 3, 1, sid))

# 5) Routine repeated task "run tests" across models -> A/B testing.
test_specs = [
    ("haiku", "claude-haiku-4-5", 600, 900, 8, 2),
    ("haiku", "claude-haiku-4-5", 700, 1100, 10, 3),
    ("haiku", "claude-haiku-4-5", 400, 700, 6, 1),
    ("sonnet", "claude-sonnet-4-6", 1200, 2000, 12, 3),
    ("sonnet", "claude-sonnet-4-6", 1400, 2400, 15, 4),
    ("sonnet", "claude-sonnet-4-6", 900, 1800, 9, 2),
]
for i, (tag, model, inp, out, ins, files) in enumerate(test_specs):
    sid = f"run-tests-{tag}-{i}"
    off = 300 + i * 10
    sessions.append(session(
        sid, "ai-erp", off,
        [turn(off, model, inp=inp, out=out, cw=2000, cr=8000)],
        ["Run the tests and fix the failing cases"], tools=6,
        task_title="Run tests and fix failing cases",
    ))
    commits.append(commit(f"test{tag}{i}xx", "ai-erp", off + 6,
                          f"test: fix failing\n\nSession-Id: {sid}", ins, 5, files, sid))

dataset = {"sessions": sessions, "commits": commits}

out = Path(__file__).resolve().parent / "sample_dataset.json"
out.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"wrote {out}  ({len(sessions)} sessions, {len(commits)} commits)")

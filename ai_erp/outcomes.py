"""Outcome context — what each task actually produced.

This module deliberately does NOT score "value". A refactor that was reverted,
an exploration that informed a decision, or a tricky bug fix that touched two
lines can all be valuable in ways a metric cannot see. Instead we classify each
task into a *factual* outcome and render a one-line context string. The only
thing we surface for review is the clear-cut case: real spend that produced no
recorded outcome at all — and even then we frame it as "worth a look", not
"worthless".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from .models import Outcome, Task


@dataclass
class OutcomePolicy:
    # Spend below this is treated as negligible and not flagged.
    floor_usd: float = 0.05


DEFAULT_POLICY = OutcomePolicy()


def classify_outcome(task: Task, policy: OutcomePolicy = DEFAULT_POLICY) -> Outcome:
    if task.cost_usd <= 0:
        return Outcome.NEGLIGIBLE
    if task.has_output:
        return Outcome.SHIPPED
    # Nothing landed below this point.
    if task.reverted_commits:
        return Outcome.REVERTED
    if task.tool_calls == 0:
        return Outcome.QA_ONLY
    if task.cost_usd < policy.floor_usd:
        return Outcome.NEGLIGIBLE
    return Outcome.NO_OUTPUT


def outcome_context(task: Task) -> str:
    """A factual one-line summary of what happened — no judgment."""
    o = task.outcome or classify_outcome(task)
    cost = f"${task.cost_usd:.2f}"
    if o == Outcome.SHIPPED:
        n = len(task.landed_commits)
        ctx = (f"{cost} · {n} commit(s) landed "
               f"(+{task.insertions}/-{task.deletions}, {task.files_touched} files)")
        if task.reverted_commits:
            ctx += f"; {len(task.reverted_commits)} later reverted"
        return ctx
    if o == Outcome.REVERTED:
        return f"{cost} · {len(task.reverted_commits)} commit(s) produced, later reverted"
    if o == Outcome.NO_OUTPUT:
        return f"{cost} · {task.tool_calls} tool calls · 0 commits landed"
    if o == Outcome.QA_ONLY:
        return f"{cost} · conversation only, no code changes expected"
    return f"{cost} · negligible spend"


def annotate_outcomes(tasks: List[Task], policy: OutcomePolicy = DEFAULT_POLICY) -> List[Task]:
    for t in tasks:
        t.outcome = classify_outcome(t, policy)
        _add_note(t)
    return tasks


def _add_note(task: Task) -> None:
    if task.outcome == Outcome.NO_OUTPUT:
        task.notes.append(
            f"⚫ No recorded outcome: {task.tool_calls} tool calls and "
            f"${task.cost_usd:.2f} spent, but nothing landed. Worth a look — was "
            f"this abandoned, or did the value land somewhere we can't see?"
        )
    elif task.outcome == Outcome.REVERTED:
        task.notes.append(
            "🔄 Work was produced and later reverted. That can still be valuable "
            "(e.g. a refactor or experiment that informed a decision) — review for context."
        )


# --- aggregates (facts, not scores) ---
def no_outcome_tasks(tasks: List[Task]) -> List[Task]:
    """Tasks that spent real money but left no recorded outcome, costliest first."""
    flagged = [t for t in tasks if t.outcome == Outcome.NO_OUTPUT]
    return sorted(flagged, key=lambda t: t.cost_usd, reverse=True)


def spend_without_outcome(tasks: List[Task]) -> float:
    """Total spend sitting in NO_OUTPUT tasks — the spend most worth reviewing."""
    return sum(t.cost_usd for t in no_outcome_tasks(tasks))


def outcome_distribution(tasks: List[Task]) -> Dict[str, int]:
    dist: Dict[str, int] = {}
    for t in tasks:
        if not t.sessions:
            continue
        key = t.outcome.value if t.outcome else "UNKNOWN"
        dist[key] = dist.get(key, 0) + 1
    return dist


def total_cost(tasks: List[Task]) -> float:
    return sum(t.cost_usd for t in tasks)

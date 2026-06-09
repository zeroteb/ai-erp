"""Cost optimization (2): analyze high-consumption tasks and produce actionable
prompts/suggestions.

For each high-cost task we run a set of rule "probes"; each hit yields one
suggestion with a ready-to-use improvement prompt. Covered waste patterns:
  - low cache hit rate (context not reused, re-read repeatedly)
  - output token blow-up (model rewriting whole files instead of diffs)
  - too many tool calls / retries (unclear spec -> trial and error)
  - low difficulty on an expensive model (delegated to tiering)
  - no recorded outcome (delegated to outcomes; summarized here)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .models import Outcome, Task
from .tiering import recommend_downgrades


@dataclass
class Suggestion:
    code: str
    title: str
    detail: str
    prompt: str = ""           # paste-ready improvement instruction for Claude Code
    est_savings_usd: float = 0.0


@dataclass
class TaskOptimization:
    task: Task
    suggestions: List[Suggestion] = field(default_factory=list)

    @property
    def est_savings_usd(self) -> float:
        return round(sum(s.est_savings_usd for s in self.suggestions), 4)


def _cache_stats(task: Task):
    fresh = 0   # input + cache_write (cost of loading context the first time)
    reread = 0  # cache_read (cache hits)
    output = 0
    for s in task.sessions:
        for t in s.turns:
            fresh += t.input_tokens + t.cache_write_tokens
            reread += t.cache_read_tokens
            output += t.output_tokens
    return fresh, reread, output


def analyze_task(task: Task) -> TaskOptimization:
    opt = TaskOptimization(task=task)
    fresh, reread, output = _cache_stats(task)

    # 1) Low cache hit rate: lots of re-reading instead of cache hits.
    read_total = fresh + reread
    if read_total > 0:
        hit = reread / read_total
        if read_total > 50_000 and hit < 0.3:
            opt.suggestions.append(Suggestion(
                code="LOW_CACHE_HIT",
                title="Low cache hit rate — context is being re-read",
                detail=f"{read_total:,} input tokens, only {hit*100:.0f}% from cache.",
                prompt=(
                    "Put stable background (architecture notes, conventions, long files) "
                    "at the very top of the conversation and keep it unchanged; only append "
                    "new deltas at the end. Don't re-paste whole files each turn — reference "
                    "files or paste just the changed snippets."
                ),
                est_savings_usd=round(task.cost_usd * 0.15, 4),
            ))

    # 2) Output token blow-up: likely rewriting whole files.
    if output > 20_000:
        opt.suggestions.append(Suggestion(
            code="HIGH_OUTPUT",
            title="High output tokens — likely full rewrites",
            detail=f"{output:,} output tokens total.",
            prompt=(
                "Ask for a unified diff / only the smallest affected code blocks, and state "
                "explicitly 'do not repeat unchanged code'. Request explanations separately "
                "and briefly."
            ),
            est_savings_usd=round(task.cost_usd * 0.12, 4),
        ))

    # 3) Excessive tool calls / retries: trial and error from an unclear spec.
    if task.tool_calls >= 25 or task.retries >= 3:
        opt.suggestions.append(Suggestion(
            code="EXCESSIVE_ITERATION",
            title="Excessive tool calls/retries — trial and error",
            detail=f"{task.tool_calls} tool calls, {task.retries} error retries.",
            prompt=(
                "Before starting, have the model restate the requirement and acceptance "
                "criteria in 3-5 bullets and confirm, then list all files it will touch up "
                "front. Get the plan approved before editing code to cut iteration rounds."
            ),
            est_savings_usd=round(task.cost_usd * 0.20, 4),
        ))

    # 4) No recorded outcome: the spend most worth reviewing.
    if task.outcome == Outcome.NO_OUTPUT:
        opt.suggestions.append(Suggestion(
            code="NO_OUTCOME",
            title="No recorded outcome to review",
            detail=f"Outcome {task.outcome.value}, ${task.cost_usd:.2f} spent.",
            prompt=(
                "For this kind of task, scope a feasibility/direction probe on the cheapest "
                "model first and only invest further once there's a clear result; or split it "
                "into smaller, verifiable subtasks so spend doesn't pile up on a dead end."
            ),
            est_savings_usd=round(task.cost_usd, 4),  # in principle all reviewable
        ))

    return opt


def high_consumption_tasks(tasks: List[Task], top: int = 10,
                           min_cost: float = 0.0) -> List[Task]:
    pool = [t for t in tasks if t.cost_usd >= min_cost]
    return sorted(pool, key=lambda t: t.cost_usd, reverse=True)[:top]


def optimize(tasks: List[Task], top: int = 10) -> List[TaskOptimization]:
    """Analyze the top high-consumption tasks; return only those with suggestions."""
    results = []
    for t in high_consumption_tasks(tasks, top=top):
        opt = analyze_task(t)
        if opt.suggestions:
            results.append(opt)
    # Fold in downgrade savings (from tiering) onto the matching task.
    downgrades = {r.task.id: r for r in recommend_downgrades(tasks)}
    for opt in results:
        r = downgrades.get(opt.task.id)
        if r and not any(s.code == "DOWNGRADE_MODEL" for s in opt.suggestions):
            opt.suggestions.append(Suggestion(
                code="DOWNGRADE_MODEL",
                title="A cheaper model would do",
                detail=r.rationale,
                prompt=f"Run this kind of task on {r.suggested_model} by default.",
                est_savings_usd=r.est_savings_usd,
            ))
    return sorted(results, key=lambda o: o.est_savings_usd, reverse=True)


def total_optimization_savings(tasks: List[Task], top: int = 10) -> float:
    return round(sum(o.est_savings_usd for o in optimize(tasks, top)), 3)

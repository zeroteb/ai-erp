"""Task tiering (3a): grade task difficulty and judge whether a cheaper model
would do.

Difficulty is scored from *objective* signals (not from which model was used,
to avoid circular reasoning):
  - output tokens, tool-call count, files touched, lines changed
  - retries/errors (how stuck it got), prompt length (spec complexity)
Graded into T1 (trivial) / T2 (easy) / T3 (medium) / T4 (hard).
If a task is graded <= T2 but ran on a premium-tier model, we suggest a
downgrade and estimate the saving.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from . import pricing
from .models import Task

TIERS = ["T1", "T2", "T3", "T4"]
TIER_NAME = {"T1": "trivial", "T2": "easy", "T3": "medium", "T4": "hard"}


def difficulty_points(task: Task) -> float:
    """Combine several signals into one difficulty score (binned later)."""
    pts = 0.0
    pts += task.output_tokens / 1500.0          # +1 per 1.5k output tokens
    pts += task.tool_calls * 0.7
    pts += task.files_touched * 1.2
    pts += task.churn / 120.0                    # +1 per 120 changed lines
    pts += task.retries * 1.5                    # getting stuck adds difficulty
    pts += min(task.sessions and
               sum(s.prompt_chars for s in task.sessions) / 1600.0 or 0, 5)
    return round(pts, 2)


def grade(task: Task) -> str:
    p = difficulty_points(task)
    if p < 2:
        return "T1"
    if p < 6:
        return "T2"
    if p < 14:
        return "T3"
    return "T4"


@dataclass
class Recommendation:
    task: Task
    current_model: str
    current_tier: str
    suggested_model: Optional[str]
    difficulty: str
    est_savings_usd: float
    rationale: str


def _est_savings(task: Task, target_key: str) -> float:
    """Re-price the same token usage at the target model to estimate the saving."""
    cur = task.cost_usd
    new = 0.0
    for s in task.sessions:
        for t in s.turns:
            new += pricing.cost_usd(
                target_key, t.input_tokens, t.output_tokens,
                t.cache_write_tokens, t.cache_read_tokens,
            )
    return max(0.0, round(cur - new, 4))


def annotate_difficulty(tasks: List[Task]) -> List[Task]:
    for t in tasks:
        t.difficulty = grade(t)
    return tasks


def recommend_downgrades(tasks: List[Task]) -> List[Recommendation]:
    """Find low-difficulty tasks running on an expensive model and suggest a downgrade."""
    recs: List[Recommendation] = []
    for t in tasks:
        if not t.sessions:
            continue
        diff = t.difficulty or grade(t)
        model = t.dominant_model
        tier = pricing.model_tier(model)
        cheaper = pricing.cheaper_alternative(model)
        # Difficulty T1/T2 and currently not the economy tier -> downgradable.
        if diff in ("T1", "T2") and cheaper is not None:
            savings = _est_savings(t, cheaper)
            recs.append(Recommendation(
                task=t,
                current_model=model,
                current_tier=tier,
                suggested_model=cheaper,
                difficulty=diff,
                est_savings_usd=savings,
                rationale=(
                    f"Difficulty is only {diff} ({TIER_NAME[diff]}) but it ran on a "
                    f"{tier}-tier model; switching to {cheaper} saves ~${savings:.3f} "
                    f"(~{(savings / t.cost_usd * 100) if t.cost_usd else 0:.0f}%)."
                ),
            ))
    return sorted(recs, key=lambda r: r.est_savings_usd, reverse=True)


def total_downgrade_savings(tasks: List[Task]) -> float:
    return round(sum(r.est_savings_usd for r in recommend_downgrades(tasks)), 3)

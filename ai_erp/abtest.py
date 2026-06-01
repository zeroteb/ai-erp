"""A/B testing for routine / periodic tasks (3b).

For tasks that recur (grouped by signature, e.g. "run tests", "write summary",
"fix lint"), split by a variable (default = the dominant model tier) into arms
and compare *factual outcome context*:
  avg cost, ship rate (fraction that produced a landed commit),
  avg landed commits, and cost per landed commit.
We pick the arm that ships at the lowest cost per landed commit — no synthetic
value score involved. A Welch t approximation gives a rough significance hint
(small samples are indicative only).

Signatures come from normalizing task.title keywords; callers can also label
tasks explicitly.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import pricing
from .models import Task

# Rules that normalize a title into a task-type "signature".
_SIGNATURE_RULES = [
    (re.compile(r"test|单测|pytest|jest", re.I), "run/write tests"),
    (re.compile(r"lint|format|style", re.I), "lint/format"),
    (re.compile(r"summary|report|digest", re.I), "periodic summary"),
    (re.compile(r"bug|fix|error", re.I), "bug fix"),
    (re.compile(r"refactor", re.I), "refactor"),
    (re.compile(r"doc|readme|comment", re.I), "docs"),
    (re.compile(r"dep|bump|upgrade", re.I), "dependency upgrade"),
]


def signature(task: Task) -> str:
    title = task.title or ""
    for rx, name in _SIGNATURE_RULES:
        if rx.search(title):
            return name
    # Fallback: first two words of the title.
    words = re.findall(r"\w+", title.lower())
    return " ".join(words[:2]) if words else "other"


def routine_groups(tasks: List[Task], min_size: int = 4) -> Dict[str, List[Task]]:
    """Group by signature; keep only routine groups that meet the min sample size."""
    groups: Dict[str, List[Task]] = defaultdict(list)
    for t in tasks:
        if t.sessions:  # exclude orphan-commit tasks
            groups[signature(t)].append(t)
    return {k: v for k, v in groups.items() if len(v) >= min_size}


@dataclass
class ArmStats:
    name: str
    n: int
    mean_cost: float
    ship_rate: float            # fraction of tasks that produced a landed commit
    mean_landed: float          # avg landed commits per task
    cost_per_landed: float      # avg cost / landed commit (lower is better)


@dataclass
class ABResult:
    group: str
    variable: str
    arm_a: ArmStats
    arm_b: ArmStats
    winner: Optional[str]
    significant: bool
    recommendation: str
    extra_arms: List[ArmStats] = field(default_factory=list)


def _mean(xs: List[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _var(xs: List[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


def _welch_significant(a: List[float], b: List[float]) -> bool:
    """Welch t approximation: |t| > 2 is treated as roughly significant."""
    if len(a) < 2 or len(b) < 2:
        return False
    va, vb = _var(a), _var(b)
    denom = math.sqrt(va / len(a) + vb / len(b))
    if denom == 0:
        return False
    t = (_mean(a) - _mean(b)) / denom
    return abs(t) > 2.0


def _arm_stats(name: str, tasks: List[Task]) -> ArmStats:
    landed = [len(t.landed_commits) for t in tasks]
    shipped = [t for t in tasks if t.has_output]
    cpl = (sum(t.cost_usd for t in shipped) / sum(len(t.landed_commits) for t in shipped)
           if shipped else float("inf"))
    return ArmStats(
        name=name,
        n=len(tasks),
        mean_cost=round(_mean([t.cost_usd for t in tasks]), 4),
        ship_rate=round(len(shipped) / len(tasks), 2) if tasks else 0.0,
        mean_landed=round(_mean(landed), 2),
        cost_per_landed=round(cpl, 4) if cpl != float("inf") else float("inf"),
    )


def _default_variant(task: Task) -> str:
    return pricing.model_tier(task.dominant_model)


def ab_test_group(group: str, tasks: List[Task],
                  variant_of: Callable[[Task], str] = _default_variant) -> Optional[ABResult]:
    arms: Dict[str, List[Task]] = defaultdict(list)
    for t in tasks:
        arms[variant_of(t)].append(t)
    arms = {k: v for k, v in arms.items() if len(v) >= 2}
    if len(arms) < 2:
        return None

    stats = [_arm_stats(k, v) for k, v in arms.items()]
    # Rank by cost per landed commit (lower is better); inf sorts last.
    stats.sort(key=lambda s: s.cost_per_landed)
    a, b = stats[0], stats[1]

    cost_a = [t.cost_usd for t in arms[a.name]]
    cost_b = [t.cost_usd for t in arms[b.name]]
    sig = _welch_significant(cost_a, cost_b)

    if a.cost_per_landed < b.cost_per_landed:
        winner = a.name
        rec = (
            f"'{a.name}' ships at a lower cost per landed commit "
            f"(${a.cost_per_landed} vs ${b.cost_per_landed}), avg cost "
            f"${a.mean_cost} vs ${b.mean_cost} at similar ship rate "
            f"({a.ship_rate} vs {b.ship_rate}). "
            + ("Cost difference is significant — consider defaulting this task type to it."
               if sig else "Small sample; keep observing before locking it in.")
        )
    else:
        winner = None
        rec = "Arms ship at similar cost per commit; default to the lower-cost one."

    return ABResult(
        group=group, variable="model tier",
        arm_a=a, arm_b=b, winner=winner, significant=sig,
        recommendation=rec, extra_arms=stats[2:],
    )


def run_ab_tests(tasks: List[Task], min_size: int = 4) -> List[ABResult]:
    results = []
    for group, gtasks in routine_groups(tasks, min_size=min_size).items():
        r = ab_test_group(group, gtasks)
        if r is not None:
            results.append(r)
    return results

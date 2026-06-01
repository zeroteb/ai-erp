"""Zoom In / Zoom Out (1c): inspect cost and outcome at different levels.

Levels: portfolio -> project -> task -> session
- zoom_out: roll up to see the big picture (cost, landed commits, no-outcome spend)
- zoom_in: drill down to find which project/task/session burned the budget

Each node carries the same factual block (cost / commits landed / no-outcome
spend) so the numbers reconcile cleanly from one level to the next. No value or
ROI score — just cost against what landed.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import List, Optional

from .models import Outcome, Task

LEVELS = ["portfolio", "project", "task", "session"]


@dataclass
class Node:
    level: str
    name: str
    cost_usd: float = 0.0
    tokens: int = 0
    n_tasks: int = 0
    landed_commits: int = 0
    no_outcome_usd: float = 0.0       # spend in tasks with no recorded outcome
    outcome: Optional[str] = None
    children: List["Node"] = field(default_factory=list)
    ref: object = None                # the linked Task (at task level)

    @property
    def cost_per_landed(self) -> float:
        return round(self.cost_usd / self.landed_commits, 4) if self.landed_commits else float("inf")

    @property
    def no_outcome_ratio(self) -> float:
        return round(self.no_outcome_usd / self.cost_usd, 3) if self.cost_usd > 0 else 0.0

    def to_dict(self, depth: int = 99) -> dict:
        cpl = self.cost_per_landed
        d = {
            "level": self.level,
            "name": self.name,
            "cost_usd": round(self.cost_usd, 4),
            "tokens": self.tokens,
            "n_tasks": self.n_tasks,
            "landed_commits": self.landed_commits,
            "cost_per_landed": None if cpl == float("inf") else cpl,
            "no_outcome_usd": round(self.no_outcome_usd, 4),
            "no_outcome_ratio": self.no_outcome_ratio,
        }
        if self.outcome:
            d["outcome"] = self.outcome
        if depth > 0 and self.children:
            d["children"] = [c.to_dict(depth - 1) for c in self.children]
        return d


def _no_outcome(t: Task) -> bool:
    return t.outcome == Outcome.NO_OUTPUT


def _task_node(t: Task) -> Node:
    children = [
        Node(level="session", name=s.session_id[:12],
             cost_usd=s.cost_usd, tokens=s.total_tokens)
        for s in t.sessions
    ]
    return Node(
        level="task", name=t.title[:60] or t.id, cost_usd=t.cost_usd,
        tokens=t.total_tokens, n_tasks=1, landed_commits=len(t.landed_commits),
        no_outcome_usd=t.cost_usd if _no_outcome(t) else 0.0,
        outcome=t.outcome.value if t.outcome else None,
        children=children, ref=t,
    )


def build_tree(tasks: List[Task]) -> Node:
    """Build the full portfolio -> project -> task -> session tree."""
    by_project = defaultdict(list)
    for t in tasks:
        by_project[t.project or "unknown"].append(t)

    root = Node(level="portfolio", name="all")
    for proj, ptasks in sorted(by_project.items()):
        pnode = Node(level="project", name=proj)
        for t in sorted(ptasks, key=lambda x: x.cost_usd, reverse=True):
            tn = _task_node(t)
            pnode.children.append(tn)
            pnode.cost_usd += tn.cost_usd
            pnode.tokens += tn.tokens
            pnode.n_tasks += 1
            pnode.landed_commits += tn.landed_commits
            pnode.no_outcome_usd += tn.no_outcome_usd
        root.children.append(pnode)
        root.cost_usd += pnode.cost_usd
        root.tokens += pnode.tokens
        root.n_tasks += pnode.n_tasks
        root.landed_commits += pnode.landed_commits
        root.no_outcome_usd += pnode.no_outcome_usd
    return root


def zoom_out(tasks: List[Task]) -> Node:
    """Highest-level view: stop at the project level."""
    root = build_tree(tasks)
    for p in root.children:
        p.children = []
    return root


def zoom_in(tasks: List[Task], target: str) -> Optional[Node]:
    """Drill into a project and expand its tasks (sessions one level below).

    target matches a project name substring.
    """
    root = build_tree(tasks)
    for p in root.children:
        if target.lower() in p.name.lower():
            return p
    return None


def level_summary(tasks: List[Task], level: str) -> List[Node]:
    """Flat list of nodes at a given level (cost-descending) for tabular display."""
    root = build_tree(tasks)
    if level == "portfolio":
        return [root]
    if level == "project":
        return sorted(root.children, key=lambda n: n.cost_usd, reverse=True)
    if level == "task":
        nodes = [tn for p in root.children for tn in p.children]
        return sorted(nodes, key=lambda n: n.cost_usd, reverse=True)
    if level == "session":
        nodes = [c for p in root.children for tn in p.children for c in tn.children]
        return sorted(nodes, key=lambda n: n.cost_usd, reverse=True)
    raise ValueError(f"unknown level: {level} (choose from {LEVELS})")

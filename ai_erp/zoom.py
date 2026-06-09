"""Zoom In / Zoom Out (1c): inspect cost and *effect* at different levels.

Levels: portfolio -> project -> task
At every level a node carries two things only:
  - cost (the money — the one thing we quantify)
  - effect bullets (what that money produced, described, not counted)

Roll the levels up (zoom out) for the big picture, or drill down (zoom in) to
see which project/task the spend went to and what came of it. We never report
"how many shipped" — quantifying the result is a human's job.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import List, Optional

from .effects import build_effects, task_detail_bullets
from .models import Task

LEVELS = ["portfolio", "project", "task"]


@dataclass
class Node:
    level: str
    name: str
    cost_usd: float = 0.0
    effects: List[str] = field(default_factory=list)  # rendered effect bullets
    children: List["Node"] = field(default_factory=list)
    ref: object = None

    def to_dict(self, depth: int = 99) -> dict:
        d = {
            "level": self.level,
            "name": self.name,
            "cost_usd": round(self.cost_usd, 4),
            "effects": self.effects,
        }
        if depth > 0 and self.children:
            d["children"] = [c.to_dict(depth - 1) for c in self.children]
        return d


def _task_node(t: Task) -> Node:
    return Node(
        level="task",
        name=t.title[:70] or t.id,
        cost_usd=t.cost_usd,
        effects=task_detail_bullets(t),
        ref=t,
    )


def build_tree(tasks: List[Task]) -> Node:
    """portfolio -> project -> task, each node annotated with cost + effects."""
    by_project = defaultdict(list)
    for t in tasks:
        by_project[t.project or "unknown"].append(t)

    root = Node(level="portfolio", name="all", effects=effects_for(tasks))
    for proj, ptasks in sorted(by_project.items()):
        pnode = Node(level="project", name=proj, effects=effects_for(ptasks))
        for t in sorted(ptasks, key=lambda x: x.cost_usd, reverse=True):
            tn = _task_node(t)
            pnode.children.append(tn)
            pnode.cost_usd += tn.cost_usd
        root.children.append(pnode)
        root.cost_usd += pnode.cost_usd
    return root


def effects_for(tasks: List[Task]) -> List[str]:
    return [e.render() for e in build_effects(tasks)]


def zoom_out(tasks: List[Task]) -> Node:
    """Highest level: project rollups, no task children."""
    root = build_tree(tasks)
    for p in root.children:
        p.children = []
    return root


def zoom_in_project(tasks: List[Task], target: str) -> Optional[Node]:
    """Drill into a project (substring match), expanding its tasks."""
    root = build_tree(tasks)
    for p in root.children:
        if target.lower() in p.name.lower():
            return p
    return None


def zoom_in_task(tasks: List[Task], target: str) -> Optional[Node]:
    """Drill into a single task by title substring — the most granular view."""
    matches = [t for t in tasks if target.lower() in (t.title or "").lower()]
    if not matches:
        return None
    # Most expensive match wins if several share the substring.
    t = max(matches, key=lambda x: x.cost_usd)
    return _task_node(t)

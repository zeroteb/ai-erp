"""Describe the *effect* of spend as bullet points — never as a count.

This module turns "what did this money produce?" into short, human-readable
bullets derived from Git commit subjects and session intent. It deliberately
avoids quantifying outcomes (no "shipped: 9", no commit counts, no lines). The
only number it shows is the cost — the money side. Whether that effect was worth
the cost is a judgment left to a person.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from .models import Outcome, Task

_PREFIX_RE = re.compile(
    r"^(feat|fix|test|docs|refactor|chore|style|perf|build|ci|revert)(\([^)]*\))?:\s*",
    re.IGNORECASE,
)


def _clean_subject(message: str) -> str:
    """First line of a commit message, with the conventional-commit prefix removed."""
    first = (message or "").splitlines()[0] if message else ""
    first = _PREFIX_RE.sub("", first).strip()
    return first


def _unique(seq: List[str]) -> List[str]:
    seen, out = set(), []
    for s in seq:
        k = s.lower()
        if s and k not in seen:
            seen.add(k)
            out.append(s)
    return out


@dataclass
class Effect:
    """One bullet: a chunk of spend and what it produced, described qualitatively."""
    title: str
    cost_usd: float
    detail: str
    markers: List[str] = field(default_factory=list)

    def render(self) -> str:
        tail = ("  " + " ".join(self.markers)) if self.markers else ""
        body = f"{self.title}: {self.detail}" if self.detail else self.title
        return f"• ${self.cost_usd:,.2f} — {body}{tail}"


def _group_detail(tasks: List[Task]) -> str:
    """A qualitative description of what a group of same-titled tasks produced."""
    subjects = _unique([_clean_subject(c.message)
                        for t in tasks for c in t.landed_commits])
    if subjects:
        shown = subjects[:3]
        detail = "; ".join(shown)
        if len(subjects) > 3:
            detail += "; …"
        return detail
    if any(t.outcome == Outcome.REVERTED for t in tasks):
        return "changes were made, then reverted"
    if any(t.outcome == Outcome.NO_OUTPUT for t in tasks):
        return "explored a direction — nothing landed"
    return "investigation / Q&A — no code changes"


def _group_markers(tasks: List[Task]) -> List[str]:
    markers = []
    if any(t.outcome == Outcome.NO_OUTPUT for t in tasks):
        markers.append("⚫ worth a review")
    if any(t.reverted_commits or t.outcome == Outcome.REVERTED for t in tasks):
        markers.append("🔄 reverted")
    return markers


def build_effects(tasks: List[Task]) -> List[Effect]:
    """Bullets for a scope, grouped by task title, costliest first.

    Tasks with no spend are skipped — "the effect of this money" doesn't apply
    to work that cost nothing (e.g. manual commits).
    """
    groups: dict = {}
    for t in tasks:
        if t.cost_usd <= 0:
            continue
        groups.setdefault(t.title, []).append(t)

    effects = []
    for title, ts in groups.items():
        effects.append(Effect(
            title=title,
            cost_usd=sum(t.cost_usd for t in ts),
            detail=_group_detail(ts),
            markers=_group_markers(ts),
        ))
    effects.sort(key=lambda e: e.cost_usd, reverse=True)
    return effects


def effect_bullets(tasks: List[Task]) -> List[str]:
    return [e.render() for e in build_effects(tasks)]


def task_detail_bullets(task: Task) -> List[str]:
    """The most granular view of a single task's effect — one bullet per commit."""
    out = []
    for c in task.landed_commits:
        out.append(f"✓ {_clean_subject(c.message)}")
    for c in task.reverted_commits:
        out.append(f"🔄 {_clean_subject(c.message)} (reverted)")
    if not task.commits:
        intent = task.sessions[0].user_prompts[0].splitlines()[0] if (
            task.sessions and task.sessions[0].user_prompts) else task.title
        out.append(f"⚫ nothing landed — {intent}")
    return out

"""Core data models: Session / Commit / Task / Dataset.

Hierarchy (also the Zoom In/Out levels):
    Portfolio > Project > Task > Session > Turn

A Task binds the token-burning sessions to the commits they produced. It is the
unit we attach *outcome context* to. We deliberately do NOT compute a synthetic
"value score" — outcomes such as refactors, exploration, or reverted work all
carry value that a naive metric would misjudge. We report what happened (cost +
factual outcome) and leave the value judgment to a human.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from enum import Enum
from typing import List, Optional

from . import pricing


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------
def _parse_dt(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    s = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    # Normalize to naive UTC so comparisons never raise on mixed tz-awareness.
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def _dt_str(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


# ---------------------------------------------------------------------------
# Turn: token usage of a single model call
# ---------------------------------------------------------------------------
@dataclass
class TurnUsage:
    timestamp: Optional[datetime]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_write_tokens
            + self.cache_read_tokens
        )

    @property
    def cost_usd(self) -> float:
        return pricing.cost_usd(
            self.model,
            self.input_tokens,
            self.output_tokens,
            self.cache_write_tokens,
            self.cache_read_tokens,
        )

    def to_dict(self) -> dict:
        d = asdict(self)
        d["timestamp"] = _dt_str(self.timestamp)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "TurnUsage":
        return cls(
            timestamp=_parse_dt(d.get("timestamp")),
            model=d.get("model", ""),
            input_tokens=int(d.get("input_tokens", 0)),
            output_tokens=int(d.get("output_tokens", 0)),
            cache_write_tokens=int(d.get("cache_write_tokens", 0)),
            cache_read_tokens=int(d.get("cache_read_tokens", 0)),
        )


# ---------------------------------------------------------------------------
# Session: one Claude Code session
# ---------------------------------------------------------------------------
@dataclass
class Session:
    session_id: str
    project: str = ""
    cwd: str = ""
    turns: List[TurnUsage] = field(default_factory=list)
    user_prompts: List[str] = field(default_factory=list)
    tool_calls: int = 0
    # Friction signal: tool errors, interruptions, repeated edits to the same file.
    retries: int = 0
    # Optional task identity from a Claude Code header / commit trailer.
    task_id: Optional[str] = None
    task_title: Optional[str] = None

    @property
    def start(self) -> Optional[datetime]:
        ts = [t.timestamp for t in self.turns if t.timestamp]
        return min(ts) if ts else None

    @property
    def end(self) -> Optional[datetime]:
        ts = [t.timestamp for t in self.turns if t.timestamp]
        return max(ts) if ts else None

    @property
    def cost_usd(self) -> float:
        return sum(t.cost_usd for t in self.turns)

    @property
    def total_tokens(self) -> int:
        return sum(t.total_tokens for t in self.turns)

    @property
    def output_tokens(self) -> int:
        return sum(t.output_tokens for t in self.turns)

    @property
    def models(self) -> List[str]:
        seen = []
        for t in self.turns:
            if t.model and t.model not in seen:
                seen.append(t.model)
        return seen

    @property
    def dominant_model(self) -> str:
        """The model that accounts for the most spend in this session."""
        spend: dict = {}
        for t in self.turns:
            spend[t.model] = spend.get(t.model, 0.0) + t.cost_usd
        if not spend:
            return ""
        return max(spend, key=spend.get)

    @property
    def prompt_chars(self) -> int:
        return sum(len(p) for p in self.user_prompts)

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "project": self.project,
            "cwd": self.cwd,
            "turns": [t.to_dict() for t in self.turns],
            "user_prompts": self.user_prompts,
            "tool_calls": self.tool_calls,
            "retries": self.retries,
            "task_id": self.task_id,
            "task_title": self.task_title,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Session":
        return cls(
            session_id=d["session_id"],
            project=d.get("project", ""),
            cwd=d.get("cwd", ""),
            turns=[TurnUsage.from_dict(t) for t in d.get("turns", [])],
            user_prompts=list(d.get("user_prompts", [])),
            tool_calls=int(d.get("tool_calls", 0)),
            retries=int(d.get("retries", 0)),
            task_id=d.get("task_id"),
            task_title=d.get("task_title"),
        )


# ---------------------------------------------------------------------------
# Commit: a single Git commit (the real outcome signal)
# ---------------------------------------------------------------------------
@dataclass
class Commit:
    sha: str
    author: str = ""
    timestamp: Optional[datetime] = None
    message: str = ""
    insertions: int = 0
    deletions: int = 0
    files_changed: int = 0
    project: str = ""
    reverted: bool = False  # whether this commit was later reverted
    session_id: Optional[str] = None  # session/task id carried in a commit trailer

    @property
    def churn(self) -> int:
        return self.insertions + self.deletions

    @property
    def short_sha(self) -> str:
        return self.sha[:8]

    @property
    def is_revert(self) -> bool:
        m = self.message.lower()
        return m.startswith("revert") or "this reverts commit" in m

    def to_dict(self) -> dict:
        d = asdict(self)
        d["timestamp"] = _dt_str(self.timestamp)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Commit":
        return cls(
            sha=d["sha"],
            author=d.get("author", ""),
            timestamp=_parse_dt(d.get("timestamp")),
            message=d.get("message", ""),
            insertions=int(d.get("insertions", 0)),
            deletions=int(d.get("deletions", 0)),
            files_changed=int(d.get("files_changed", 0)),
            project=d.get("project", ""),
            reverted=bool(d.get("reverted", False)),
            session_id=d.get("session_id"),
        )


# ---------------------------------------------------------------------------
# Outcome: a FACTUAL description of what a task produced.
# Not a value judgment — just context for a human to judge.
# ---------------------------------------------------------------------------
class Outcome(str, Enum):
    SHIPPED = "SHIPPED"        # produced commits that are still in the tree
    REVERTED = "REVERTED"      # produced commits, but they were reverted
    NO_OUTPUT = "NO_OUTPUT"    # spent cost and ran tools, but nothing landed
    QA_ONLY = "QA_ONLY"        # no tool calls — a question/answer session
    NEGLIGIBLE = "NEGLIGIBLE"  # spend below the floor; not worth analyzing

    @property
    def marker(self) -> str:
        return {
            "SHIPPED": "🟢",
            "REVERTED": "🔄",
            "NO_OUTPUT": "⚫",
            "QA_ONLY": "💬",
            "NEGLIGIBLE": "·",
        }[self.value]

    @property
    def label(self) -> str:
        return {
            "SHIPPED": "shipped",
            "REVERTED": "reverted",
            "NO_OUTPUT": "no recorded outcome",
            "QA_ONLY": "Q&A only",
            "NEGLIGIBLE": "negligible spend",
        }[self.value]


# ---------------------------------------------------------------------------
# Task: binds sessions to the commits they produced
# ---------------------------------------------------------------------------
@dataclass
class Task:
    id: str
    title: str = ""
    project: str = ""
    sessions: List[Session] = field(default_factory=list)
    commits: List[Commit] = field(default_factory=list)
    # Fields filled in by the analysis stage.
    difficulty: str = ""
    outcome: Optional[Outcome] = None
    notes: List[str] = field(default_factory=list)

    # --- cost side ---
    @property
    def cost_usd(self) -> float:
        return sum(s.cost_usd for s in self.sessions)

    @property
    def total_tokens(self) -> int:
        return sum(s.total_tokens for s in self.sessions)

    @property
    def output_tokens(self) -> int:
        return sum(s.output_tokens for s in self.sessions)

    @property
    def tool_calls(self) -> int:
        return sum(s.tool_calls for s in self.sessions)

    @property
    def retries(self) -> int:
        return sum(s.retries for s in self.sessions)

    @property
    def dominant_model(self) -> str:
        spend: dict = {}
        for s in self.sessions:
            for t in s.turns:
                spend[t.model] = spend.get(t.model, 0.0) + t.cost_usd
        return max(spend, key=spend.get) if spend else ""

    # --- outcome side (facts only) ---
    @property
    def landed_commits(self) -> List[Commit]:
        """Commits still in the tree (not reverted, and not reverts themselves)."""
        return [c for c in self.commits if not c.reverted and not c.is_revert]

    @property
    def reverted_commits(self) -> List[Commit]:
        return [c for c in self.commits if c.reverted]

    @property
    def files_touched(self) -> int:
        return sum(c.files_changed for c in self.landed_commits)

    @property
    def insertions(self) -> int:
        return sum(c.insertions for c in self.landed_commits)

    @property
    def deletions(self) -> int:
        return sum(c.deletions for c in self.landed_commits)

    @property
    def churn(self) -> int:
        return sum(c.churn for c in self.landed_commits)

    @property
    def has_output(self) -> bool:
        return len(self.landed_commits) > 0

    @property
    def cost_per_landed_commit(self) -> float:
        """Factual context: dollars spent per surviving commit."""
        n = len(self.landed_commits)
        return self.cost_usd / n if n else float("inf")

    @property
    def start(self) -> Optional[datetime]:
        ts = [s.start for s in self.sessions if s.start]
        return min(ts) if ts else None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "project": self.project,
            "sessions": [s.to_dict() for s in self.sessions],
            "commits": [c.to_dict() for c in self.commits],
            "difficulty": self.difficulty,
            "outcome": self.outcome.value if self.outcome else None,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Task":
        return cls(
            id=d["id"],
            title=d.get("title", ""),
            project=d.get("project", ""),
            sessions=[Session.from_dict(s) for s in d.get("sessions", [])],
            commits=[Commit.from_dict(c) for c in d.get("commits", [])],
            difficulty=d.get("difficulty", ""),
            outcome=Outcome(d["outcome"]) if d.get("outcome") else None,
            notes=list(d.get("notes", [])),
        )


# ---------------------------------------------------------------------------
# Dataset: a batch of sessions + commits — the entry point for analysis
# ---------------------------------------------------------------------------
@dataclass
class Dataset:
    sessions: List[Session] = field(default_factory=list)
    commits: List[Commit] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "sessions": [s.to_dict() for s in self.sessions],
            "commits": [c.to_dict() for c in self.commits],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Dataset":
        return cls(
            sessions=[Session.from_dict(s) for s in d.get("sessions", [])],
            commits=[Commit.from_dict(c) for c in d.get("commits", [])],
        )


def within(commit_ts: Optional[datetime], start: Optional[datetime],
           end: Optional[datetime], grace_min: int = 30) -> bool:
    """Whether a commit timestamp falls inside a session window (+ trailing grace)."""
    if commit_ts is None or start is None or end is None:
        return False
    return start - timedelta(minutes=5) <= commit_ts <= end + timedelta(minutes=grace_min)


def make_task_id(*parts: str) -> str:
    raw = "|".join(p for p in parts if p)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]

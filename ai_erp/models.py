"""核心数据模型：会话(Session) / 提交(Commit) / 任务(Task) / 数据集(Dataset)。

层级关系（也是 Zoom In/Out 的层级）：
    Portfolio(全局) > Project(项目) > Task(任务) > Session(会话) > Turn(单轮)
一个 Task 把"烧 token 的会话"和"落地的提交"绑在一起，是 ROI 计算的最小单元。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from enum import Enum
from typing import List, Optional

from . import pricing


# ---------------------------------------------------------------------------
# 时间工具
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
    # 统一去掉 tzinfo，按 naive UTC 处理，避免比较时报错
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def _dt_str(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


# ---------------------------------------------------------------------------
# Turn：单轮模型调用的 token 用量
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
# Session：一次 Claude Code 会话
# ---------------------------------------------------------------------------
@dataclass
class Session:
    session_id: str
    project: str = ""
    cwd: str = ""
    turns: List[TurnUsage] = field(default_factory=list)
    user_prompts: List[str] = field(default_factory=list)
    tool_calls: int = 0
    # 失败/重试信号：工具报错、被打断、重复编辑同一文件等的计数
    retries: int = 0
    # 可选：来自 Claude Code header / commit trailer 的任务标识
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
        """按花费最大的模型作为该会话的主力模型。"""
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
# Commit：一次 Git 提交（实际产出信号）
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
    reverted: bool = False  # 该提交后来是否被 revert 掉
    session_id: Optional[str] = None  # commit trailer 里带的会话/任务标识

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
# Verdict：任务价值判定
# ---------------------------------------------------------------------------
class Verdict(str, Enum):
    HIGH_VALUE = "HIGH_VALUE"   # ROI 高
    OK = "OK"                   # 正常
    LOW_VALUE = "LOW_VALUE"     # 投入产出比偏低
    ZERO_VALUE = "ZERO_VALUE"   # 完全没价值：烧了钱没有任何存活产出
    NEGATIVE = "NEGATIVE"       # 负价值：产出被回滚 / 纯抖动

    @property
    def emoji(self) -> str:
        return {
            "HIGH_VALUE": "🟢",
            "OK": "🟢",
            "LOW_VALUE": "🟡",
            "ZERO_VALUE": "⚫",
            "NEGATIVE": "🔴",
        }[self.value]


# ---------------------------------------------------------------------------
# Task：把会话 + 提交绑在一起的 ROI 单元
# ---------------------------------------------------------------------------
@dataclass
class Task:
    id: str
    title: str = ""
    project: str = ""
    sessions: List[Session] = field(default_factory=list)
    commits: List[Commit] = field(default_factory=list)
    # 由分析阶段回填的派生字段
    value_score: float = 0.0
    difficulty: str = ""
    verdict: Optional[Verdict] = None
    notes: List[str] = field(default_factory=list)

    # --- 成本侧 ---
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

    # --- 产出侧 ---
    @property
    def landed_commits(self) -> List[Commit]:
        """存活的提交（没被 revert 也不是 revert 本身）。"""
        return [c for c in self.commits if not c.reverted and not c.is_revert]

    @property
    def files_touched(self) -> int:
        return sum(c.files_changed for c in self.landed_commits)

    @property
    def churn(self) -> int:
        return sum(c.churn for c in self.landed_commits)

    @property
    def has_output(self) -> bool:
        return len(self.landed_commits) > 0

    # --- ROI ---
    @property
    def roi(self) -> float:
        """每美元产出的价值点。成本为 0 时返回 0 避免除零。"""
        c = self.cost_usd
        return self.value_score / c if c > 0 else 0.0

    @property
    def cost_per_commit(self) -> float:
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
            "value_score": self.value_score,
            "difficulty": self.difficulty,
            "verdict": self.verdict.value if self.verdict else None,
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
            value_score=float(d.get("value_score", 0.0)),
            difficulty=d.get("difficulty", ""),
            verdict=Verdict(d["verdict"]) if d.get("verdict") else None,
            notes=list(d.get("notes", [])),
        )


# ---------------------------------------------------------------------------
# Dataset：一批 Session + Commit，分析的入口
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
    """提交时间是否落在会话时间窗（含尾部宽限）内。"""
    if commit_ts is None or start is None or end is None:
        return False
    return start - timedelta(minutes=5) <= commit_ts <= end + timedelta(minutes=grace_min)


def make_task_id(*parts: str) -> str:
    raw = "|".join(p for p in parts if p)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]

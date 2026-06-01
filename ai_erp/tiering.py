"""任务分级 (3a)：评估任务难度，判断能否换更便宜的模型。

难度由"客观信号"打分（不看用了哪个模型，避免循环论证）：
  - 输出 token 量、工具调用次数、改动文件数、改动行数
  - 重试/报错次数（卡壳程度）、prompt 长度（需求复杂度）
分四档 T1(琐碎) / T2(简单) / T3(中等) / T4(复杂)。
若任务难度 ≤ T2 却用了 premium 档模型 -> 建议降配，并估算可省金额。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from . import pricing
from .models import Task

TIERS = ["T1", "T2", "T3", "T4"]
TIER_NAME = {"T1": "琐碎", "T2": "简单", "T3": "中等", "T4": "复杂"}


def difficulty_points(task: Task) -> float:
    """把多种信号汇成一个难度分（无上限，后面再分档）。"""
    pts = 0.0
    pts += task.output_tokens / 1500.0          # 每 1.5k 输出 +1
    pts += task.tool_calls * 0.7
    pts += task.files_touched * 1.2
    pts += task.churn / 120.0                    # 每 120 改动行 +1
    pts += task.retries * 1.5                    # 卡壳显著加难度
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
    """把当前各轮 token 按目标模型价格重算，估算节省额。"""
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
    """找出"难度低却用贵模型"的任务，给降配建议。"""
    recs: List[Recommendation] = []
    for t in tasks:
        if not t.sessions:
            continue
        diff = t.difficulty or grade(t)
        model = t.dominant_model
        tier = pricing.model_tier(model)
        cheaper = pricing.cheaper_alternative(model)
        # 难度 T1/T2 且当前不是经济档 -> 可降配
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
                    f"难度仅 {diff}({TIER_NAME[diff]})，却用了 {tier} 档模型；"
                    f"换 {cheaper} 预计省 ${savings:.3f}（约 "
                    f"{(savings / t.cost_usd * 100) if t.cost_usd else 0:.0f}%）。"
                ),
            ))
    return sorted(recs, key=lambda r: r.est_savings_usd, reverse=True)


def total_downgrade_savings(tasks: List[Task]) -> float:
    return round(sum(r.est_savings_usd for r in recommend_downgrades(tasks)), 3)

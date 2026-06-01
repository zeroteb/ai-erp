"""日常/周期任务的 A/B 测试 (3b)。

对"重复出现的同类任务"（按签名归组，如『跑测试』『写周报』『改 lint』），
按某个变量（默认=主力模型）拆成 A/B 两组，比较：
  平均成本、平均价值、平均 ROI、样本量，给出赢家与建议。
统计上用 Welch t 近似给一个"是否显著"的粗判（小样本仅作参考）。

签名怎么来：优先用 task.title 里的关键词归一化；也可由调用方显式打 label。
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from . import pricing
from .models import Task

# 把标题归一成"任务类型签名"的关键词规则
_SIGNATURE_RULES = [
    (re.compile(r"test|测试|单测|pytest|jest", re.I), "运行/编写测试"),
    (re.compile(r"lint|format|格式|规范", re.I), "lint/格式整理"),
    (re.compile(r"周报|日报|总结|summary|report", re.I), "周期性总结"),
    (re.compile(r"bug|修复|fix|报错", re.I), "缺陷修复"),
    (re.compile(r"重构|refactor", re.I), "重构"),
    (re.compile(r"文档|doc|readme|注释", re.I), "文档"),
    (re.compile(r"依赖|升级|bump|upgrade", re.I), "依赖升级"),
]


def signature(task: Task) -> str:
    title = task.title or ""
    for rx, name in _SIGNATURE_RULES:
        if rx.search(title):
            return name
    # 兜底：取标题前两个词
    words = re.findall(r"\w+", title.lower())
    return " ".join(words[:2]) if words else "其他"


def routine_groups(tasks: List[Task], min_size: int = 4) -> Dict[str, List[Task]]:
    """按签名归组，只保留达到最小样本量的"日常/周期"任务组。"""
    groups: Dict[str, List[Task]] = defaultdict(list)
    for t in tasks:
        if t.sessions:  # 排除孤儿提交任务
            groups[signature(t)].append(t)
    return {k: v for k, v in groups.items() if len(v) >= min_size}


@dataclass
class ArmStats:
    name: str
    n: int
    mean_cost: float
    mean_value: float
    mean_roi: float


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
    """Welch t 近似：|t| > 2 粗略当作显著（小样本仅供参考）。"""
    if len(a) < 2 or len(b) < 2:
        return False
    va, vb = _var(a), _var(b)
    denom = math.sqrt(va / len(a) + vb / len(b))
    if denom == 0:
        return False
    t = (_mean(a) - _mean(b)) / denom
    return abs(t) > 2.0


def _arm_stats(name: str, tasks: List[Task]) -> ArmStats:
    return ArmStats(
        name=name,
        n=len(tasks),
        mean_cost=round(_mean([t.cost_usd for t in tasks]), 4),
        mean_value=round(_mean([t.value_score for t in tasks]), 3),
        mean_roi=round(_mean([t.roi for t in tasks]), 3),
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
    stats.sort(key=lambda s: s.mean_roi, reverse=True)
    a, b = stats[0], stats[1]

    roi_a = [t.roi for t in arms[a.name]]
    roi_b = [t.roi for t in arms[b.name]]
    sig = _welch_significant(roi_a, roi_b)

    if a.mean_roi > b.mean_roi:
        winner = a.name
        rec = (
            f"『{a.name}』ROI 更高（{a.mean_roi} vs {b.mean_roi}）"
            f"且平均成本 ${a.mean_cost} vs ${b.mean_cost}。"
            + ("差异显著，建议把该类任务默认切到这一档。"
               if sig else "样本偏少差异未必显著，建议继续观察再固化。")
        )
    else:
        winner = None
        rec = "两组 ROI 接近，按更低成本的一组作为默认即可。"

    return ABResult(
        group=group, variable="模型档位",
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

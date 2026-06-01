"""任务价值判定 —— 重点：标出"完全没有价值"的任务。

判定优先级（从坏到好）：
  NEGATIVE   产出被回滚 / 纯抖动，越做越糟（value_score < 0）
  ZERO_VALUE 花了钱（≥ cost_floor）却没有任何存活产出，且不是纯问答
  LOW_VALUE  有产出但 ROI 落在后 25%
  OK / HIGH_VALUE  正常 / ROI 进前 25%

cost_floor 以下的小额会话不打 ZERO_VALUE（随手提问很正常，不算浪费）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .metrics import roi_percentile
from .models import Task, Verdict


@dataclass
class ValuePolicy:
    cost_floor: float = 0.05      # 低于此花费不判零价值（美元）
    low_pct: float = 25.0         # ROI 百分位低于此 = LOW_VALUE
    high_pct: float = 75.0        # 高于此 = HIGH_VALUE


DEFAULT_POLICY = ValuePolicy()


def classify(task: Task, peers: List[Task], policy: ValuePolicy = DEFAULT_POLICY) -> Verdict:
    # 没烧 token 就谈不上浪费（如纯人工提交、独立的 revert 清理）
    if task.cost_usd <= 0:
        return Verdict.OK

    # 负价值：有回滚或抖动导致分数为负
    if task.value_score < 0:
        return Verdict.NEGATIVE

    # 零价值：花了钱、没有存活产出、也不是纯问答会话
    if task.cost_usd >= policy.cost_floor and not task.has_output:
        # 纯问答（无工具调用、无文件改动）不算浪费，归 LOW_VALUE
        if task.tool_calls == 0:
            return Verdict.LOW_VALUE
        return Verdict.ZERO_VALUE

    if not task.has_output:
        # 花费很小且无产出：忽略不计为浪费
        return Verdict.OK

    pct = roi_percentile(peers, task)
    if pct <= policy.low_pct:
        return Verdict.LOW_VALUE
    if pct >= policy.high_pct:
        return Verdict.HIGH_VALUE
    return Verdict.OK


def annotate_verdicts(tasks: List[Task], policy: ValuePolicy = DEFAULT_POLICY) -> List[Task]:
    for t in tasks:
        t.verdict = classify(t, tasks, policy)
        _add_reason(t)
    return tasks


def _add_reason(task: Task) -> None:
    v = task.verdict
    if v == Verdict.ZERO_VALUE:
        task.notes.append(
            f"⚫ 完全没价值：花了 ${task.cost_usd:.2f}（{task.tool_calls} 次工具调用）"
            f"却没有任何存活提交。建议复盘是否方向错了或被废弃。"
        )
    elif v == Verdict.NEGATIVE:
        task.notes.append(
            "🔴 负价值：产出被回滚或纯抖动，本次投入未沉淀，优先复盘。"
        )
    elif v == Verdict.LOW_VALUE and task.has_output:
        task.notes.append(
            f"🟡 低 ROI：${task.cost_usd:.2f} 仅换来 {len(task.landed_commits)} 个提交"
            f"（每提交 ${task.cost_per_commit:.2f}），看看能不能拆小或换便宜模型。"
        )


def zero_value_tasks(tasks: List[Task]) -> List[Task]:
    """筛出"完全没价值"和"负价值"的任务，按花费从高到低。"""
    flagged = [t for t in tasks if t.verdict in (Verdict.ZERO_VALUE, Verdict.NEGATIVE)]
    return sorted(flagged, key=lambda t: t.cost_usd, reverse=True)


def wasted_spend(tasks: List[Task]) -> float:
    """被判零价值/负价值的任务总花费 = 可省下来的钱。"""
    return sum(t.cost_usd for t in zero_value_tasks(tasks))

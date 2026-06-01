"""价值评分与 ROI —— 回答"这笔 token 到底有没有创造价值"。

价值是个代理指标，不是真理。我们用"存活的产出"来近似：
  value_score = 文件覆盖 + 有效改动行（带边际递减）+ 提交完成度奖励
  - 只算 landed_commits（被 revert / churn 抖动的不算）
  - 改动行用 log 压缩，避免"刷行数"骗分（这正是 token maxing 的反模式）
  - 完全没有存活提交 -> value_score = 0

ROI = value_score / cost_usd（每美元价值点）。
所有权重都在 ValueWeights 里，可调，保证口径透明可解释。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List

from .models import Task


@dataclass
class ValueWeights:
    per_file: float = 2.0          # 每个被改文件的基础分
    per_log_churn: float = 6.0     # log10(1+改动行) 的系数
    per_commit_bonus: float = 3.0  # 每个存活提交的完成度奖励
    revert_penalty: float = 4.0    # 每个被回滚提交的扣分


DEFAULT_WEIGHTS = ValueWeights()


def value_score(task: Task, w: ValueWeights = DEFAULT_WEIGHTS) -> float:
    landed = task.landed_commits
    if not landed:
        # 没有存活产出：价值记 0，但回滚要倒扣（负价值）
        reverts = sum(1 for c in task.commits if c.reverted or c.is_revert)
        return -w.revert_penalty * reverts

    files = task.files_touched
    churn = task.churn
    score = (
        w.per_file * files
        + w.per_log_churn * math.log10(1 + churn)
        + w.per_commit_bonus * len(landed)
    )
    reverts = sum(1 for c in task.commits if c.reverted or c.is_revert)
    score -= w.revert_penalty * reverts
    return round(score, 3)


def annotate_value(tasks: List[Task], w: ValueWeights = DEFAULT_WEIGHTS) -> List[Task]:
    """给一批任务回填 value_score（原地修改并返回）。"""
    for t in tasks:
        t.value_score = value_score(t, w)
    return tasks


# --- 组合统计 ---
def portfolio_cost(tasks: List[Task]) -> float:
    return sum(t.cost_usd for t in tasks)


def portfolio_value(tasks: List[Task]) -> float:
    return sum(t.value_score for t in tasks)


def portfolio_roi(tasks: List[Task]) -> float:
    cost = portfolio_cost(tasks)
    return portfolio_value(tasks) / cost if cost > 0 else 0.0


def roi_percentile(tasks: List[Task], task: Task) -> float:
    """该任务 ROI 在全体中的百分位（0~100）。用于 zoom 时定位好坏。"""
    rois = sorted(t.roi for t in tasks if t.cost_usd > 0)
    if not rois:
        return 0.0
    below = sum(1 for r in rois if r <= task.roi)
    return round(100.0 * below / len(rois), 1)

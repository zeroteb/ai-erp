"""分析流水线：把 Dataset 跑成已标注好的 Task 列表。

顺序固定：关联 -> 价值评分 -> 难度分级 -> 价值判定。
后续所有报表（zoom / optimize / tiering / abtest / valuecheck）都吃这批 Task。
"""
from __future__ import annotations

from typing import List

from .correlate import correlate
from .metrics import ValueWeights, annotate_value
from .models import Dataset, Task
from .tiering import annotate_difficulty
from .valuecheck import ValuePolicy, annotate_verdicts


def analyze(dataset: Dataset,
            weights: ValueWeights = None,
            policy: ValuePolicy = None,
            grace_min: int = 30) -> List[Task]:
    tasks = correlate(dataset, grace_min=grace_min)
    annotate_value(tasks, weights or ValueWeights())
    annotate_difficulty(tasks)
    annotate_verdicts(tasks, policy or ValuePolicy())
    return tasks

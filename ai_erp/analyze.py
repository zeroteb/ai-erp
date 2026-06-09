"""Analysis pipeline: turn a Dataset into a list of annotated Tasks.

Fixed order: correlate -> grade difficulty -> classify outcome.
Every downstream report (zoom / optimize / tiering / abtest / flag) consumes
these Tasks. Note there is no value/ROI step — we annotate outcome context only.
"""
from __future__ import annotations

from typing import List

from .correlate import correlate
from .models import Dataset, Task
from .outcomes import OutcomePolicy, annotate_outcomes
from .tiering import annotate_difficulty


def analyze(dataset: Dataset,
            policy: OutcomePolicy = None,
            grace_min: int = 30) -> List[Task]:
    tasks = correlate(dataset, grace_min=grace_min)
    annotate_difficulty(tasks)
    annotate_outcomes(tasks, policy or OutcomePolicy())
    return tasks

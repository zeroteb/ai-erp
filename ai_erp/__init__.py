"""ai-erp: an AI ERP that moves teams from "token maxing" to "ROI maxing".

The idea: don't just track how many tokens you burned — track what each dollar
of tokens actually produced. The data sources are Claude Code session logs
(the cost side) and Git commits (the outcome side). We surface *outcome context*
and leave the value judgment to a human.
"""

__version__ = "0.1.0"

from .models import TurnUsage, Session, Commit, Task, Dataset, Outcome

__all__ = [
    "TurnUsage",
    "Session",
    "Commit",
    "Task",
    "Dataset",
    "Outcome",
    "__version__",
]

"""ai-erp: 把 "token maxing" 转成 "ROI maxing" 的 AI ERP 工具。

核心理念：不要只看烧了多少 token，要看每一块钱 token 到底产出了多少价值。
数据来源是 Claude Code 的会话日志（token 消耗）+ Git 提交（实际产出）。
"""

__version__ = "0.1.0"

from .models import TurnUsage, Session, Commit, Task, Dataset, Verdict

__all__ = [
    "TurnUsage",
    "Session",
    "Commit",
    "Task",
    "Dataset",
    "Verdict",
    "__version__",
]

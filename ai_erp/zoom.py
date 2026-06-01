"""Zoom In / Zoom Out (1c)：在不同层级看 token 是否真在创造价值。

层级： portfolio(全局) -> project(项目) -> task(任务) -> session(会话)
- zoom_out：往上汇总，看大盘 ROI / 成本 / 价值 / 浪费占比
- zoom_in：往下钻取，定位是哪个项目/任务/会话把钱烧掉了

每个节点都带统一的指标块（cost / value / roi / wasted），保证逐层口径一致、可对账。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import List, Optional

from .models import Task, Verdict

LEVELS = ["portfolio", "project", "task", "session"]


@dataclass
class Node:
    level: str
    name: str
    cost_usd: float = 0.0
    value_score: float = 0.0
    tokens: int = 0
    n_tasks: int = 0
    wasted_usd: float = 0.0       # 零价值/负价值任务的花费
    verdict: Optional[str] = None
    children: List["Node"] = field(default_factory=list)
    ref: object = None            # 关联的 Task（task 层用）

    @property
    def roi(self) -> float:
        return round(self.value_score / self.cost_usd, 3) if self.cost_usd > 0 else 0.0

    @property
    def waste_ratio(self) -> float:
        return round(self.wasted_usd / self.cost_usd, 3) if self.cost_usd > 0 else 0.0

    def to_dict(self, depth: int = 99) -> dict:
        d = {
            "level": self.level,
            "name": self.name,
            "cost_usd": round(self.cost_usd, 4),
            "value_score": round(self.value_score, 3),
            "roi": self.roi,
            "tokens": self.tokens,
            "n_tasks": self.n_tasks,
            "wasted_usd": round(self.wasted_usd, 4),
            "waste_ratio": self.waste_ratio,
        }
        if self.verdict:
            d["verdict"] = self.verdict
        if depth > 0 and self.children:
            d["children"] = [c.to_dict(depth - 1) for c in self.children]
        return d


def _is_wasted(t: Task) -> bool:
    return t.verdict in (Verdict.ZERO_VALUE, Verdict.NEGATIVE)


def _task_node(t: Task) -> Node:
    children = [
        Node(level="session", name=s.session_id[:12],
             cost_usd=s.cost_usd, tokens=s.total_tokens)
        for s in t.sessions
    ]
    return Node(
        level="task", name=t.title[:60] or t.id, cost_usd=t.cost_usd,
        value_score=t.value_score, tokens=t.total_tokens, n_tasks=1,
        wasted_usd=t.cost_usd if _is_wasted(t) else 0.0,
        verdict=t.verdict.value if t.verdict else None,
        children=children, ref=t,
    )


def build_tree(tasks: List[Task]) -> Node:
    """构建 portfolio -> project -> task -> session 的完整树。"""
    by_project = defaultdict(list)
    for t in tasks:
        by_project[t.project or "unknown"].append(t)

    root = Node(level="portfolio", name="全部")
    for proj, ptasks in sorted(by_project.items()):
        pnode = Node(level="project", name=proj)
        for t in sorted(ptasks, key=lambda x: x.cost_usd, reverse=True):
            tn = _task_node(t)
            pnode.children.append(tn)
            pnode.cost_usd += tn.cost_usd
            pnode.value_score += tn.value_score
            pnode.tokens += tn.tokens
            pnode.n_tasks += 1
            pnode.wasted_usd += tn.wasted_usd
        root.children.append(pnode)
        root.cost_usd += pnode.cost_usd
        root.value_score += pnode.value_score
        root.tokens += pnode.tokens
        root.n_tasks += pnode.n_tasks
        root.wasted_usd += pnode.wasted_usd
    return root


def zoom_out(tasks: List[Task]) -> Node:
    """最高层视角：只到 project 一层的大盘。"""
    root = build_tree(tasks)
    # 截断到 project：丢掉 task 子节点
    for p in root.children:
        p.children = []
    return root


def zoom_in(tasks: List[Task], target: str) -> Optional[Node]:
    """钻取到某个项目，展开其任务（再下一层是 session）。

    target 匹配项目名子串。
    """
    root = build_tree(tasks)
    for p in root.children:
        if target.lower() in p.name.lower():
            return p
    return None


def level_summary(tasks: List[Task], level: str) -> List[Node]:
    """返回指定层级的扁平节点列表（按成本降序），用于表格展示。"""
    root = build_tree(tasks)
    if level == "portfolio":
        return [root]
    if level == "project":
        return sorted(root.children, key=lambda n: n.cost_usd, reverse=True)
    if level == "task":
        nodes = [tn for p in root.children for tn in p.children]
        return sorted(nodes, key=lambda n: n.cost_usd, reverse=True)
    if level == "session":
        nodes = [c for p in root.children for tn in p.children for c in tn.children]
        return sorted(nodes, key=lambda n: n.cost_usd, reverse=True)
    raise ValueError(f"未知层级: {level}（可选 {LEVELS}）")

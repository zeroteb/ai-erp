"""成本优化 (2)：分析高消耗任务，找优化空间并给出可执行的 prompt/建议。

针对每个高消耗任务跑一组"规则探针"，命中就产出一条带改进 prompt 的建议。
覆盖几类典型浪费：
  - 缓存命中率低（context 没复用，反复重读）
  - 输出 token 暴涨（让模型整篇重写而不是给 diff）
  - 工具调用/重试过多（需求不清导致来回试探）
  - 难度低却用贵模型（转交 tiering 处理）
  - 零价值/负价值（转交 valuecheck，这里只汇总）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .models import Task, Verdict
from .tiering import recommend_downgrades


@dataclass
class Suggestion:
    code: str
    title: str
    detail: str
    prompt: str = ""           # 可直接复制给 Claude Code 用的改进指令
    est_savings_usd: float = 0.0


@dataclass
class TaskOptimization:
    task: Task
    suggestions: List[Suggestion] = field(default_factory=list)

    @property
    def est_savings_usd(self) -> float:
        return round(sum(s.est_savings_usd for s in self.suggestions), 4)


def _cache_stats(task: Task):
    fresh = 0   # input + cache_write（首次读入 context 的代价）
    reread = 0  # cache_read（命中缓存）
    output = 0
    for s in task.sessions:
        for t in s.turns:
            fresh += t.input_tokens + t.cache_write_tokens
            reread += t.cache_read_tokens
            output += t.output_tokens
    return fresh, reread, output


def analyze_task(task: Task) -> TaskOptimization:
    opt = TaskOptimization(task=task)
    fresh, reread, output = _cache_stats(task)

    # 1) 缓存命中率低：大量重复读入而非命中缓存
    read_total = fresh + reread
    if read_total > 0:
        hit = reread / read_total
        if read_total > 50_000 and hit < 0.3:
            opt.suggestions.append(Suggestion(
                code="LOW_CACHE_HIT",
                title="缓存命中率低，context 在反复重读",
                detail=f"输入侧 {read_total:,} tokens，命中率仅 {hit*100:.0f}%。",
                prompt=(
                    "把稳定不变的背景（架构说明、规范、长文件）放在对话最前面并保持不动，"
                    "只在末尾追加新增量；不要每轮粘贴整个文件，改用文件引用或只贴改动片段。"
                ),
                est_savings_usd=round(task.cost_usd * 0.15, 4),
            ))

    # 2) 输出 token 暴涨：可能在让模型整篇重写
    if output > 20_000:
        opt.suggestions.append(Suggestion(
            code="HIGH_OUTPUT",
            title="输出 token 偏高，疑似整篇重写",
            detail=f"累计输出 {output:,} tokens。",
            prompt=(
                "要求只输出 unified diff / 受影响的最小代码块，"
                "并明确‘不要复述未改动的代码’；需要解释时单独简短给出。"
            ),
            est_savings_usd=round(task.cost_usd * 0.12, 4),
        ))

    # 3) 工具调用 / 重试过多：需求不清导致来回试探
    if task.tool_calls >= 25 or task.retries >= 3:
        opt.suggestions.append(Suggestion(
            code="EXCESSIVE_ITERATION",
            title="工具调用/重试过多，来回试探",
            detail=f"{task.tool_calls} 次工具调用、{task.retries} 次报错重试。",
            prompt=(
                "开工前先让模型用 3-5 条要点复述需求与验收标准并确认，"
                "再一次性给出涉及的文件清单；先出方案、确认后再改代码，减少试错回合。"
            ),
            est_savings_usd=round(task.cost_usd * 0.20, 4),
        ))

    # 4) 零价值/负价值：最该砍的成本
    if task.verdict in (Verdict.ZERO_VALUE, Verdict.NEGATIVE):
        opt.suggestions.append(Suggestion(
            code="NO_VALUE",
            title="本次投入没有沉淀价值",
            detail=f"判定 {task.verdict.value}，花费 ${task.cost_usd:.2f}。",
            prompt=(
                "这类任务先用最便宜模型做‘可行性/方向’预研，确认有价值再投入；"
                "或拆成更小、可验收的子任务，避免一口气烧在没结果的方向上。"
            ),
            est_savings_usd=round(task.cost_usd, 4),  # 理论上全可省
        ))

    return opt


def high_consumption_tasks(tasks: List[Task], top: int = 10,
                           min_cost: float = 0.0) -> List[Task]:
    pool = [t for t in tasks if t.cost_usd >= min_cost]
    return sorted(pool, key=lambda t: t.cost_usd, reverse=True)[:top]


def optimize(tasks: List[Task], top: int = 10) -> List[TaskOptimization]:
    """对高消耗任务批量分析，只返回有可行建议的。"""
    results = []
    for t in high_consumption_tasks(tasks, top=top):
        opt = analyze_task(t)
        if opt.suggestions:
            results.append(opt)
    # 叠加降配建议带来的节省（来自 tiering），并入对应任务
    downgrades = {r.task.id: r for r in recommend_downgrades(tasks)}
    for opt in results:
        r = downgrades.get(opt.task.id)
        if r and not any(s.code == "DOWNGRADE_MODEL" for s in opt.suggestions):
            opt.suggestions.append(Suggestion(
                code="DOWNGRADE_MODEL",
                title="可换更便宜的模型",
                detail=r.rationale,
                prompt=f"该类任务默认改用 {r.suggested_model} 模型执行。",
                est_savings_usd=r.est_savings_usd,
            ))
    return sorted(results, key=lambda o: o.est_savings_usd, reverse=True)


def total_optimization_savings(tasks: List[Task], top: int = 10) -> float:
    return round(sum(o.est_savings_usd for o in optimize(tasks, top)), 3)

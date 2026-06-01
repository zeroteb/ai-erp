"""报表渲染：把分析结果输出成终端文本 / Markdown。

每个区块对应需求里的一项功能，方便逐项对照：
  summary      1(a) 投入↔产出 大盘
  zoom         1(c) Zoom In/Out
  optimize     2    成本优化建议
  tier         3(a) 难度分级 + 降配
  abtest       3(b) A/B 测试
  flag         零价值任务标记
"""
from __future__ import annotations

from typing import List

from . import abtest as ab
from . import metrics, optimize as opt, tiering, valuecheck, zoom
from .models import Task, Verdict


def _bar(ratio: float, width: int = 16) -> str:
    ratio = max(0.0, min(1.0, ratio))
    filled = int(round(ratio * width))
    return "█" * filled + "░" * (width - filled)


def _money(x: float) -> str:
    return f"${x:,.2f}"


# ---------------------------------------------------------------------------
def render_summary(tasks: List[Task]) -> str:
    cost = metrics.portfolio_cost(tasks)
    value = metrics.portfolio_value(tasks)
    roi = metrics.portfolio_roi(tasks)
    wasted = valuecheck.wasted_spend(tasks)
    n_zero = len(valuecheck.zero_value_tasks(tasks))
    real_tasks = [t for t in tasks if t.sessions]

    lines = [
        "=" * 60,
        " AI ERP · 投入 ↔ 产出 总览 (Statistics & Value Assessment)",
        "=" * 60,
        f"  任务数         : {len(real_tasks)}  (会话型) / {len(tasks)} 总",
        f"  总成本         : {_money(cost)}",
        f"  总价值分       : {value:.1f}",
        f"  组合 ROI       : {roi:.2f}  价值分/美元",
        f"  浪费支出       : {_money(wasted)}  ({(wasted/cost*100 if cost else 0):.0f}% of 总成本)",
        f"  零/负价值任务  : {n_zero} 个",
        "-" * 60,
        f"  可省合计(估)   : {_money(_total_savings(tasks))}",
        "    ├─ 降配模型 : " + _money(tiering.total_downgrade_savings(tasks)),
        "    ├─ 砍零价值 : " + _money(wasted),
        "    └─ 流程优化 : " + _money(opt.total_optimization_savings(tasks)),
        "=" * 60,
    ]
    return "\n".join(lines)


def _total_savings(tasks: List[Task]) -> float:
    # 去重：零价值的钱不重复计入降配/流程（取并集近似为三者相加上限）
    return round(
        valuecheck.wasted_spend(tasks)
        + tiering.total_downgrade_savings(tasks)
        + opt.total_optimization_savings(tasks),
        2,
    )


# ---------------------------------------------------------------------------
def render_zoom(tasks: List[Task], level: str = "project", target: str = None) -> str:
    if target:
        node = zoom.zoom_in(tasks, target)
        if node is None:
            return f"未找到项目: {target}"
        out = [f"🔍 Zoom In · 项目「{node.name}」  {_money(node.cost_usd)}  ROI {node.roi}"]
        out.append("-" * 60)
        for tn in sorted(node.children, key=lambda n: n.cost_usd, reverse=True):
            mark = Verdict(tn.verdict).emoji if tn.verdict else "  "
            out.append(f"  {mark} {_money(tn.cost_usd):>9}  ROI {tn.roi:>6}  {tn.name}")
        return "\n".join(out)

    nodes = zoom.level_summary(tasks, level)
    title = {"portfolio": "全局", "project": "项目", "task": "任务", "session": "会话"}.get(level, level)
    out = [f"🔭 Zoom · 按「{title}」层级", "-" * 60,
           f"  {'成本':>10}  {'ROI':>6}  {'浪费%':>6}  名称"]
    for n in nodes:
        out.append(f"  {_money(n.cost_usd):>10}  {n.roi:>6}  {n.waste_ratio*100:>5.0f}%  {n.name}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_flags(tasks: List[Task]) -> str:
    flagged = valuecheck.zero_value_tasks(tasks)
    if not flagged:
        return "✅ 没有发现完全没价值的任务。"
    total = valuecheck.wasted_spend(tasks)
    out = [
        "⚫ 完全没价值 / 负价值任务  (建议优先砍掉)",
        f"   合计浪费 {_money(total)}",
        "=" * 60,
    ]
    for t in flagged:
        v = t.verdict
        out.append(f"{v.emoji} [{v.value}] {_money(t.cost_usd)}  · {t.title}")
        out.append(f"     项目 {t.project} | 工具调用 {t.tool_calls} | 存活提交 {len(t.landed_commits)}")
        for note in t.notes:
            out.append(f"     ↳ {note}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_optimize(tasks: List[Task], top: int = 10) -> str:
    results = opt.optimize(tasks, top=top)
    if not results:
        return "✅ 高消耗任务里没发现明显优化空间。"
    out = ["💡 成本优化建议 (高消耗任务)", "=" * 60]
    for o in results:
        t = o.task
        out.append(f"\n▶ {t.title}  ({_money(t.cost_usd)}, 预计可省 {_money(o.est_savings_usd)})")
        for s in o.suggestions:
            out.append(f"   • [{s.code}] {s.title}  (省≈{_money(s.est_savings_usd)})")
            out.append(f"     {s.detail}")
            if s.prompt:
                out.append(f"     📝 改进 prompt: {s.prompt}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_tiering(tasks: List[Task]) -> str:
    recs = tiering.recommend_downgrades(tasks)
    out = ["🎚️  任务分级 & 降配建议 (Task Tiering)", "=" * 60]
    # 难度分布
    dist = {}
    for t in tasks:
        if t.sessions:
            dist[t.difficulty] = dist.get(t.difficulty, 0) + 1
    out.append("  难度分布: " + ", ".join(
        f"{k}({tiering.TIER_NAME.get(k, '')})={dist.get(k, 0)}" for k in tiering.TIERS))
    out.append("-" * 60)
    if not recs:
        out.append("  ✅ 没有发现‘低难度用贵模型’的任务。")
        return "\n".join(out)
    out.append(f"  可降配任务 {len(recs)} 个，合计省 {_money(tiering.total_downgrade_savings(tasks))}:")
    for r in recs:
        out.append(f"   • {r.task.title[:50]}")
        out.append(f"     {r.current_model} → {r.suggested_model} | {r.rationale}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_abtest(tasks: List[Task], min_size: int = 4) -> str:
    results = ab.run_ab_tests(tasks, min_size=min_size)
    out = ["🧪 A/B 测试 (日常/周期任务)", "=" * 60]
    if not results:
        out.append(f"  样本不足（每组需 ≥{min_size} 个同类任务）。继续积累数据后再看。")
        return "\n".join(out)
    for r in results:
        out.append(f"\n▶ 任务类型「{r.group}」  变量: {r.variable}")
        for arm in [r.arm_a, r.arm_b, *r.extra_arms]:
            star = " ⭐" if arm.name == r.winner else ""
            out.append(f"   - {arm.name:<10} n={arm.n}  成本均值 {_money(arm.mean_cost)}"
                       f"  价值均值 {arm.mean_value}  ROI {arm.mean_roi}{star}")
        sig = "显著" if r.significant else "不显著"
        out.append(f"   结论({sig}): {r.recommendation}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_full(tasks: List[Task]) -> str:
    return "\n\n".join([
        render_summary(tasks),
        render_zoom(tasks, "project"),
        render_flags(tasks),
        render_optimize(tasks),
        render_tiering(tasks),
        render_abtest(tasks),
    ])

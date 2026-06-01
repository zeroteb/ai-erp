"""Report rendering: turn analysis results into terminal text / Markdown.

Each block maps to one feature so it's easy to cross-check:
  summary      1(a) cost <-> outcome overview
  zoom         1(c) Zoom In/Out
  optimize     2    cost optimization suggestions
  tier         3(a) difficulty tiering + downgrade
  abtest       3(b) A/B testing
  flag         tasks with no recorded outcome
"""
from __future__ import annotations

from typing import List

from . import abtest as ab
from . import optimize as opt
from . import outcomes, tiering, zoom
from .models import Outcome, Task


def _money(x: float) -> str:
    return f"${x:,.2f}"


def _cpl(x: float) -> str:
    return "—" if x == float("inf") else f"${x:,.2f}"


# ---------------------------------------------------------------------------
def render_summary(tasks: List[Task]) -> str:
    cost = outcomes.total_cost(tasks)
    real_tasks = [t for t in tasks if t.sessions]
    landed = sum(len(t.landed_commits) for t in tasks)
    no_out = outcomes.spend_without_outcome(tasks)
    dist = outcomes.outcome_distribution(tasks)

    lines = [
        "=" * 62,
        " AI ERP · Cost <-> Outcome overview",
        "=" * 62,
        f"  Tasks (with sessions) : {len(real_tasks)}  / {len(tasks)} total",
        f"  Total cost            : {_money(cost)}",
        f"  Commits landed        : {landed}",
        f"  No-outcome spend      : {_money(no_out)}"
        f"  ({(no_out/cost*100 if cost else 0):.0f}% of total) — worth reviewing",
        "-" * 62,
        "  Outcome breakdown:",
    ]
    order = [Outcome.SHIPPED, Outcome.REVERTED, Outcome.NO_OUTPUT,
             Outcome.QA_ONLY, Outcome.NEGLIGIBLE]
    for o in order:
        n = dist.get(o.value, 0)
        if n:
            lines.append(f"    {o.marker} {o.label:<22} {n}")
    lines += [
        "-" * 62,
        "  Estimated reducible cost (you decide if it's waste):",
        "    ├─ model downgrade : " + _money(tiering.total_downgrade_savings(tasks)),
        "    ├─ no-outcome spend: " + _money(no_out),
        "    └─ process tweaks  : " + _money(opt.total_optimization_savings(tasks)),
        "=" * 62,
        "  Note: outcome context only — no value/ROI score is computed.",
        "  A reverted refactor or an exploration can still be valuable.",
        "=" * 62,
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
def render_zoom(tasks: List[Task], level: str = "project", target: str = None) -> str:
    if target:
        node = zoom.zoom_in(tasks, target)
        if node is None:
            return f"Project not found: {target}"
        out = [f"🔍 Zoom In · project '{node.name}'  {_money(node.cost_usd)}  "
               f"· {node.landed_commits} commits  · {_cpl(node.cost_per_landed)}/commit"]
        out.append("-" * 62)
        for tn in sorted(node.children, key=lambda n: n.cost_usd, reverse=True):
            mark = Outcome(tn.outcome).marker if tn.outcome else "  "
            out.append(f"  {mark} {_money(tn.cost_usd):>9}  {tn.landed_commits:>2} commits  {tn.name}")
        return "\n".join(out)

    nodes = zoom.level_summary(tasks, level)
    out = [f"🔭 Zoom · by '{level}'", "-" * 62,
           f"  {'cost':>10}  {'commits':>7}  {'$/commit':>9}  {'no-out%':>7}  name"]
    for n in nodes:
        out.append(f"  {_money(n.cost_usd):>10}  {n.landed_commits:>7}  "
                   f"{_cpl(n.cost_per_landed):>9}  {n.no_outcome_ratio*100:>6.0f}%  {n.name}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_flags(tasks: List[Task]) -> str:
    flagged = outcomes.no_outcome_tasks(tasks)
    if not flagged:
        return "✅ No tasks with unexplained no-outcome spend."
    total = outcomes.spend_without_outcome(tasks)
    out = [
        "⚫ Tasks with no recorded outcome (worth a review — not necessarily waste)",
        f"   {_money(total)} spent here in total",
        "=" * 62,
    ]
    for t in flagged:
        out.append(f"⚫ {_money(t.cost_usd)}  · {t.title}")
        out.append(f"     {outcomes.outcome_context(t)}  | project {t.project}")
        for note in t.notes:
            out.append(f"     ↳ {note}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_optimize(tasks: List[Task], top: int = 10) -> str:
    results = opt.optimize(tasks, top=top)
    if not results:
        return "✅ No obvious optimization room among high-consumption tasks."
    out = ["💡 Cost optimization suggestions (high-consumption tasks)", "=" * 62]
    for o in results:
        t = o.task
        out.append(f"\n▶ {t.title}  ({_money(t.cost_usd)}, est. reducible {_money(o.est_savings_usd)})")
        out.append(f"   outcome: {outcomes.outcome_context(t)}")
        for s in o.suggestions:
            out.append(f"   • [{s.code}] {s.title}  (~{_money(s.est_savings_usd)})")
            out.append(f"     {s.detail}")
            if s.prompt:
                out.append(f"     📝 prompt: {s.prompt}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_tiering(tasks: List[Task]) -> str:
    recs = tiering.recommend_downgrades(tasks)
    out = ["🎚️  Task tiering & downgrade suggestions", "=" * 62]
    dist = {}
    for t in tasks:
        if t.sessions:
            dist[t.difficulty] = dist.get(t.difficulty, 0) + 1
    out.append("  Difficulty mix: " + ", ".join(
        f"{k}({tiering.TIER_NAME.get(k, '')})={dist.get(k, 0)}" for k in tiering.TIERS))
    out.append("-" * 62)
    if not recs:
        out.append("  ✅ No 'low difficulty on an expensive model' tasks found.")
        return "\n".join(out)
    out.append(f"  {len(recs)} downgradable task(s), "
               f"est. total saving {_money(tiering.total_downgrade_savings(tasks))}:")
    for r in recs:
        out.append(f"   • {r.task.title[:50]}")
        out.append(f"     {r.current_model} → {r.suggested_model} | {r.rationale}")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def render_abtest(tasks: List[Task], min_size: int = 4) -> str:
    results = ab.run_ab_tests(tasks, min_size=min_size)
    out = ["🧪 A/B testing (routine / periodic tasks)", "=" * 62]
    if not results:
        out.append(f"  Not enough samples (need >= {min_size} similar tasks per group). "
                   "Keep collecting data.")
        return "\n".join(out)
    for r in results:
        out.append(f"\n▶ Task type '{r.group}'  · variable: {r.variable}")
        for arm in [r.arm_a, r.arm_b, *r.extra_arms]:
            star = " ⭐" if arm.name == r.winner else ""
            out.append(f"   - {arm.name:<10} n={arm.n}  avg cost {_money(arm.mean_cost)}"
                       f"  ship {arm.ship_rate}  {_cpl(arm.cost_per_landed)}/commit{star}")
        sig = "significant" if r.significant else "not significant"
        out.append(f"   Verdict ({sig}): {r.recommendation}")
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

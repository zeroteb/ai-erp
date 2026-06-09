"""Report rendering: turn analysis results into terminal text / Markdown.

Guiding rule: we quantify the *money* (cost), never the *result*. Effects are
described as bullet points; whether they were worth the spend is a human call.

  summary      1(a) what did this spend produce? (cost + effect bullets)
  zoom         1(c) Zoom In/Out across levels
  optimize     2    cost optimization suggestions
  tier         3(a) difficulty tiering + downgrade
  abtest       3(b) A/B testing (cheaper variant for routine tasks)
  flag         tasks that spent money but left no recorded outcome
"""
from __future__ import annotations

from typing import List

from . import abtest as ab
from . import effects, optimize as opt, outcomes, tiering, zoom
from .models import Task


def _money(x: float) -> str:
    return f"${x:,.2f}"


# ---------------------------------------------------------------------------
def render_summary(tasks: List[Task]) -> str:
    cost = outcomes.total_cost(tasks)
    no_out = outcomes.spend_without_outcome(tasks)
    bullets = effects.effect_bullets(tasks)

    lines = [
        "=" * 62,
        " AI ERP · What did this spend produce?",
        "=" * 62,
        "  Scope : portfolio (all projects)",
        f"  Spend : {_money(cost)}",
        "",
        "  Effect of this spend (you decide if it was worth it):",
    ]
    for b in bullets:
        lines.append("    " + b)
    lines += [
        "",
        "  Where the money could move (cost-side only, not a value call):",
    ]
    if no_out > 0:
        lines.append(f"    • {_money(no_out)} left no recorded outcome — worth a review")
    dg = tiering.total_downgrade_savings(tasks)
    if dg > 0:
        lines.append(f"    • ~{_money(dg)} could shift to cheaper models on low-difficulty work")
    if no_out <= 0 and dg <= 0:
        lines.append("    • nothing obvious — spend is tracking with output")
    lines += [
        "=" * 62,
        "  Zoom in:  aierp zoom --into <project|task>",
        "=" * 62,
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
def render_zoom(tasks: List[Task], level: str = "project", target: str = None) -> str:
    if target:
        # Try a project first, then fall back to a task.
        node = zoom.zoom_in_project(tasks, target)
        if node is not None:
            out = [f"🔍 Zoom In · project '{node.name}'  —  {_money(node.cost_usd)}",
                   "  Effect of this spend:"]
            for b in node.effects:
                out.append("    " + b)
            out.append("")
            out.append("  Tasks (zoom in further: aierp zoom --into '<task>'):")
            for tn in node.children:
                out.append(f"    · {_money(tn.cost_usd):>8}  {tn.name}")
            return "\n".join(out)
        node = zoom.zoom_in_task(tasks, target)
        if node is None:
            return f"No project or task matched: {target}"
        out = [f"🔍 Zoom In · task '{node.name}'  —  {_money(node.cost_usd)}",
               "  What this money produced:"]
        for b in node.effects:
            out.append("    " + b)
        return "\n".join(out)

    # No target: list a level.
    if level == "portfolio":
        root = zoom.build_tree(tasks)
        out = [f"🔭 Zoom Out · portfolio  —  {_money(root.cost_usd)}",
               "  Effect of this spend:"]
        for b in root.effects:
            out.append("    " + b)
        return "\n".join(out)

    root = zoom.build_tree(tasks)
    if level == "project":
        out = ["🔭 Zoom · by project"]
        for p in sorted(root.children, key=lambda n: n.cost_usd, reverse=True):
            out.append("-" * 62)
            out.append(f"  {p.name}  —  {_money(p.cost_usd)}")
            for b in p.effects:
                out.append("    " + b)
        return "\n".join(out)

    if level == "task":
        out = ["🔭 Zoom · by task", "-" * 62]
        nodes = [tn for p in root.children for tn in p.children]
        for tn in sorted(nodes, key=lambda n: n.cost_usd, reverse=True):
            out.append(f"  {_money(tn.cost_usd):>8}  {tn.name}")
            for b in tn.effects:
                out.append("            " + b)
        return "\n".join(out)

    return f"unknown level: {level}"


# ---------------------------------------------------------------------------
def render_flags(tasks: List[Task]) -> str:
    flagged = outcomes.no_outcome_tasks(tasks)
    if not flagged:
        return "✅ No tasks with unexplained no-outcome spend."
    total = outcomes.spend_without_outcome(tasks)
    out = [
        "⚫ Spend that left no recorded outcome (worth a review — not necessarily waste)",
        f"   {_money(total)} total",
        "=" * 62,
    ]
    for t in flagged:
        out.append(f"⚫ {_money(t.cost_usd)}  · {t.title}  (project {t.project})")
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
    out = ["🧪 A/B testing (routine / periodic tasks) — compares cost, not quality", "=" * 62]
    if not results:
        out.append(f"  Not enough samples (need >= {min_size} similar tasks per group). "
                   "Keep collecting data.")
        return "\n".join(out)
    for r in results:
        out.append(f"\n▶ Task type '{r.group}'  · variable: {r.variable}")
        for arm in [r.arm_a, r.arm_b, *r.extra_arms]:
            star = " ⭐" if arm.name == r.winner else ""
            out.append(f"   - {arm.name:<10} n={arm.n}  avg cost {_money(arm.mean_cost)}"
                       f"  total {_money(arm.total_cost)}{star}")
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

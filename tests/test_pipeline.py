"""端到端 + 单元测试：保证 ROI/价值/分级/标记逻辑稳定。"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from ai_erp import pricing
from ai_erp.analyze import analyze
from ai_erp.models import Commit, Dataset, Session, TurnUsage, Verdict
from ai_erp import valuecheck, tiering, optimize, abtest, zoom

SAMPLE = Path(__file__).resolve().parent.parent / "examples" / "sample_dataset.json"


def _ds():
    return Dataset.from_dict(json.loads(SAMPLE.read_text(encoding="utf-8")))


# --- pricing ---
def test_pricing_tiers():
    assert pricing.model_tier("claude-opus-4-8") == "premium"
    assert pricing.model_tier("claude-sonnet-4-6") == "standard"
    assert pricing.model_tier("claude-haiku-4-5") == "economy"
    assert pricing.cheaper_alternative("claude-opus-4-8") == "sonnet"
    assert pricing.cheaper_alternative("claude-haiku-4-5") is None


def test_cost_monotonic():
    cheap = pricing.cost_usd("haiku", input_tokens=1000, output_tokens=1000)
    pricey = pricing.cost_usd("opus", input_tokens=1000, output_tokens=1000)
    assert pricey > cheap > 0


def test_unknown_model_falls_back():
    # 未知模型不应该崩，也不应该是 0 成本
    assert pricing.cost_usd("some-future-model", output_tokens=1000) > 0


# --- model derived fields ---
def test_session_dominant_model():
    s = Session("s1", turns=[
        TurnUsage(None, "haiku", output_tokens=100),
        TurnUsage(None, "opus", output_tokens=100),
    ])
    # opus 单价高 -> 主力模型按花费算应是 opus
    assert s.dominant_model == "opus"


def test_revert_detection():
    c = Commit("x", message="Revert \"feat: thing\"\n\nThis reverts commit abc1234")
    assert c.is_revert


# --- end to end on sample ---
def test_analyze_flags_zero_value():
    tasks = analyze(_ds())
    zero = valuecheck.zero_value_tasks(tasks)
    titles = [t.title for t in zero]
    # GraphQL 探索那条必须被标成零价值
    assert any("GraphQL" in t for t in titles)
    # 被标的任务里应包含 ZERO_VALUE
    assert any(t.verdict == Verdict.ZERO_VALUE for t in tasks)


def test_high_value_task_positive_roi():
    tasks = analyze(_ds())
    auth = next(t for t in tasks if "OAuth" in t.title)
    assert auth.value_score > 0
    assert auth.roi > 0
    assert auth.verdict in (Verdict.OK, Verdict.HIGH_VALUE)


def test_zero_cost_not_flagged():
    tasks = analyze(_ds())
    for t in tasks:
        if t.cost_usd == 0:
            assert t.verdict == Verdict.OK


def test_wasted_spend_is_significant():
    tasks = analyze(_ds())
    assert valuecheck.wasted_spend(tasks) > 0


def test_downgrade_recommendation():
    tasks = analyze(_ds())
    recs = tiering.recommend_downgrades(tasks)
    # 改错别字用 opus -> 必须建议降配
    assert any("README" in r.task.title for r in recs)
    assert all(r.est_savings_usd >= 0 for r in recs)


def test_optimize_returns_prompts():
    tasks = analyze(_ds())
    results = optimize.optimize(tasks)
    assert results
    # 至少有一条建议带可执行 prompt
    assert any(s.prompt for o in results for s in o.suggestions)


def test_abtest_picks_cheaper_winner():
    tasks = analyze(_ds())
    results = abtest.run_ab_tests(tasks, min_size=3)
    assert results
    r = next(r for r in results if r.group == "运行/编写测试")
    # economy 档成本更低、ROI 更高，应当胜出
    assert r.winner == "economy"


def test_zoom_levels_consistent():
    tasks = analyze(_ds())
    root = zoom.build_tree(tasks)
    proj_cost = sum(p.cost_usd for p in root.children)
    # 逐层汇总口径一致：根成本 == 各项目成本之和
    assert abs(root.cost_usd - proj_cost) < 1e-6
    # task 层成本之和也应等于根
    task_nodes = zoom.level_summary(tasks, "task")
    assert abs(sum(n.cost_usd for n in task_nodes) - root.cost_usd) < 1e-6


def test_difficulty_grades_assigned():
    tasks = analyze(_ds())
    for t in tasks:
        if t.sessions:
            assert t.difficulty in tiering.TIERS

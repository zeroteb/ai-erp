"""End-to-end + unit tests: keep the outcome/tiering/flagging logic stable."""
import json
from pathlib import Path

from ai_erp import pricing
from ai_erp.analyze import analyze
from ai_erp.models import Commit, Dataset, Outcome, Session, TurnUsage
from ai_erp import outcomes, tiering, optimize, abtest, zoom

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
    assert pricing.cost_usd("some-future-model", output_tokens=1000) > 0


# --- model derived fields ---
def test_session_dominant_model():
    s = Session("s1", turns=[
        TurnUsage(None, "haiku", output_tokens=100),
        TurnUsage(None, "opus", output_tokens=100),
    ])
    assert s.dominant_model == "opus"


def test_revert_detection():
    c = Commit("x", message="Revert \"feat: thing\"\n\nThis reverts commit abc1234")
    assert c.is_revert


# --- no value score is computed ---
def test_no_value_score_attribute():
    tasks = analyze(_ds())
    # The model intentionally exposes no value/roi fields.
    t = tasks[0]
    assert not hasattr(t, "value_score")
    assert not hasattr(t, "roi")


# --- outcome classification ---
def test_no_output_task_flagged():
    tasks = analyze(_ds())
    flagged = outcomes.no_outcome_tasks(tasks)
    titles = [t.title for t in flagged]
    assert any("GraphQL" in t for t in titles)
    assert any(t.outcome == Outcome.NO_OUTPUT for t in tasks)


def test_shipped_task_has_outcome_context():
    tasks = analyze(_ds())
    auth = next(t for t in tasks if "OAuth" in t.title)
    assert auth.outcome == Outcome.SHIPPED
    assert auth.has_output
    ctx = outcomes.outcome_context(auth)
    assert "commit" in ctx and "$" in ctx


def test_reverted_task_is_neutral_not_penalized():
    # A reverted refactor must be labeled REVERTED, never treated as "negative value".
    tasks = analyze(_ds())
    ref = next(t for t in tasks if "Refactor cache" in t.title)
    assert ref.outcome == Outcome.REVERTED


def test_zero_cost_is_negligible():
    tasks = analyze(_ds())
    for t in tasks:
        if t.cost_usd == 0:
            assert t.outcome == Outcome.NEGLIGIBLE


def test_no_outcome_spend_positive():
    tasks = analyze(_ds())
    assert outcomes.spend_without_outcome(tasks) > 0


# --- tiering ---
def test_downgrade_recommendation():
    tasks = analyze(_ds())
    recs = tiering.recommend_downgrades(tasks)
    assert any("README" in r.task.title for r in recs)
    assert all(r.est_savings_usd >= 0 for r in recs)


def test_difficulty_grades_assigned():
    tasks = analyze(_ds())
    for t in tasks:
        if t.sessions:
            assert t.difficulty in tiering.TIERS


# --- optimize ---
def test_optimize_returns_prompts():
    tasks = analyze(_ds())
    results = optimize.optimize(tasks)
    assert results
    assert any(s.prompt for o in results for s in o.suggestions)


# --- abtest ---
def test_abtest_picks_cheaper_winner():
    tasks = analyze(_ds())
    results = abtest.run_ab_tests(tasks, min_size=3)
    assert results
    r = next(r for r in results if r.group == "run/write tests")
    # economy ships at a lower cost per landed commit -> wins.
    assert r.winner == "economy"


# --- zoom ---
def test_zoom_levels_consistent():
    tasks = analyze(_ds())
    root = zoom.build_tree(tasks)
    proj_cost = sum(p.cost_usd for p in root.children)
    assert abs(root.cost_usd - proj_cost) < 1e-6
    task_nodes = zoom.level_summary(tasks, "task")
    assert abs(sum(n.cost_usd for n in task_nodes) - root.cost_usd) < 1e-6
    # landed commits also reconcile across levels.
    assert root.landed_commits == sum(p.landed_commits for p in root.children)

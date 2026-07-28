"""Tests for the budget governor (Workstream C)."""

import os

from agentorg import budget, pricing
from agentorg.artifacts import TaskBreakdown, parse_artifact

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "artifacts", "valid")


# --------------------------------------------------------------------------- #
# Ledger fold-in (C1/C2)
# --------------------------------------------------------------------------- #
def test_initial_ledger_shape():
    led = budget.initial_ledger(cap_tokens=500)
    assert led["schema"] == 2
    assert led["cap_tokens"] == 500
    assert led["usage_source"] == "measured"
    assert set(led["consumed"]) == {
        "research", "architect", "engineering", "devops", "cto_steps"
    }


def test_fold_usage_accumulates():
    led = budget.initial_ledger()
    u = budget.Usage(input_tokens=100, output_tokens=50, usd=0.5, invocations=1)
    budget.fold_usage(led, "research", u)
    budget.fold_usage(led, "research", budget.Usage(input_tokens=10, invocations=1))
    assert led["consumed"]["research"]["input_tokens"] == 110
    assert led["consumed"]["research"]["invocations"] == 2
    assert led["totals"]["input_tokens"] == 110
    assert led["totals"]["output_tokens"] == 50
    assert abs(led["totals"]["usd"] - 0.5) < 1e-9


def test_total_tokens():
    led = budget.initial_ledger()
    budget.fold_usage(
        led, "engineering",
        budget.Usage(input_tokens=1000, output_tokens=200,
                     cache_read_tokens=50, cache_creation_tokens=10),
    )
    assert budget.total_tokens(led) == 1260


# --------------------------------------------------------------------------- #
# Degradation (C5)
# --------------------------------------------------------------------------- #
def test_degradation_usage_none():
    led = budget.initial_ledger(cap_tokens=100)
    budget.fold_usage(led, "research", None)
    assert led["usage_source"] == "unavailable"
    # No cap enforcement without measurement.
    overrun, projected, cap = budget.projected_overrun(led, 10_000_000)
    assert overrun is False
    assert cap == 100


def test_usage_source_partial_is_sticky():
    led = budget.initial_ledger()
    budget.fold_usage(led, "research", budget.Usage(input_tokens=5),
                      usage_source="measured_partial")
    assert led["usage_source"] == "measured_partial"
    # A later clean measurement does not upgrade the label.
    budget.fold_usage(led, "architect", budget.Usage(input_tokens=5),
                      usage_source="measured")
    assert led["usage_source"] == "measured_partial"


def test_cap_overrun_detected_when_measured():
    led = budget.initial_ledger(cap_tokens=1000)
    budget.fold_usage(led, "research", budget.Usage(input_tokens=800))
    overrun, projected, cap = budget.projected_overrun(led, 500)
    assert overrun is True
    assert projected == 1300
    assert cap == 1000


# --------------------------------------------------------------------------- #
# Calibration flywheel (C3)
# --------------------------------------------------------------------------- #
def test_calibration_median_update():
    calib = budget.default_calibration()
    assert calib["tokens_per_unit"] == budget.SEED_TOKENS_PER_UNIT
    budget.update_calibration(calib, "run1", estimated_units=100, actual_tokens=1_000_000)
    # implied = 10000
    assert calib["tokens_per_unit"] == 10000.0
    budget.update_calibration(calib, "run2", estimated_units=100, actual_tokens=2_000_000)
    # implied values [10000, 20000] -> median 15000
    assert calib["tokens_per_unit"] == 15000.0
    budget.update_calibration(calib, "run3", estimated_units=100, actual_tokens=1_400_000)
    # implied [10000, 20000, 14000] -> median 14000
    assert calib["tokens_per_unit"] == 14000.0
    assert calib["runs_observed"] == 3


# --------------------------------------------------------------------------- #
# Estimation math (C4)
# --------------------------------------------------------------------------- #
def test_estimation_exact_units():
    tb, errs = parse_artifact(os.path.join(FIXTURES, "task-breakdown.md"), TaskBreakdown)
    assert errs == []
    est = budget.estimate_engineering_and_devops(tb, tokens_per_unit=15000)
    # One simple task -> sde1. Components: [auth] -> 1 integration review.
    # eng-lead 20 + sde1 1 + reviewer 5 + reviewer-senior(integration) 20
    # + devops-lead 15 + ci 4 + deploy 4 = 69, *1.15 = 79.35
    assert est.task_counts == {"sde1": 1, "sde2": 0, "sde3": 0}
    assert est.total_units == 79.35
    assert est.point_tokens == round(69 * 1.15 * 15000)
    assert est.low_tokens == int(round(est.point_tokens * 0.6))
    assert est.high_tokens == int(round(est.point_tokens * 1.4))
    assert est.low_usd < est.point_usd < est.high_usd


def test_estimation_scales_with_tokens_per_unit():
    tb, _ = parse_artifact(os.path.join(FIXTURES, "task-breakdown.md"), TaskBreakdown)
    e1 = budget.estimate_engineering_and_devops(tb, tokens_per_unit=15000)
    e2 = budget.estimate_engineering_and_devops(tb, tokens_per_unit=30000)
    assert e2.point_tokens == 2 * e1.point_tokens


# --------------------------------------------------------------------------- #
# Dollar conversion against frozen pricing (C4)
# --------------------------------------------------------------------------- #
def test_blended_rate_frozen():
    # opus blended = 0.75*5 + 0.25*25 = 10.0 per MTok.
    assert pricing.blended_rate_per_token("opus") == 10.0 / 1_000_000
    assert budget.dollars_from_tokens_blended(1_000_000, "opus") == 10.0
    assert budget.tokens_from_dollars_blended(10.0, "opus") == 1_000_000


def test_cost_usd_frozen():
    # 1M opus input + 1M opus output = 5 + 25 = 30.0
    assert pricing.cost_usd("opus", input_tokens=1_000_000, output_tokens=1_000_000) == 30.0
    # sonnet 1M input = 3.0
    assert pricing.cost_usd("claude-sonnet-5", input_tokens=1_000_000) == 3.0


def test_canonical_model_resolution():
    assert pricing.canonical_model("opus") == "claude-opus-4-8"
    assert pricing.canonical_model("sonnet") == "claude-sonnet-5"
    assert pricing.canonical_model("haiku") == "claude-haiku-4-5"

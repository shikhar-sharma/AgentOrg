"""Real budget governor with graceful degradation (Workstream C).

The orchestrator owns the budget entirely. Agents never see or report token
numbers. This module provides:

- Cost constants as relative effort units (C3).
- Ledger v2 read/fold/save (C1, C2) — measured usage only, or explicitly marked
  unavailable. No number is ever fabricated.
- Per-project calibration of tokens-per-unit with a real flywheel (C3).
- The estimation pass math, computed purely from a parsed task-breakdown (C4).
- Cap projection at phase boundaries (C5).
"""

from __future__ import annotations

import datetime
import json
import os
import statistics
from dataclasses import asdict, dataclass, field

from agentorg import pricing

# --------------------------------------------------------------------------- #
# Cost constants — relative effort units (C3)
# --------------------------------------------------------------------------- #
COST_UNITS: dict[str, float] = {
    "cto": 20.0,
    "research-lead": 20.0,
    "researcher": 4.0,
    "pm": 5.0,
    "architect": 20.0,
    "architect-revision": 5.0,
    "engineering-lead": 20.0,
    "sde1": 1.0,
    "sde2": 4.0,
    "sde3": 10.0,
    "reviewer": 5.0,          # Sonnet reviewer (was 20.0 in v0.2)
    "reviewer-senior": 20.0,  # Opus senior reviewer (new)
    "devops-lead": 15.0,
    "ci": 4.0,
    "deploy": 4.0,
}

# Which model tier each role runs on (for the blended dollar rate).
ROLE_MODEL: dict[str, str] = {
    "cto": "opus",
    "research-lead": "opus",
    "researcher": "sonnet",
    "pm": "sonnet",
    "architect": "opus",
    "engineering-lead": "opus",
    "sde1": "sonnet",
    "sde2": "sonnet",
    "sde3": "opus",
    "reviewer": "sonnet",
    "reviewer-senior": "opus",
    "devops-lead": "opus",
    "ci": "sonnet",
    "deploy": "sonnet",
}

COMPLEXITY_TO_TIER = {"simple": "sde1", "moderate": "sde2", "complex": "sde3"}
# Which reviewer reviews each SDE tier's work.
TIER_REVIEWER = {"sde1": "reviewer", "sde2": "reviewer", "sde3": "reviewer-senior"}

RETRY_OVERHEAD = 0.15   # 15% (C4)
ESTIMATE_BAND = 0.40    # ±40% around the point estimate (C4)
SEED_TOKENS_PER_UNIT = 15000  # seed guess (C3)


# --------------------------------------------------------------------------- #
# Usage
# --------------------------------------------------------------------------- #
@dataclass
class Usage:
    """Measured token usage for one or more invocations."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    usd: float = 0.0
    invocations: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_creation_tokens += other.cache_creation_tokens
        self.usd += other.usd
        self.invocations += other.invocations

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_creation_tokens
        )


# --------------------------------------------------------------------------- #
# Ledger v2 (C1)
# --------------------------------------------------------------------------- #
_PHASES = ("research", "architect", "engineering", "devops", "cto_steps")


def initial_ledger(cap_tokens: int | None = None) -> dict:
    return {
        "schema": 2,
        "cap_tokens": cap_tokens,
        "estimate": {
            "low_tokens": None,
            "high_tokens": None,
            "low_usd": None,
            "high_usd": None,
        },
        "consumed": {p: asdict(Usage()) for p in _PHASES},
        "totals": {"input_tokens": 0, "output_tokens": 0, "usd": 0.0},
        "usage_source": "measured",
        "last_updated": _now(),
    }


def _now() -> str:
    return datetime.datetime.now().isoformat()


def load_ledger(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def save_ledger(ledger: dict, path: str) -> None:
    ledger["last_updated"] = _now()
    with open(path, "w") as f:
        json.dump(ledger, f, indent=2)


def fold_usage(
    ledger: dict,
    phase: str,
    usage: Usage | None,
    usage_source: str = "measured",
) -> dict:
    """Fold a measured Usage into the ledger for a phase.

    ``usage_source`` may be 'measured', 'measured_partial' (subagent usage
    excluded on this CLI version), or 'unavailable'. If usage is None the
    source degrades to 'unavailable' and no numbers are invented (C5).
    """
    if phase not in ledger["consumed"]:
        raise ValueError(f"unknown phase for ledger: {phase}")

    if usage is None:
        ledger["usage_source"] = "unavailable"
        ledger["last_updated"] = _now()
        return ledger

    # A partial/unavailable source is sticky once seen — never upgrade to a
    # cleaner label than what actually happened during the run.
    _rank = {"measured": 0, "measured_partial": 1, "unavailable": 2}
    if _rank.get(usage_source, 0) > _rank.get(ledger.get("usage_source", "measured"), 0):
        ledger["usage_source"] = usage_source

    acc = Usage(**ledger["consumed"][phase])
    acc.add(usage)
    ledger["consumed"][phase] = asdict(acc)

    totals = Usage()
    for p in ledger["consumed"]:
        totals.add(Usage(**ledger["consumed"][p]))
    ledger["totals"] = {
        "input_tokens": totals.input_tokens,
        "output_tokens": totals.output_tokens,
        "usd": round(totals.usd, 6),
    }
    ledger["last_updated"] = _now()
    return ledger


def total_tokens(ledger: dict) -> int:
    t = Usage()
    for p in ledger["consumed"]:
        t.add(Usage(**ledger["consumed"][p]))
    return t.total_tokens


# --------------------------------------------------------------------------- #
# Calibration flywheel (C3)
# --------------------------------------------------------------------------- #
def default_calibration() -> dict:
    return {
        "tokens_per_unit": SEED_TOKENS_PER_UNIT,
        "_tokens_per_unit_note": "15000 is a seed guess; recomputed as the "
        "median of implied values after each completed run.",
        "runs_observed": 0,
        "history": [],
    }


def load_calibration(path: str) -> dict:
    if not os.path.exists(path):
        return default_calibration()
    with open(path) as f:
        return json.load(f)


def save_calibration(calib: dict, path: str) -> None:
    with open(path, "w") as f:
        json.dump(calib, f, indent=2)


def update_calibration(
    calib: dict, run: str, estimated_units: float, actual_tokens: int
) -> dict:
    """Append a run observation and recompute tokens_per_unit as the median."""
    implied = actual_tokens / estimated_units if estimated_units else None
    entry = {
        "run": run,
        "estimated_units": round(estimated_units, 2),
        "actual_tokens": actual_tokens,
        "implied_tokens_per_unit": round(implied, 2) if implied else None,
    }
    calib.setdefault("history", []).append(entry)
    calib["runs_observed"] = len(calib["history"])
    implied_values = [
        h["implied_tokens_per_unit"]
        for h in calib["history"]
        if h.get("implied_tokens_per_unit")
    ]
    if implied_values:
        calib["tokens_per_unit"] = round(statistics.median(implied_values), 2)
    return calib


# --------------------------------------------------------------------------- #
# Estimation pass (C4)
# --------------------------------------------------------------------------- #
@dataclass
class Estimate:
    task_counts: dict = field(default_factory=dict)   # tier -> count
    total_units: float = 0.0
    tokens_per_unit: float = SEED_TOKENS_PER_UNIT
    point_tokens: int = 0
    low_tokens: int = 0
    high_tokens: int = 0
    point_usd: float = 0.0
    low_usd: float = 0.0
    high_usd: float = 0.0
    invocations: list = field(default_factory=list)   # (label, units, model)


def estimate_engineering_and_devops(task_breakdown, tokens_per_unit: float) -> Estimate:
    """Compute the estimation pass purely from a parsed TaskBreakdown model."""
    est = Estimate(tokens_per_unit=tokens_per_unit)
    counts = {"sde1": 0, "sde2": 0, "sde3": 0}

    invs: list[tuple[str, float, str]] = []
    invs.append(("engineering-lead", COST_UNITS["engineering-lead"], ROLE_MODEL["engineering-lead"]))

    for task in task_breakdown.tasks:
        tier = COMPLEXITY_TO_TIER.get(task.complexity.value, "sde2")
        counts[tier] += 1
        invs.append((f"{tier}:{task.id}", COST_UNITS[tier], ROLE_MODEL[tier]))
        rev = TIER_REVIEWER[tier]
        invs.append((f"{rev}:{task.id}", COST_UNITS[rev], ROLE_MODEL[rev]))

    # One senior integration review per component.
    n_components = len(task_breakdown.component_order)
    for comp in task_breakdown.component_order:
        invs.append(
            (f"reviewer-senior:integration:{comp}", COST_UNITS["reviewer-senior"], ROLE_MODEL["reviewer-senior"])
        )

    # DevOps phase.
    invs.append(("devops-lead", COST_UNITS["devops-lead"], ROLE_MODEL["devops-lead"]))
    invs.append(("ci", COST_UNITS["ci"], ROLE_MODEL["ci"]))
    invs.append(("deploy", COST_UNITS["deploy"], ROLE_MODEL["deploy"]))

    # Apply retry overhead uniformly.
    factor = 1.0 + RETRY_OVERHEAD
    total_units = sum(u for _, u, _ in invs) * factor
    point_usd = 0.0
    for _, u, model in invs:
        tokens = u * factor * tokens_per_unit
        point_usd += tokens * pricing.blended_rate_per_token(model)

    point_tokens = int(round(total_units * tokens_per_unit))

    est.task_counts = counts
    est.total_units = round(total_units, 2)
    est.point_tokens = point_tokens
    est.low_tokens = int(round(point_tokens * (1 - ESTIMATE_BAND)))
    est.high_tokens = int(round(point_tokens * (1 + ESTIMATE_BAND)))
    est.point_usd = round(point_usd, 2)
    est.low_usd = round(point_usd * (1 - ESTIMATE_BAND), 2)
    est.high_usd = round(point_usd * (1 + ESTIMATE_BAND), 2)
    est.invocations = [(lbl, round(u, 2), m) for lbl, u, m in invs]
    return est


def estimate_devops_tokens(tokens_per_unit: float) -> int:
    """Estimated tokens for the remaining devops phase (devops-lead + ci +
    deploy), including the retry-overhead factor. Used for the cap check at the
    devops phase boundary (C5)."""
    units = (
        COST_UNITS["devops-lead"] + COST_UNITS["ci"] + COST_UNITS["deploy"]
    ) * (1.0 + RETRY_OVERHEAD)
    return int(round(units * tokens_per_unit))


# --------------------------------------------------------------------------- #
# Cap enforcement (C5)
# --------------------------------------------------------------------------- #
def projected_overrun(
    ledger: dict, remaining_phase_estimate_tokens: int
) -> tuple[bool, int, int | None]:
    """Return (overrun, projected_total_tokens, cap_tokens).

    Overrun is False when there is no cap or when usage measurement is
    unavailable (no cap enforcement without measurement — C5).
    """
    cap = ledger.get("cap_tokens")
    if cap is None or ledger.get("usage_source") == "unavailable":
        return False, total_tokens(ledger) + remaining_phase_estimate_tokens, cap
    projected = total_tokens(ledger) + remaining_phase_estimate_tokens
    return projected > cap, projected, cap


def dollars_from_tokens_blended(tokens: int, model: str = "opus") -> float:
    """Convert a token count to dollars for wizard/budget display."""
    return round(tokens * pricing.blended_rate_per_token(model), 2)


def tokens_from_dollars_blended(dollars: float, model: str = "opus") -> int:
    """Convert a dollar budget to a token cap (wizard, G1)."""
    rate = pricing.blended_rate_per_token(model)
    return int(round(dollars / rate)) if rate else 0

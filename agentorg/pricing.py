"""Model pricing constants (Workstream C, V7).

All dollar figures in the product derive from this file. Fetched from the
official Anthropic pricing docs during Phase-0 verification. Edit this file (and
bump ``PRICING_AS_OF``) when prices change.

USD per **million** tokens, first-party standard pricing.

Note: Claude Sonnet 5 carries introductory pricing of $2/$10 (input/output)
through 2026-08-31; we record the standard $3/$15 here so budget estimates do
not silently rise when the introductory window closes.
"""

from __future__ import annotations

PRICING_AS_OF = "2026-07-28"

# tier alias -> per-MTok rates and the canonical model id it resolves to.
PRICING: dict[str, dict] = {
    "opus": {
        "input": 5.0,
        "output": 25.0,
        "cache_write_5m": 6.25,
        "cache_write_1h": 10.0,
        "cache_read": 0.50,
        "canonical": "claude-opus-4-8",
    },
    "sonnet": {
        "input": 3.0,
        "output": 15.0,
        "cache_write_5m": 3.75,
        "cache_write_1h": 6.0,
        "cache_read": 0.30,
        "canonical": "claude-sonnet-5",
    },
    "haiku": {
        "input": 1.0,
        "output": 5.0,
        "cache_write_5m": 1.25,
        "cache_write_1h": 2.0,
        "cache_read": 0.10,
        "canonical": "claude-haiku-4-5",
    },
}

# For estimation we do not know the input/output split ahead of time. Agentic
# coding work is input-heavy (large context, tool results), so we blend with a
# documented weight. The ±40% estimation band absorbs the modelling error.
BLENDED_INPUT_WEIGHT = 0.75


def _alias(model: str) -> str:
    """Resolve a model name/alias/canonical id to a pricing tier alias."""
    if model in PRICING:
        return model
    m = model.lower()
    if "opus" in m:
        return "opus"
    if "sonnet" in m:
        return "sonnet"
    if "haiku" in m:
        return "haiku"
    # Unknown model — price as opus (conservative / most expensive).
    return "opus"


def canonical_model(model: str) -> str:
    return PRICING[_alias(model)]["canonical"]


def blended_rate_per_token(model: str) -> float:
    """A blended USD-per-token rate for estimation."""
    p = PRICING[_alias(model)]
    per_mtok = (
        BLENDED_INPUT_WEIGHT * p["input"]
        + (1 - BLENDED_INPUT_WEIGHT) * p["output"]
    )
    return per_mtok / 1_000_000


def cost_usd(
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
) -> float:
    """Compute the USD cost of a measured usage breakdown for one model.

    Cache-creation tokens are priced at the 5-minute write rate (the common
    case). Use this only when the CLI does not report cost directly.
    """
    p = PRICING[_alias(model)]
    return (
        input_tokens * p["input"]
        + output_tokens * p["output"]
        + cache_read_tokens * p["cache_read"]
        + cache_creation_tokens * p["cache_write_5m"]
    ) / 1_000_000

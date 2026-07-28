# Budget Governor — Constitution Reference

This document is the authoritative source for budget rules in v0.3.0. The budget
governor is **real**: the orchestrator (Python) owns it end to end, using
measured token usage, with graceful degradation to estimation-only when
measurement is unavailable.

## Hard Rules

- The **orchestrator** — not any LLM agent — reads and writes
  `budget-ledger.json`. No agent ever sees or reports token counts. Artifacts
  contain no token fields.
- After every headless invocation, the orchestrator folds the measured usage
  (from the CLI's `--output-format json` result) into the ledger.
- The estimation pass (pure Python, computed from the parsed task-breakdown) is
  mandatory before Engineering begins, and the user must confirm it.
- If a token cap is set, the orchestrator checks the projected total
  (consumed + remaining-phase estimate) at each **phase boundary**; a projected
  overrun requires explicit user confirmation, recorded in `decisions.md`.
- Budget decisions made by the user are written to `decisions.md`.
- Tier downgrades taken for budget reasons are logged to
  `task-deviations.log`.

## Graceful degradation

- `usage_source: "measured"` — full measurement (subagent usage included).
- `usage_source: "measured_partial"` — subagent usage excluded on this CLI
  version; the estimation-accuracy log is annotated accordingly.
- `usage_source: "unavailable"` — usage cannot be measured. No cap enforcement.
  The ledger displays "usage measurement unavailable on this Claude Code
  version — estimates only." The estimation pass still runs (it needs no
  measurement). **Numbers are never fabricated to fill the gap.**

## Budget Ledger Location

`.agentorg/runs/latest/budget-ledger.json` (schema 2). Written only by the
orchestrator.

## Cost Constants (relative effort units)

    CTO / step                   20.0
    Research Lead                20.0
    Researcher subagent           4.0
    PM subagent                   5.0
    Architect (full pass)        20.0
    Architect (revision pass)     5.0
    Engineering Lead             20.0
    SDE1 subagent                 1.0
    SDE2 subagent                 4.0
    SDE3 subagent                10.0
    Reviewer (Sonnet)             5.0
    Reviewer-senior (Opus)       20.0
    DevOps Lead                  15.0
    CI subagent                   4.0
    Deploy subagent               4.0

Units are converted to tokens via the per-project calibration
(`.agentorg/calibration.json`, seeded at 15000 tokens/unit and recomputed as the
median of implied values after each completed run) and to dollars via
`agentorg/pricing.py`. See `agentorg/budget.py` for the mechanism.

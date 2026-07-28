"""`agentorg status` — read-only run status (Workstream G4).

Reads the latest run and reports per-phase state, unresolved blockers, the
budget ledger summary, calibration state, and the last activity timestamp. Zero
LLM calls; safe to run mid-run from a second terminal.
"""

from __future__ import annotations

import glob
import json
import os

from agentorg import budget as budgetmod
from agentorg.artifacts import Blocked, parse_artifact

_PHASES = ["research", "architect", "engineering", "devops"]
_PRIMARY = {
    "research": "handoffs/research-output-manifest.md",
    "architect": "handoffs/task-breakdown.md",
    "engineering": "handoffs/engineering-completion-report.md",
    "devops": "handoffs/deployment-report.md",
}


def _resolve_run_dir(project_root: str) -> str | None:
    link = os.path.join(project_root, ".agentorg", "runs", "latest")
    if os.path.islink(link) or os.path.isdir(link):
        return link
    return None


def _completed(run_dir: str) -> list[str]:
    done = []
    for phase in _PHASES:
        if os.path.exists(os.path.join(run_dir, _PRIMARY[phase])):
            done.append(phase)
        else:
            break
    return done


def _gate_results(run_dir: str) -> dict[str, str]:
    """Parse gate results recorded in run-log.md (mechanical entries)."""
    out: dict[str, str] = {}
    log = os.path.join(run_dir, "logs", "run-log.md")
    if not os.path.exists(log):
        return out
    with open(log) as f:
        for line in f:
            for phase in _PHASES:
                if line.strip().startswith(f"- {phase}:") and "gate=" in line:
                    out[phase] = "PASS" if "gate=PASS" in line else "FAIL"
    return out


def _blockers(run_dir: str) -> list[tuple[str, str]]:
    out = []
    for path in sorted(glob.glob(os.path.join(run_dir, "blocked", "blocked-*.md"))):
        blocked, errs = parse_artifact(path, Blocked)
        if errs:
            out.append((os.path.basename(path), "(unparseable blocked file)"))
        else:
            first = blocked.description.split(".")[0].strip()
            out.append((os.path.basename(path), f"{blocked.raised_by}: {first}"))
    return out


def _last_activity(run_dir: str) -> str | None:
    log = os.path.join(run_dir, "logs", "run-log.md")
    if os.path.exists(log) and os.path.getsize(log) > 0:
        import datetime

        return datetime.datetime.fromtimestamp(
            os.path.getmtime(log)
        ).isoformat(timespec="seconds")
    return None


def status_report(project_root: str = ".") -> str:
    run_dir = _resolve_run_dir(project_root)
    if run_dir is None:
        return "No runs found. Run `agentorg run` first."

    lines = []
    target = os.path.realpath(run_dir)
    lines.append(f"agentorg status — run {os.path.basename(target)}")
    lines.append("")

    completed = _completed(run_dir)
    gates = _gate_results(run_dir)
    next_phase = next((p for p in _PHASES if p not in completed), None)

    lines.append("Phases:")
    for phase in _PHASES:
        if phase in completed:
            mark = "✓"
            state = "complete"
        elif phase == next_phase:
            mark = "▶"
            state = "active"
        else:
            mark = "•"
            state = "pending"
        gate = f" [gate {gates[phase]}]" if phase in gates else ""
        lines.append(f"  {mark} {phase} — {state}{gate}")

    # Blockers.
    blockers = _blockers(run_dir)
    lines.append("")
    if blockers:
        lines.append(f"Unresolved blockers: {len(blockers)}")
        for name, summary in blockers:
            lines.append(f"  ⚠ {summary} ({name})")
    else:
        lines.append("Unresolved blockers: none")

    # Ledger.
    lines.append("")
    ledger_path = os.path.join(run_dir, "budget-ledger.json")
    if os.path.exists(ledger_path):
        ledger = json.load(open(ledger_path))
        source = ledger.get("usage_source", "measured")
        if source == "unavailable":
            lines.append("Budget: usage measurement unavailable on this Claude "
                         "Code version — estimates only")
        else:
            tot = budgetmod.total_tokens(ledger)
            usd = ledger.get("totals", {}).get("usd", 0.0)
            cap = ledger.get("cap_tokens")
            cap_str = f" / cap {cap:,}" if cap else ""
            lines.append(
                f"Budget: {tot:,} tokens{cap_str}, ${usd:,.2f} "
                f"(source: {source})"
            )
        est = ledger.get("estimate", {})
        if est.get("low_usd") is not None:
            lines.append(
                f"  estimate: ${est['low_usd']:,.2f} – ${est['high_usd']:,.2f}"
            )

    # Calibration.
    calib_path = os.path.join(project_root, ".agentorg", "calibration.json")
    if os.path.exists(calib_path):
        calib = json.load(open(calib_path))
        lines.append(
            f"Calibration: {calib.get('tokens_per_unit')} tokens/unit "
            f"({calib.get('runs_observed', 0)} run(s) observed)"
        )

    last = _last_activity(run_dir)
    if last:
        lines.append("")
        lines.append(f"Last activity: {last}")

    return "\n".join(lines)

"""Create the .agentorg/ directory structure for a run."""

from __future__ import annotations

import datetime
import json
import os


def _default_config() -> dict:
    """Default .agentorg/config.json — per-phase wall-clock timeouts (B1)."""
    return {
        "phase_timeouts_seconds": {
            "research": 1800,     # 30 min
            "architect": 1200,    # 20 min
            "engineering": 7200,  # 120 min
            "devops": 1800,       # 30 min
        },
        "command_timeout_seconds": 900,
        "gate_retry_limit": 2,
    }


def _touch_if_absent(path: str, content: str = "") -> None:
    """Create a file with content only if it does not already exist."""
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(content)


def _initial_budget_ledger(timestamp: str) -> str:
    """Return the initial budget-ledger.json content (ledger v2, schema 2)."""
    from agentorg.budget import initial_ledger

    return json.dumps(initial_ledger(), indent=2)


def create_run_directory(is_greenfield: bool = True) -> dict:
    """Create the full .agentorg/ directory structure.

    Args:
        is_greenfield: If True, create src/ directory. If False, skip it
            (existing codebase has its own structure).

    Returns:
        {"run_dir": str, "timestamp": str}

    Note: git initialisation is owned by run() (Workstream D2) — this function
    no longer touches git, so there is a single place that decides the repo
    root.
    """
    timestamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    run_dir = os.path.join(".agentorg", "runs", timestamp)

    # --- Run-specific directories ---
    for subdir in (
        run_dir,
        os.path.join(run_dir, "handoffs"),
        os.path.join(run_dir, "findings"),
        os.path.join(run_dir, "reviews"),
        os.path.join(run_dir, "blocked"),
        os.path.join(run_dir, "blocked", "resolved"),
        os.path.join(run_dir, "logs"),
    ):
        os.makedirs(subdir, exist_ok=True)

    # --- Run-specific placeholder files ---
    _touch_if_absent(os.path.join(run_dir, "init-context.md"))
    _touch_if_absent(os.path.join(run_dir, "phase-status.md"))
    _touch_if_absent(
        os.path.join(run_dir, "budget-ledger.json"),
        _initial_budget_ledger(timestamp),
    )
    _touch_if_absent(os.path.join(run_dir, "logs", "run-log.md"))

    # --- Cross-run directories ---
    os.makedirs(os.path.join(".agentorg", "logs"), exist_ok=True)

    # --- Cross-run log files (never overwrite) ---
    for log_name in (
        "estimation-accuracy.log",
        "complexity-delta.log",
        "task-deviations.log",
    ):
        _touch_if_absent(os.path.join(".agentorg", "logs", log_name))

    # --- decisions.md (never overwrite) ---
    _touch_if_absent(
        os.path.join(".agentorg", "decisions.md"),
        "# decisions.md — append-only, persists across runs\n",
    )

    # --- calibration.json (never overwrite — flywheel persists across runs) ---
    from agentorg.budget import default_calibration

    _touch_if_absent(
        os.path.join(".agentorg", "calibration.json"),
        json.dumps(default_calibration(), indent=2),
    )

    # --- config.json (never overwrite — phase timeouts, C/B) ---
    _touch_if_absent(
        os.path.join(".agentorg", "config.json"),
        json.dumps(_default_config(), indent=2),
    )

    # --- Memory directories (never overwrite contents) ---
    for agent_name in (
        "cto",
        "research-lead",
        "architect",
        "engineering-lead",
        "devops-lead",
    ):
        os.makedirs(
            os.path.join(".agentorg", "memory", agent_name), exist_ok=True
        )

    # --- Update latest symlink ---
    symlink_path = os.path.join(".agentorg", "runs", "latest")
    if os.path.islink(symlink_path):
        os.unlink(symlink_path)
    elif os.path.exists(symlink_path):
        os.remove(symlink_path)
    os.symlink(timestamp, symlink_path)

    # --- .claude/agents/ directory ---
    os.makedirs(os.path.join(".claude", "agents"), exist_ok=True)

    # --- src/ directory (greenfield only) ---
    if is_greenfield:
        os.makedirs("src", exist_ok=True)

    return {
        "run_dir": run_dir,
        "timestamp": timestamp,
    }

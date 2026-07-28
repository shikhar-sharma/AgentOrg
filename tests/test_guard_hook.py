"""Tests for the PreToolUse guard hook and the audit report (Workstream E)."""

import json
import os
import subprocess
import sys

import pytest

from agentorg.audit import audit_run, parse_write_paths
from agentorg.hooks import guard


def _payload(file_path, tool="Write", agent="research-lead", cwd="."):
    return {
        "tool_name": tool,
        "tool_input": {"file_path": file_path, "content": "x"},
        "agent_type": agent,
        "cwd": cwd,
    }


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".agentorg" / "runs").mkdir(parents=True)
    # current run + latest symlink
    (tmp_path / ".agentorg" / "runs" / "20260101T000000" / "logs").mkdir(parents=True)
    os.symlink("20260101T000000", tmp_path / ".agentorg" / "runs" / "latest")
    (tmp_path / ".agentorg" / "memory" / "research-lead").mkdir(parents=True)
    return str(tmp_path)


# --------------------------------------------------------------------------- #
# evaluate()
# --------------------------------------------------------------------------- #
def test_deny_protected_exact(project):
    for name in ("objective.md", "CLAUDE.md", ".agentorg/decisions.md",
                 ".agentorg/config.json", ".agentorg/calibration.json"):
        d, reason, audit = guard.evaluate(
            _payload(os.path.join(project, name), cwd=project), project
        )
        assert d == "deny", name


def test_deny_schema_glob(project):
    d, _, _ = guard.evaluate(
        _payload(os.path.join(project, ".agentorg/schemas/prd.md"), cwd=project),
        project,
    )
    assert d == "deny"


def test_deny_ledger_and_init_context(project):
    for name in (
        ".agentorg/runs/20260101T000000/budget-ledger.json",
        ".agentorg/runs/20260101T000000/init-context.md",
    ):
        d, _, _ = guard.evaluate(
            _payload(os.path.join(project, name), cwd=project), project
        )
        assert d == "deny", name


def test_deny_prior_run_dir(project):
    # A different (prior) run timestamp.
    d, reason, _ = guard.evaluate(
        _payload(os.path.join(project, ".agentorg/runs/19990101T000000/handoffs/x.md"),
                 cwd=project),
        project,
    )
    assert d == "deny"
    assert "prior run" in reason


def test_deny_cross_agent_memory(project):
    d, reason, _ = guard.evaluate(
        _payload(os.path.join(project, ".agentorg/memory/architect/note.md"),
                 agent="research-lead", cwd=project),
        project,
    )
    assert d == "deny"
    assert "memory" in reason


def test_allow_own_memory(project):
    d, _, audit = guard.evaluate(
        _payload(os.path.join(project, ".agentorg/memory/research-lead/note.md"),
                 agent="research-lead", cwd=project),
        project,
    )
    assert d == "allow"
    assert audit and "research-lead" in audit


def test_allow_normal_write_produces_audit_line(project):
    d, _, audit = guard.evaluate(
        _payload(os.path.join(project, "src/app.py"), agent="sde1", cwd=project),
        project,
    )
    assert d == "allow"
    assert audit is not None
    assert "sde1" in audit and "src/app.py" in audit


def test_non_write_tool_ignored(project):
    d, _, _ = guard.evaluate(_payload("x", tool="Read", cwd=project), project)
    assert d == "allow"


# --------------------------------------------------------------------------- #
# main() via subprocess (real stdin contract)
# --------------------------------------------------------------------------- #
def test_main_denies_via_json(project):
    payload = _payload(os.path.join(project, "objective.md"), cwd=project)
    proc = subprocess.run(
        [sys.executable, guard.__file__],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_main_allows_and_logs(project):
    payload = _payload(os.path.join(project, "src/app.py"), agent="sde1", cwd=project)
    proc = subprocess.run(
        [sys.executable, guard.__file__],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""  # no deny JSON
    log = os.path.join(project, ".agentorg", "runs", "latest", "logs",
                       "write-audit.log")
    assert os.path.exists(log)
    assert "sde1" in open(log).read()


# --------------------------------------------------------------------------- #
# audit (E3)
# --------------------------------------------------------------------------- #
def test_audit_flags_out_of_bounds_write(tmp_path):
    run_dir = tmp_path / "run"
    (run_dir / "logs").mkdir(parents=True)
    agents_dir = tmp_path / ".claude" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "sde1.md").write_text(
        "---\nname: sde1\nwrite_paths:\n  - src/\n---\nbody\n"
    )
    log = run_dir / "logs" / "write-audit.log"
    log.write_text(
        "2026-01-01T00:00:00 | sde1 | Write | src/app.py\n"
        "2026-01-01T00:00:01 | sde1 | Write | secret/keys.txt\n"
    )
    result = audit_run(run_dir=str(run_dir), agents_dir=str(agents_dir))
    assert result.mode == "per-agent"
    assert result.checked == 2
    assert len(result.violations) == 1
    assert result.violations[0].path == "secret/keys.txt"


def test_audit_per_phase_when_identity_unknown(tmp_path):
    run_dir = tmp_path / "run"
    (run_dir / "logs").mkdir(parents=True)
    agents_dir = tmp_path / ".claude" / "agents"
    agents_dir.mkdir(parents=True)
    (run_dir / "logs" / "write-audit.log").write_text(
        "2026-01-01T00:00:00 | unknown | Write | src/app.py\n"
    )
    result = audit_run(run_dir=str(run_dir), agents_dir=str(agents_dir))
    assert result.mode == "per-phase"
    assert result.unknown_agents is True

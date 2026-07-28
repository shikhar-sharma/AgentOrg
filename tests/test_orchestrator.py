"""End-to-end orchestrator tests against a fake `claude` binary (Workstream B)."""

import json
import os
import stat

import pytest

from agentorg import orchestrator as orch
from agentorg.scaffold import create_run_directory

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "artifacts", "valid")
STUB = os.path.join(os.path.dirname(__file__), "fixtures", "fake_claude.py")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    create_run_directory(is_greenfield=True)
    # Make the stub executable and point the adapter at it.
    st = os.stat(STUB)
    os.chmod(STUB, st.st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("AGENTORG_CLAUDE_BIN", STUB)
    monkeypatch.setenv("AGENTORG_FIXTURES", FIXTURES)
    return tmp_path


def _order(project):
    p = os.path.join(project, ".agentorg", "runs", "latest", "logs", "stub-order.log")
    if not os.path.exists(p):
        return []
    return [l.strip() for l in open(p) if l.strip()]


def _proceed_prompt(msg, default=None, show_default=True):
    m = msg.lower()
    if "bort" in m:  # the estimation-pass p/r/a prompt ([a]bort)
        return "p"
    if "choose" in m:  # the BLOCKED resolution prompt
        return ""  # take the recommendation
    return default if default is not None else ""


def test_full_run_happy(project, monkeypatch):
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    ok = orch.run_orchestrator(project_root=".")
    assert ok is True

    run = os.path.join(".agentorg", "runs", "latest")
    for rel in (
        "handoffs/research-brief.md",
        "handoffs/research-output-manifest.md",
        "handoffs/task-breakdown.md",
        "handoffs/engineering-completion-report.md",
        "handoffs/deployment-brief.md",
        "handoffs/deployment-report.md",
    ):
        assert os.path.exists(os.path.join(run, rel)), rel

    # Ledger populated with the stub's measured usage.
    ledger = json.load(open(os.path.join(run, "budget-ledger.json")))
    assert ledger["usage_source"] == "measured"
    assert ledger["totals"]["input_tokens"] > 0
    assert ledger["totals"]["usd"] > 0


def test_phase_order(project, monkeypatch):
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    assert orch.run_orchestrator(project_root=".") is True
    order = _order(project)
    # CTO brief precedes research; deployment-brief precedes devops.
    assert order[0] == "cto"
    assert order.index("research-lead") < order.index("architect")
    assert order.index("architect") < order.index("engineering-lead")
    assert order.index("engineering-lead") < order.index("devops-lead")
    # Two CTO steps (survey-and-brief, deployment-brief).
    assert order.count("cto") == 2


def test_gate_failure_retries(project, monkeypatch):
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    monkeypatch.setenv("AGENTORG_STUB_FAIL_FIRST", "architect")
    ok = orch.run_orchestrator(project_root=".")
    assert ok is True
    calls = json.load(
        open(os.path.join(".agentorg", "runs", "latest", "stub-calls.json"))
    )
    # architect invoked twice: invalid (missing task-breakdown) then valid.
    assert calls["architect"] == 2


def test_blocked_flow_appends_decision(project, monkeypatch):
    # Take the recommendation when a blocker is surfaced.
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    monkeypatch.setenv("AGENTORG_STUB_BLOCK", "research-lead")
    ok = orch.run_orchestrator(project_root=".")
    assert ok is True

    decisions = open(os.path.join(".agentorg", "decisions.md")).read()
    # A decision entry was recorded; the recommendation was taken (Enter).
    assert "Decision: skip SSO" in decisions
    # The resolved blocked file was archived.
    resolved = os.path.join(
        ".agentorg", "runs", "latest", "blocked", "resolved"
    )
    assert any(f.startswith("blocked-") for f in os.listdir(resolved))


def test_estimation_abort_stops_before_engineering(project, monkeypatch):
    def abort_prompt(msg, default=None, show_default=True):
        if "bort" in msg.lower():
            return "a"
        if "choose" in msg.lower():
            return ""
        return default if default is not None else ""

    monkeypatch.setattr(orch.click, "prompt", abort_prompt)
    ok = orch.run_orchestrator(project_root=".")
    assert ok is False

    run = os.path.join(".agentorg", "runs", "latest")
    assert os.path.exists(os.path.join(run, "handoffs", "task-breakdown.md"))
    assert not os.path.exists(
        os.path.join(run, "handoffs", "engineering-completion-report.md")
    )
    order = _order(project)
    assert "engineering-lead" not in order
    # Estimation choice recorded.
    assert "abort" in open(os.path.join(".agentorg", "decisions.md")).read()


def _set_cap(cap_tokens):
    path = os.path.join(".agentorg", "runs", "latest", "budget-ledger.json")
    led = json.load(open(path))
    led["cap_tokens"] = cap_tokens
    json.dump(led, open(path, "w"))


def test_devops_cap_check_continue(project, monkeypatch):
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    monkeypatch.setattr(orch.click, "confirm", lambda *a, **k: True)
    _set_cap(1000)  # tiny cap -> projected devops overrun triggers the check
    ok = orch.run_orchestrator(project_root=".")
    assert ok is True
    run = os.path.join(".agentorg", "runs", "latest")
    assert os.path.exists(os.path.join(run, "handoffs", "deployment-report.md"))
    decisions = open(os.path.join(".agentorg", "decisions.md")).read()
    assert "budget_cap" in decisions
    assert "Decision: continue" in decisions


def test_devops_cap_check_decline_aborts(project, monkeypatch):
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    monkeypatch.setattr(orch.click, "confirm", lambda *a, **k: False)
    _set_cap(1000)
    ok = orch.run_orchestrator(project_root=".")
    assert ok is False
    run = os.path.join(".agentorg", "runs", "latest")
    # Engineering finished; devops never ran.
    assert os.path.exists(
        os.path.join(run, "handoffs", "engineering-completion-report.md")
    )
    assert not os.path.exists(os.path.join(run, "handoffs", "deployment-report.md"))
    assert "engineering-lead" in _order(project)
    assert "devops-lead" not in _order(project)
    decisions = open(os.path.join(".agentorg", "decisions.md")).read()
    assert "Decision: abort" in decisions


def test_resume_skips_completed_phases(project, monkeypatch):
    monkeypatch.setattr(orch.click, "prompt", _proceed_prompt)
    assert orch.run_orchestrator(project_root=".") is True
    # Reset call counter; a second orchestrator run should skip every phase.
    run = os.path.join(".agentorg", "runs", "latest")
    os.remove(os.path.join(run, "stub-calls.json"))
    os.remove(os.path.join(run, "logs", "stub-order.log"))
    assert orch.run_orchestrator(project_root=".") is True
    # Nothing re-invoked (all phases complete, brief present).
    assert _order(project) == []

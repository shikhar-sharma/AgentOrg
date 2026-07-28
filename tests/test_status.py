"""Tests for `agentorg status` (G4) and the objective wizard (G1)."""

import json
import os

import pytest

from agentorg import budget as budgetmod
from agentorg import init_flow
from agentorg.scaffold import create_run_directory
from agentorg.status import status_report


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    create_run_directory(is_greenfield=True)
    return tmp_path


def _write(run_dir, rel, text="x"):
    path = os.path.join(run_dir, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def test_status_no_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert "No runs found" in status_report(".")


def test_status_reports_phase_progress(project):
    run = os.path.join(".agentorg", "runs", "latest")
    _write(run, "handoffs/research-output-manifest.md")
    _write(run, "logs/run-log.md", "- research: started x ended y gate=PASS\n")
    out = status_report(".")
    assert "✓ research — complete [gate PASS]" in out
    assert "▶ architect — active" in out
    assert "• devops — pending" in out


def test_status_reports_blocker(project):
    run = os.path.join(".agentorg", "runs", "latest")
    _write(
        run,
        "blocked/blocked-cto-1.md",
        "raised_by: cto\nraised_at: 2026-01-01T00:00:00\nphase: research\n"
        "escalation_target: user\ntype: ambiguity\n"
        "description: The scope is unclear here.\ncontext: c\nattempts: 1\n"
        "blocks_tasks: []\nblocks_phase: true\n"
        "estimated_cost_if_unresolved: high\n"
        "options:\n  - label: a\n    description: d\n    tradeoff: t\n"
        "recommendation: a\nrationale: r\nresponse_needed: decision\n",
    )
    out = status_report(".")
    assert "Unresolved blockers: 1" in out
    assert "cto: The scope is unclear here" in out


def test_status_reports_budget_and_calibration(project):
    run = os.path.join(".agentorg", "runs", "latest")
    ledger = budgetmod.initial_ledger(cap_tokens=1_000_000)
    budgetmod.fold_usage(ledger, "research",
                         budgetmod.Usage(input_tokens=1000, output_tokens=500, usd=0.1))
    with open(os.path.join(run, "budget-ledger.json"), "w") as f:
        json.dump(ledger, f)
    out = status_report(".")
    assert "Budget:" in out
    assert "source: measured" in out
    assert "Calibration:" in out
    assert "tokens/unit" in out


def test_status_degraded_budget(project):
    run = os.path.join(".agentorg", "runs", "latest")
    ledger = budgetmod.initial_ledger()
    ledger["usage_source"] = "unavailable"
    with open(os.path.join(run, "budget-ledger.json"), "w") as f:
        json.dump(ledger, f)
    out = status_report(".")
    assert "usage measurement unavailable" in out


# --------------------------------------------------------------------------- #
# wizard (G1)
# --------------------------------------------------------------------------- #
def test_wizard_writes_objective(project, monkeypatch):
    # Scripted answers: goal, one constraint then blank, blank oos, budget blank,
    # then [a]ccept.
    answers = iter([
        "Build a weather API",  # goal
        "Python 3.11",          # constraint 1
        "",                     # constraints done
        "",                     # out-of-scope done
        "",                     # budget dollars (blank)
        "a",                    # accept
    ])
    monkeypatch.setattr(init_flow.click, "prompt",
                        lambda *a, **k: next(answers))
    monkeypatch.setattr(
        init_flow, "_draft_objective_via_haiku",
        lambda ans: "## Goal\n" + ans["goal"] + "\n\n## Constraints\n- "
        + (ans["constraints"][0] if ans["constraints"] else "none") + "\n",
    )
    ok = init_flow._run_wizard({"is_greenfield": True, "code_root": "src/"})
    assert ok is True
    assert os.path.exists("objective.md")
    content = open("objective.md").read()
    assert "Build a weather API" in content
    assert "Python 3.11" in content


def test_wizard_dollar_budget_converts_to_tokens(project, monkeypatch):
    captured = {}
    answers = iter([
        "Build a thing",  # goal
        "",               # constraints done
        "",               # oos done
        "50",             # budget dollars
        "a",              # accept
    ])
    monkeypatch.setattr(init_flow.click, "prompt", lambda *a, **k: next(answers))

    def fake_draft(ans):
        captured.update(ans)
        return "## Goal\n" + ans["goal"] + "\n"

    monkeypatch.setattr(init_flow, "_draft_objective_via_haiku", fake_draft)
    init_flow._run_wizard({"is_greenfield": True, "code_root": "src/"})
    # $50 at the opus blended rate ($10/MTok) = 5,000,000 tokens.
    assert captured["budget_cap"] == 5_000_000


def test_wizard_api_unavailable_falls_back(project, monkeypatch):
    answers = iter([
        "Build a thing",  # goal
        "",               # constraints done
        "",               # oos done
        "",               # budget
    ])
    monkeypatch.setattr(init_flow.click, "prompt", lambda *a, **k: next(answers))
    monkeypatch.setattr(init_flow, "_draft_objective_via_haiku", lambda ans: None)
    ok = init_flow._run_wizard({"is_greenfield": True, "code_root": "src/"})
    assert ok is False
    assert not os.path.exists("objective.md")

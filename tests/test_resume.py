"""Tests for resume detection and --from discard (Workstream B5)."""

import os

import pytest

from agentorg.init_flow import (
    _detect_completed_phases,
    _detect_resume_phase,
    _discard_phase_artifacts,
)


def _mk(run_dir, rel):
    path = os.path.join(run_dir, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("x")


@pytest.fixture
def run_dir(tmp_path):
    d = tmp_path / "run"
    (d / "handoffs").mkdir(parents=True)
    (d / "findings").mkdir(parents=True)
    (d / "blocked").mkdir(parents=True)
    return str(d)


def test_detects_no_phases(run_dir):
    assert _detect_completed_phases(run_dir) == []
    assert _detect_resume_phase(run_dir) == "research"


def test_detects_completed_phases(run_dir):
    _mk(run_dir, "handoffs/research-output-manifest.md")
    _mk(run_dir, "handoffs/task-breakdown.md")
    assert _detect_completed_phases(run_dir) == ["research", "architect"]
    assert _detect_resume_phase(run_dir) == "engineering"


def test_detection_is_artifact_based_and_sequential(run_dir):
    # An engineering artifact without architect's does not count architect done.
    _mk(run_dir, "handoffs/research-output-manifest.md")
    _mk(run_dir, "handoffs/engineering-completion-report.md")
    assert _detect_completed_phases(run_dir) == ["research"]
    assert _detect_resume_phase(run_dir) == "architect"


def test_from_research_clears_findings(run_dir):
    _mk(run_dir, "handoffs/research-output-manifest.md")
    _mk(run_dir, "handoffs/prd-auth.md")
    _mk(run_dir, "handoffs/research-brief.md")
    _mk(run_dir, "findings/finding-q1.md")
    _mk(run_dir, "handoffs/task-breakdown.md")
    removed = _discard_phase_artifacts(run_dir, "research")
    assert not os.path.exists(os.path.join(run_dir, "findings", "finding-q1.md"))
    assert not os.path.exists(
        os.path.join(run_dir, "handoffs", "research-output-manifest.md")
    )
    # Later-phase artifacts discarded too.
    assert not os.path.exists(os.path.join(run_dir, "handoffs", "task-breakdown.md"))
    assert any("findings/finding-q1.md" == r for r in removed)


def test_from_architect_keeps_research(run_dir):
    _mk(run_dir, "handoffs/research-output-manifest.md")
    _mk(run_dir, "findings/finding-q1.md")
    _mk(run_dir, "handoffs/adr-auth.md")
    _mk(run_dir, "handoffs/task-breakdown.md")
    _discard_phase_artifacts(run_dir, "architect")
    # Research artifacts (incl. findings) survive.
    assert os.path.exists(os.path.join(run_dir, "findings", "finding-q1.md"))
    assert os.path.exists(
        os.path.join(run_dir, "handoffs", "research-output-manifest.md")
    )
    assert not os.path.exists(os.path.join(run_dir, "handoffs", "adr-auth.md"))


def test_from_clears_phase_owned_blocked(run_dir):
    _mk(run_dir, "handoffs/research-output-manifest.md")
    with open(os.path.join(run_dir, "blocked", "blocked-architect-1.md"), "w") as f:
        f.write("phase: architect\ntype: ambiguity\n")
    with open(os.path.join(run_dir, "blocked", "blocked-research-lead-1.md"), "w") as f:
        f.write("phase: research\ntype: ambiguity\n")
    _discard_phase_artifacts(run_dir, "architect")
    assert not os.path.exists(
        os.path.join(run_dir, "blocked", "blocked-architect-1.md")
    )
    # A research-phase blocker is not discarded when discarding from architect.
    assert os.path.exists(
        os.path.join(run_dir, "blocked", "blocked-research-lead-1.md")
    )


def test_no_step_arithmetic_in_source():
    # B5 / fault 3: the "* 3 + 2" step formula must be gone.
    import agentorg.init_flow as m

    src = open(m.__file__).read()
    assert "* 3 + 2" not in src
    assert "lifecycle loop" not in src

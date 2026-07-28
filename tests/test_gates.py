"""Tests for the deterministic verification gates (Workstream A2)."""

import os
import shutil

import pytest

from agentorg import gates

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "artifacts", "valid")

# Handoff artifacts copied into every run dir.
_HANDOFF_FILES = [
    "research-brief.md",
    "research-output-manifest.md",
    "prd-auth.md",
    "adr-auth.md",
    "task-breakdown.md",
    "engineering-completion-report.md",
    "deployment-brief.md",
    "deployment-report.md",
]


def _build_run(tmp_path):
    """Create a consistent .agentorg run dir from the valid fixtures."""
    project = tmp_path
    run_dir = project / ".agentorg" / "runs" / "20260101T000000"
    handoffs = run_dir / "handoffs"
    findings = run_dir / "findings"
    logs = project / ".agentorg" / "logs"
    for d in (handoffs, findings, logs):
        d.mkdir(parents=True, exist_ok=True)

    for name in _HANDOFF_FILES:
        shutil.copy(os.path.join(FIXTURES, name), handoffs / name)
    shutil.copy(os.path.join(FIXTURES, "finding-q1.md"), findings / "finding-q1.md")

    (logs / "task-deviations.log").write_text("")
    # env with an empty run_prefix and code_root at the project root.
    env_dir = project / ".agentorg"
    (env_dir / "env").write_text(f"run_prefix=\nrepo_root={project}\n")
    return str(project), str(run_dir)


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def _read(path):
    with open(path) as f:
        return f.read()


# --------------------------------------------------------------------------- #
# research
# --------------------------------------------------------------------------- #
def test_gate_research_happy(tmp_path):
    _, run_dir = _build_run(tmp_path)
    res = gates.gate_research(run_dir)
    assert res.passed, res.report()


def test_gate_research_prd_count_mismatch(tmp_path):
    _, run_dir = _build_run(tmp_path)
    # Add an extra PRD file on disk not listed in the manifest.
    shutil.copy(
        os.path.join(FIXTURES, "prd-auth.md"),
        os.path.join(run_dir, "handoffs", "prd-extra.md"),
    )
    res = gates.gate_research(run_dir)
    assert not res.passed
    assert any("count mismatch" in e for e in res.errors)


def test_gate_research_unanswered_without_rationale(tmp_path):
    _, run_dir = _build_run(tmp_path)
    mpath = os.path.join(run_dir, "handoffs", "research-output-manifest.md")
    text = _read(mpath).replace(
        "primary_questions_answered:\n  - Q1\nprimary_questions_unanswered: []",
        "primary_questions_answered: []\nprimary_questions_unanswered:\n  - Q1",
    )
    _write(mpath, text)
    res = gates.gate_research(run_dir)
    assert not res.passed
    assert any("no rationale" in e for e in res.errors)


def test_gate_research_dangling_prd_file(tmp_path):
    _, run_dir = _build_run(tmp_path)
    os.remove(os.path.join(run_dir, "handoffs", "prd-auth.md"))
    res = gates.gate_research(run_dir)
    assert not res.passed
    assert any("does not exist" in e or "count mismatch" in e for e in res.errors)


# --------------------------------------------------------------------------- #
# architect
# --------------------------------------------------------------------------- #
def test_gate_architect_happy(tmp_path):
    _, run_dir = _build_run(tmp_path)
    res = gates.gate_architect(run_dir)
    assert res.passed, res.report()


def test_gate_architect_dangling_adr_ref(tmp_path):
    _, run_dir = _build_run(tmp_path)
    apath = os.path.join(run_dir, "handoffs", "adr-auth.md")
    _write(apath, _read(apath).replace("prd_ref: auth", "prd_ref: nonexistent"))
    res = gates.gate_architect(run_dir)
    assert not res.passed
    assert any("prd_ref" in e for e in res.errors)


def test_gate_architect_cycle_in_depends_on(tmp_path):
    _, run_dir = _build_run(tmp_path)
    tpath = os.path.join(run_dir, "handoffs", "task-breakdown.md")
    # Two tasks that depend on each other.
    text = _read(tpath).replace(
        """  - id: T1
    title: implement login
    description: implement the login endpoint
    adr_ref: auth
    prd_requirements:
      - FR1
    complexity: simple
    depends_on: []
    acceptance_criteria:
      - login returns a token""",
        """  - id: T1
    title: implement login
    description: implement the login endpoint
    adr_ref: auth
    prd_requirements:
      - FR1
    complexity: simple
    depends_on:
      - T2
    acceptance_criteria:
      - login returns a token
  - id: T2
    title: second
    description: second task
    adr_ref: auth
    prd_requirements: []
    complexity: simple
    depends_on:
      - T1
    acceptance_criteria:
      - works""",
    )
    _write(tpath, text)
    res = gates.gate_architect(run_dir)
    assert not res.passed
    assert any("circular dependency" in e for e in res.errors)


def test_gate_architect_unmapped_requirement(tmp_path):
    _, run_dir = _build_run(tmp_path)
    tpath = os.path.join(run_dir, "handoffs", "task-breakdown.md")
    _write(tpath, _read(tpath).replace("      - FR1", "      - FRX"))
    res = gates.gate_architect(run_dir)
    assert not res.passed
    assert any("FR1" in e and "not covered" in e for e in res.errors)


def test_gate_architect_dangling_dependency(tmp_path):
    _, run_dir = _build_run(tmp_path)
    tpath = os.path.join(run_dir, "handoffs", "task-breakdown.md")
    _write(tpath, _read(tpath).replace("depends_on: []", "depends_on:\n      - T99"))
    res = gates.gate_architect(run_dir)
    assert not res.passed
    assert any("T99" in e for e in res.errors)


# --------------------------------------------------------------------------- #
# engineering
# --------------------------------------------------------------------------- #
def test_gate_engineering_happy(tmp_path):
    project, run_dir = _build_run(tmp_path)
    res = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert res.passed, res.report()


def test_gate_engineering_build_command_fails(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "engineering-completion-report.md")
    _write(rpath, _read(rpath).replace('build_command: "true"', 'build_command: "false"'))
    res = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert not res.passed
    # build_status is 'passing' but re-run fails -> discrepancy is named.
    assert any("passing" in e and "failed" in e for e in res.errors)


def test_gate_engineering_test_command_fails(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "engineering-completion-report.md")
    _write(rpath, _read(rpath).replace('test_command: "true"', 'test_command: "false"'))
    res = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert not res.passed
    assert any("test_command" in e for e in res.errors)


def test_gate_engineering_missing_task(tmp_path):
    project, run_dir = _build_run(tmp_path)
    # Remove T1 from the completion report's task summary.
    rpath = os.path.join(run_dir, "handoffs", "engineering-completion-report.md")
    text = _read(rpath).replace(
        """  - id: T1
    title: implement login
    status: complete
    assigned_tier: sde1
    complexity_actual: simple
    files_affected:
      - src/auth.py
    acceptance_criteria_met:
      - login returns a token
    retry_count: 0""",
        """  - id: T2
    title: other
    status: complete
    assigned_tier: sde1
    complexity_actual: simple
    files_affected: []
    acceptance_criteria_met: []
    retry_count: 0""",
    )
    _write(rpath, text)
    res = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert not res.passed
    assert any("T1" in e and "missing" in e for e in res.errors)


def test_gate_engineering_issues_mismatch(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "engineering-completion-report.md")
    _write(rpath, _read(rpath).replace("issues_raised: 0", "issues_raised: 3"))
    res = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert not res.passed
    assert any("issues_raised" in e for e in res.errors)


def test_gate_engineering_skipped_needs_deviation_log(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "engineering-completion-report.md")
    _write(rpath, _read(rpath).replace("status: complete", "status: skipped"))
    res = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert not res.passed
    assert any("task-deviations.log" in e for e in res.errors)
    # With a matching log entry, the deviation check passes.
    log = os.path.join(project, ".agentorg", "logs", "task-deviations.log")
    _write(log, "T1 skipped: not needed\n")
    res2 = gates.gate_engineering(run_dir, project_root=project, code_root=project)
    assert all("task-deviations.log" not in e for e in res2.errors)


# --------------------------------------------------------------------------- #
# devops
# --------------------------------------------------------------------------- #
def test_gate_devops_happy(tmp_path):
    project, run_dir = _build_run(tmp_path)
    res = gates.gate_devops(run_dir, project_root=project, code_root=project)
    assert res.passed, res.report()


def test_gate_devops_verification_command_fails(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "deployment-report.md")
    _write(rpath, _read(rpath).replace('verification_command: "true"', 'verification_command: "false"'))
    res = gates.gate_devops(run_dir, project_root=project, code_root=project)
    assert not res.passed
    assert any("verification_command" in e for e in res.errors)


def test_gate_devops_unverified_warns(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "deployment-report.md")
    _write(rpath, _read(rpath).replace('verification_command: "true"', "verification_command: null"))
    res = gates.gate_devops(run_dir, project_root=project, code_root=project)
    assert res.passed, res.report()
    assert any("unverified" in w for w in res.warnings)


def test_gate_devops_rollback_required_fails(tmp_path):
    project, run_dir = _build_run(tmp_path)
    rpath = os.path.join(run_dir, "handoffs", "deployment-report.md")
    _write(rpath, _read(rpath).replace("rollback_required: false", "rollback_required: true"))
    res = gates.gate_devops(run_dir, project_root=project, code_root=project)
    assert not res.passed
    assert any("rollback_required" in e for e in res.errors)


def test_run_gate_dispatch(tmp_path):
    project, run_dir = _build_run(tmp_path)
    res = gates.run_gate("research", run_dir)
    assert res.passed
    res = gates.run_gate("engineering", run_dir, project_root=project, code_root=project)
    assert res.passed
    with pytest.raises(ValueError):
        gates.run_gate("bogus", run_dir)


# --------------------------------------------------------------------------- #
# venv activation prefix — POSIX compatibility (pre-merge fix #1/#2)
# --------------------------------------------------------------------------- #
def test_venv_run_prefix_is_posix_dot_source():
    from agentorg.init_flow import _venv_run_prefix

    prefix = _venv_run_prefix("/tmp/venv")
    assert prefix.startswith(". ")
    assert "source " not in prefix
    assert prefix == ". /tmp/venv/bin/activate &&"


def test_no_bashism_source_in_venv_prefix_source():
    # Guard: the init_flow source must not reintroduce `source ...activate`.
    import agentorg.init_flow as m

    src = open(m.__file__).read()
    assert "source " not in src or "bin/activate" not in src
    # More precisely, no `source <...>/bin/activate` construction remains.
    import re
    assert not re.search(r"source\s+[^\n]*bin/activate", src)


def test_venv_prefix_runs_under_bin_sh(tmp_path):
    import subprocess
    import sys

    from agentorg.init_flow import _venv_run_prefix

    venv = tmp_path / "venv"
    result = subprocess.run(
        [sys.executable, "-m", "venv", str(venv)],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not (venv / "bin" / "activate").exists():
        pytest.skip("venv creation unavailable on this machine")

    prefix = _venv_run_prefix(str(venv))
    # Exercises the dot-prefix under the actual /bin/sh (dash on Debian/Ubuntu).
    code, out = gates.run_command(
        "python -c 'pass'", run_prefix=prefix, cwd=str(tmp_path)
    )
    assert code == 0, out

"""Deterministic verification gates (Workstream A2).

Each gate parses the phase's artifacts, runs cross-checks, and — for the
engineering and devops phases — independently re-executes the build/test and
verification commands declared in the reports. A gate never trusts an agent's
self-attestation: it re-runs commands and compares.

Gates are exposed as library functions (called by the orchestrator) and via the
``agentorg gate {research|architect|engineering|devops}`` command, which prints
the error report and exits with a matching code.
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
from dataclasses import dataclass, field

from agentorg.artifacts import (
    ADR,
    DeploymentReport,
    EngineeringCompletionReport,
    Finding,
    PRD,
    ResearchBrief,
    ResearchOutputManifest,
    TaskBreakdown,
    parse_artifact,
)

DEFAULT_COMMAND_TIMEOUT = 900  # seconds, per re-run command


# --------------------------------------------------------------------------- #
# Result type
# --------------------------------------------------------------------------- #
@dataclass
class GateResult:
    phase: str
    passed: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def fail(self, msg: str) -> None:
        self.passed = False
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def report(self) -> str:
        lines = []
        status = "PASS" if self.passed else "FAIL"
        lines.append(f"gate {self.phase}: {status}")
        for w in self.warnings:
            lines.append(f"  ! {w}")
        for e in self.errors:
            lines.append(f"  ✗ {e}")
        if self.passed and not self.errors:
            lines.append("  ✓ all checks passed")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _handoffs(run_dir: str) -> str:
    return os.path.join(run_dir, "handoffs")


def _findings(run_dir: str) -> str:
    return os.path.join(run_dir, "findings")


def _errs_to_str(errors) -> str:
    return "; ".join(str(e) for e in errors)


def load_env_config(project_root: str = ".") -> dict:
    """Parse ``.agentorg/env`` (key=value lines) into a dict."""
    path = os.path.join(project_root, ".agentorg", "env")
    cfg: dict = {}
    if not os.path.exists(path):
        return cfg
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def resolve_code_root(project_root: str = ".") -> str:
    """Determine the code root for re-running commands.

    Prefers ``repo_root`` then ``code_root`` from ``.agentorg/env``; falls back
    to the project root.
    """
    cfg = load_env_config(project_root)
    for key in ("repo_root", "code_root"):
        val = cfg.get(key)
        if val:
            val = val.rstrip("/") or "."
            candidate = val if os.path.isabs(val) else os.path.join(project_root, val)
            if os.path.isdir(candidate):
                return candidate
    return project_root


def run_command(
    command: str,
    run_prefix: str = "",
    cwd: str = ".",
    timeout: int = DEFAULT_COMMAND_TIMEOUT,
) -> tuple[int, str]:
    """Run a shell command (optionally with an env activation prefix).

    Returns ``(exit_code, combined_output_tail)``. A non-zero code, timeout, or
    launch failure all surface as a non-zero return.
    """
    full = f"{run_prefix} {command}".strip() if run_prefix else command
    try:
        proc = subprocess.run(
            full,
            shell=True,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, output[-4000:]
    except subprocess.TimeoutExpired:
        return 124, f"command timed out after {timeout}s: {full}"
    except OSError as exc:
        return 127, f"failed to launch command: {exc}"


def _prd_ids_from_disk(handoffs: str) -> set[str]:
    ids = set()
    for path in glob.glob(os.path.join(handoffs, "prd-*.md")):
        base = os.path.basename(path)
        ids.add(base[len("prd-"):-len(".md")])
    return ids


def _adr_ids_from_disk(handoffs: str) -> set[str]:
    ids = set()
    for path in glob.glob(os.path.join(handoffs, "adr-*.md")):
        base = os.path.basename(path)
        ids.add(base[len("adr-"):-len(".md")])
    return ids


# --------------------------------------------------------------------------- #
# gate research
# --------------------------------------------------------------------------- #
def gate_research(run_dir: str = ".agentorg/runs/latest") -> GateResult:
    res = GateResult("research")
    handoffs = _handoffs(run_dir)
    findings = _findings(run_dir)

    manifest_path = os.path.join(handoffs, "research-output-manifest.md")
    if not os.path.exists(manifest_path):
        res.fail(f"missing {manifest_path}")
        return res
    manifest, errors = parse_artifact(manifest_path, ResearchOutputManifest)
    if errors:
        res.fail(f"research-output-manifest.md invalid: {_errs_to_str(errors)}")
        return res

    # Every file in the PRD index exists.
    for entry in manifest.prds:
        candidates = [
            os.path.join(handoffs, entry.file),
            os.path.join(handoffs, os.path.basename(entry.file)),
            os.path.join(run_dir, entry.file),
        ]
        if not any(os.path.exists(c) for c in candidates):
            res.fail(
                f"manifest PRD index references '{entry.file}' (id {entry.id}) "
                f"which does not exist in handoffs/"
            )

    # PRD count in manifest == prd-*.md count on disk.
    disk_prds = glob.glob(os.path.join(handoffs, "prd-*.md"))
    if len(manifest.prds) != len(disk_prds):
        res.fail(
            f"PRD count mismatch: manifest lists {len(manifest.prds)}, "
            f"{len(disk_prds)} prd-*.md file(s) on disk"
        )

    # Every PRD parses.
    for path in sorted(disk_prds):
        _, prd_errors = parse_artifact(path, PRD)
        if prd_errors:
            res.fail(f"{os.path.basename(path)} invalid: {_errs_to_str(prd_errors)}")

    # Every primary question from the brief is accounted for.
    brief_path = os.path.join(handoffs, "research-brief.md")
    if os.path.exists(brief_path):
        brief, brief_errors = parse_artifact(brief_path, ResearchBrief)
        if brief_errors:
            res.fail(f"research-brief.md invalid: {_errs_to_str(brief_errors)}")
        else:
            answered = set(manifest.primary_questions_answered)
            unanswered = set(manifest.primary_questions_unanswered)
            for q in brief.primary_questions:
                if q not in answered and q not in unanswered:
                    res.fail(
                        "primary question from brief not accounted for in "
                        f"manifest: {q!r}"
                    )
            # Unanswered questions each need a rationale.
            for q in manifest.primary_questions_unanswered:
                if q not in manifest.unanswered_rationale or not str(
                    manifest.unanswered_rationale.get(q, "")
                ).strip():
                    res.fail(
                        f"unanswered primary question has no rationale: {q!r}"
                    )
    else:
        res.warn("research-brief.md not found — cannot cross-check primary questions")

    # Every finding parses.
    if os.path.isdir(findings):
        for path in sorted(glob.glob(os.path.join(findings, "finding-*.md"))):
            _, f_errors = parse_artifact(path, Finding)
            if f_errors:
                res.fail(
                    f"{os.path.basename(path)} invalid: {_errs_to_str(f_errors)}"
                )

    return res


# --------------------------------------------------------------------------- #
# gate architect
# --------------------------------------------------------------------------- #
def gate_architect(run_dir: str = ".agentorg/runs/latest") -> GateResult:
    res = GateResult("architect")
    handoffs = _handoffs(run_dir)

    tb_path = os.path.join(handoffs, "task-breakdown.md")
    if not os.path.exists(tb_path):
        res.fail(f"missing {tb_path}")
        return res
    tb, tb_errors = parse_artifact(tb_path, TaskBreakdown)
    if tb_errors:
        res.fail(f"task-breakdown.md invalid: {_errs_to_str(tb_errors)}")
        return res

    # Every ADR parses.
    adr_paths = sorted(glob.glob(os.path.join(handoffs, "adr-*.md")))
    adrs = {}
    for path in adr_paths:
        adr, adr_errors = parse_artifact(path, ADR)
        if adr_errors:
            res.fail(f"{os.path.basename(path)} invalid: {_errs_to_str(adr_errors)}")
        else:
            base = os.path.basename(path)
            adrs[base[len("adr-"):-len(".md")]] = adr

    prd_ids_disk = _prd_ids_from_disk(handoffs)
    # PRD ids also from the manifest, if present.
    manifest_path = os.path.join(handoffs, "research-output-manifest.md")
    prd_ids = set(prd_ids_disk)
    if os.path.exists(manifest_path):
        manifest, m_err = parse_artifact(manifest_path, ResearchOutputManifest)
        if not m_err:
            prd_ids |= {p.id for p in manifest.prds}

    # ADR count == PRD count.
    if len(adr_paths) != len(prd_ids_disk):
        res.fail(
            f"ADR count ({len(adr_paths)}) != PRD count ({len(prd_ids_disk)})"
        )

    # Every ADR's prd_ref resolves.
    for adr_id, adr in adrs.items():
        if adr.prd_ref not in prd_ids:
            res.fail(
                f"adr-{adr_id}.md prd_ref '{adr.prd_ref}' does not resolve to a "
                f"known PRD id"
            )

    adr_ids = set(adrs.keys()) | _adr_ids_from_disk(handoffs)

    # component_order entries reference valid ADR ids, and cover the ADR set.
    for entry in tb.component_order:
        if entry not in adr_ids:
            res.fail(
                f"component_order entry '{entry}' does not resolve to a known "
                f"ADR id"
            )
    for adr_id in adr_ids:
        if adr_id not in tb.component_order:
            res.fail(
                f"ADR '{adr_id}' is missing from component_order (order must "
                f"match the ADR sequence)"
            )

    # Task-level checks.
    task_ids = {t.id for t in tb.tasks}
    for task in tb.tasks:
        if task.adr_ref not in adr_ids:
            res.fail(
                f"task '{task.id}' adr_ref '{task.adr_ref}' does not resolve to "
                f"a known ADR id"
            )
        for dep in task.depends_on:
            if dep not in task_ids:
                res.fail(
                    f"task '{task.id}' depends_on '{dep}' which is not a known "
                    f"task id"
                )
        if len(task.acceptance_criteria) < 1:
            res.fail(f"task '{task.id}' has no acceptance criteria")

    # Cycle detection in depends_on graph.
    cycle = _find_cycle({t.id: t.depends_on for t in tb.tasks})
    if cycle:
        res.fail(f"circular dependency in depends_on graph: {' -> '.join(cycle)}")

    # Every PRD functional requirement id appears in at least one task.
    required_ids: set[str] = set()
    for path in sorted(glob.glob(os.path.join(handoffs, "prd-*.md"))):
        prd, prd_err = parse_artifact(path, PRD)
        if not prd_err:
            required_ids |= {r.id for r in prd.requirements}
    covered: set[str] = set()
    for task in tb.tasks:
        covered |= set(task.prd_requirements)
    for req_id in sorted(required_ids - covered):
        res.fail(
            f"PRD functional requirement '{req_id}' is not covered by any task's "
            f"prd_requirements"
        )

    return res


def _find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    """Return a cycle path if the dependency graph has one, else None."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        color[node] = GRAY
        stack.append(node)
        for nxt in graph.get(node, []):
            if nxt not in color:
                continue  # dangling dep reported separately
            if color[nxt] == GRAY:
                idx = stack.index(nxt)
                return stack[idx:] + [nxt]
            if color[nxt] == WHITE:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        color[node] = BLACK
        return None

    for n in graph:
        if color[n] == WHITE:
            found = visit(n)
            if found:
                return found
    return None


# --------------------------------------------------------------------------- #
# gate engineering
# --------------------------------------------------------------------------- #
def gate_engineering(
    run_dir: str = ".agentorg/runs/latest",
    project_root: str = ".",
    code_root: str | None = None,
    run_prefix: str | None = None,
    command_timeout: int = DEFAULT_COMMAND_TIMEOUT,
) -> GateResult:
    res = GateResult("engineering")
    handoffs = _handoffs(run_dir)

    report_path = os.path.join(handoffs, "engineering-completion-report.md")
    if not os.path.exists(report_path):
        res.fail(f"missing {report_path}")
        return res
    report, errors = parse_artifact(report_path, EngineeringCompletionReport)
    if errors:
        res.fail(
            f"engineering-completion-report.md invalid: {_errs_to_str(errors)}"
        )
        return res

    # Cross-check task coverage against task-breakdown.
    tb_path = os.path.join(handoffs, "task-breakdown.md")
    if os.path.exists(tb_path):
        tb, tb_err = parse_artifact(tb_path, TaskBreakdown)
        if not tb_err:
            report_task_ids = {t.id for t in report.tasks}
            for task in tb.tasks:
                if task.id not in report_task_ids:
                    res.fail(
                        f"task '{task.id}' from task-breakdown is missing from "
                        f"the completion report"
                    )
            # skipped/added tasks need a deviation-log entry.
            dev_log = os.path.join(project_root, ".agentorg", "logs", "task-deviations.log")
            dev_text = ""
            if os.path.exists(dev_log):
                with open(dev_log) as f:
                    dev_text = f.read()
            for t in report.tasks:
                if t.status.value in ("skipped", "added") and t.id not in dev_text:
                    res.fail(
                        f"task '{t.id}' is {t.status.value} but has no matching "
                        f"entry in .agentorg/logs/task-deviations.log"
                    )

    # Report-level invariants.
    if not report.component_order_followed:
        res.fail("component_order_followed is false")
    if report.issues_raised != report.issues_resolved:
        res.fail(
            f"issues_raised ({report.issues_raised}) != issues_resolved "
            f"({report.issues_resolved})"
        )
    if report.outstanding_issues:
        res.fail(
            f"outstanding_issues is not empty: {report.outstanding_issues}"
        )
    for crit in report.criteria:
        if not crit.met:
            res.fail(f"engineering success criterion not met: {crit.criterion!r}")

    # Independent re-verification (fault 6).
    if code_root is None:
        code_root = resolve_code_root(project_root)
    if run_prefix is None:
        run_prefix = load_env_config(project_root).get("run_prefix", "")

    build_code, build_out = run_command(
        report.build_command, run_prefix, code_root, command_timeout
    )
    if build_code != 0:
        detail = build_out.strip().splitlines()[-1] if build_out.strip() else ""
        if report.build_status.value == "passing":
            res.fail(
                "report claims build_status=passing; independent re-run of "
                f"build_command failed (exit {build_code}). {detail}"
            )
        else:
            res.fail(
                f"independent re-run of build_command failed (exit {build_code}). "
                f"{detail}"
            )

    test_code, test_out = run_command(
        report.test_command, run_prefix, code_root, command_timeout
    )
    if test_code != 0:
        detail = test_out.strip().splitlines()[-1] if test_out.strip() else ""
        res.fail(
            f"independent re-run of test_command failed (exit {test_code}). "
            f"{detail}"
        )

    return res


# --------------------------------------------------------------------------- #
# gate devops
# --------------------------------------------------------------------------- #
def gate_devops(
    run_dir: str = ".agentorg/runs/latest",
    project_root: str = ".",
    code_root: str | None = None,
    run_prefix: str | None = None,
    command_timeout: int = DEFAULT_COMMAND_TIMEOUT,
) -> GateResult:
    res = GateResult("devops")
    handoffs = _handoffs(run_dir)

    report_path = os.path.join(handoffs, "deployment-report.md")
    if not os.path.exists(report_path):
        res.fail(f"missing {report_path}")
        return res
    report, errors = parse_artifact(report_path, DeploymentReport)
    if errors:
        res.fail(f"deployment-report.md invalid: {_errs_to_str(errors)}")
        return res

    if report.overall.value != "pass":
        res.fail(f"deployment overall is '{report.overall.value}', expected 'pass'")
    if report.rollback_required:
        res.fail("rollback_required is true")

    if code_root is None:
        code_root = resolve_code_root(project_root)
    if run_prefix is None:
        run_prefix = load_env_config(project_root).get("run_prefix", "")

    for crit in report.criteria:
        if not crit.met:
            res.fail(f"devops success criterion not met: {crit.criterion!r}")
            continue
        if crit.verification_command:
            code, out = run_command(
                crit.verification_command, run_prefix, code_root, command_timeout
            )
            if code != 0:
                detail = out.strip().splitlines()[-1] if out.strip() else ""
                res.fail(
                    f"verification_command for criterion {crit.criterion!r} "
                    f"failed (exit {code}). {detail}"
                )
        else:
            res.warn(
                f"criterion {crit.criterion!r} unverified (no command provided)"
            )

    return res


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #
_GATES = {
    "research": gate_research,
    "architect": gate_architect,
    "engineering": gate_engineering,
    "devops": gate_devops,
}


def run_gate(phase: str, run_dir: str = ".agentorg/runs/latest", **kwargs) -> GateResult:
    """Run a gate by phase name. Extra kwargs are forwarded where accepted."""
    fn = _GATES.get(phase)
    if fn is None:
        raise ValueError(f"unknown gate phase: {phase}")
    if phase in ("engineering", "devops"):
        return fn(run_dir, **kwargs)
    return fn(run_dir)

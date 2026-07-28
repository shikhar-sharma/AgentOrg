"""Python orchestrator — the process supervisor (Workstream B).

v0.3.0 inverts the architecture: Python owns the run. Phase sequencing, gate
validation, budget accounting, retry limits, BLOCKED routing, the estimation
pass, and liveness are all code here. LLM agents are invoked headlessly per
phase (via the invocation adapter) and do only judgment work.

The main loop, per phase in order research -> architect -> engineering ->
devops:

  1. Build the phase prompt and invoke the lead headlessly (timeout enforced).
  2. Fold the measured usage into the budget ledger.
  3. Scan blocked/ for new files -> BLOCKED resolution -> re-invoke (free).
  4. Run the phase gate. On failure, re-invoke with the error report appended,
     capped at 2 retries; after the cap, synthesize a BLOCKED and ask the user.
  5. Between architect and engineering: the estimation pass + user confirmation.
  6. On gate pass: update phase-status.md, run-log.md, and CLAUDE.md living
     sections.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
from dataclasses import dataclass

import click

from agentorg import budget as budgetmod
from agentorg import gates
from agentorg.artifacts import (
    ADR,
    Blocked,
    ResearchBrief,
    TaskBreakdown,
    parse_artifact,
)
from agentorg.invoke import invoke_agent, result_text

PHASE_ORDER = ["research", "architect", "engineering", "devops"]
PHASE_LEAD = {
    "research": "research-lead",
    "architect": "architect",
    "engineering": "engineering-lead",
    "devops": "devops-lead",
}
# Artifact-based phase completion (resume detection stays stateless, B5).
PHASE_PRIMARY_ARTIFACT = {
    "research": "handoffs/research-output-manifest.md",
    "architect": "handoffs/task-breakdown.md",
    "engineering": "handoffs/engineering-completion-report.md",
    "devops": "handoffs/deployment-report.md",
}
GATE_RETRY_CAP = 2


def _now_iso() -> str:
    import datetime

    return datetime.datetime.now().isoformat(timespec="seconds")


@dataclass
class PhaseOutcome:
    phase: str
    passed: bool
    aborted: bool = False


class Orchestrator:
    def __init__(
        self,
        project_root: str = ".",
        run_dir: str | None = None,
        claude_bin: str | None = None,
    ):
        self.project_root = project_root
        self.run_dir = run_dir or os.path.join(
            project_root, ".agentorg", "runs", "latest"
        )
        self.handoffs = os.path.join(self.run_dir, "handoffs")
        self.findings = os.path.join(self.run_dir, "findings")
        self.blocked_dir = os.path.join(self.run_dir, "blocked")
        self.logs_dir = os.path.join(self.run_dir, "logs")
        self.ledger_path = os.path.join(self.run_dir, "budget-ledger.json")
        self.decisions_path = os.path.join(project_root, ".agentorg", "decisions.md")
        self.calibration_path = os.path.join(
            project_root, ".agentorg", "calibration.json"
        )
        self.claude_md = os.path.join(project_root, "CLAUDE.md")
        if claude_bin:
            os.environ["AGENTORG_CLAUDE_BIN"] = claude_bin
        self.config = self._load_config()
        self.env = gates.load_env_config(project_root)
        self.code_root = gates.resolve_code_root(project_root)
        self.run_prefix = self.env.get("run_prefix", "")
        self.aborted = False

    # ------------------------------------------------------------------ #
    # config / ledger helpers
    # ------------------------------------------------------------------ #
    def _load_config(self) -> dict:
        path = os.path.join(self.project_root, ".agentorg", "config.json")
        if os.path.exists(path):
            with open(path) as f:
                return json.load(f)
        from agentorg.scaffold import _default_config

        return _default_config()

    def _phase_complete(self, phase: str) -> bool:
        return os.path.exists(
            os.path.join(self.run_dir, PHASE_PRIMARY_ARTIFACT[phase])
        )

    def _timeout(self, phase: str) -> int:
        return int(
            self.config.get("phase_timeouts_seconds", {}).get(phase, 1800)
        )

    def _command_timeout(self) -> int:
        return int(self.config.get("command_timeout_seconds", 900))

    def _load_ledger(self) -> dict:
        if os.path.exists(self.ledger_path):
            return budgetmod.load_ledger(self.ledger_path)
        return budgetmod.initial_ledger()

    def _fold(self, phase: str, result) -> None:
        ledger = self._load_ledger()
        source = "measured" if result.usage is not None else "unavailable"
        budgetmod.fold_usage(ledger, phase, result.usage, source)
        budgetmod.save_ledger(ledger, self.ledger_path)

    # ------------------------------------------------------------------ #
    # decisions.md
    # ------------------------------------------------------------------ #
    def _prior_decisions(self) -> str:
        if os.path.exists(self.decisions_path):
            with open(self.decisions_path) as f:
                return f.read()
        return ""

    def _append_decision(self, agent: str, blocked_type: str, question: str, decision: str) -> None:
        os.makedirs(os.path.dirname(self.decisions_path), exist_ok=True)
        entry = (
            f"\n## {_now_iso()} — {agent} — {blocked_type}\n"
            f"Question: {question[:200]}\n"
            f"Decision: {decision}\n"
        )
        with open(self.decisions_path, "a") as f:
            f.write(entry)

    # ------------------------------------------------------------------ #
    # logging / living sections
    # ------------------------------------------------------------------ #
    def _log(self, msg: str) -> None:
        click.echo(msg)

    def _append_run_log(self, line: str) -> None:
        os.makedirs(self.logs_dir, exist_ok=True)
        with open(os.path.join(self.logs_dir, "run-log.md"), "a") as f:
            f.write(line.rstrip() + "\n")

    def _set_phase_status(self, phase: str, status: str) -> None:
        with open(os.path.join(self.run_dir, "phase-status.md"), "w") as f:
            f.write(f"# phase-status\n\ncurrent_phase: {phase}\nstatus: {status}\n")
        self._set_claude_section("Current Phase", f"{phase} — {status}")

    def _set_claude_section(self, heading: str, body: str) -> None:
        """Replace (or create) a ## heading's body in CLAUDE.md (B6)."""
        if not os.path.exists(self.claude_md):
            return
        with open(self.claude_md) as f:
            text = f.read()
        marker = f"## {heading}"
        block = f"{marker}\n{body}\n"
        if marker in text:
            import re

            text = re.sub(
                rf"^{re.escape(marker)}\n.*?(?=^## |\Z)",
                block + "\n",
                text,
                count=1,
                flags=re.DOTALL | re.MULTILINE,
            )
        else:
            text = text.rstrip() + "\n\n" + block
        with open(self.claude_md, "w") as f:
            f.write(text)

    def _record_adr_decisions(self) -> None:
        lines = []
        for path in sorted(glob.glob(os.path.join(self.handoffs, "adr-*.md"))):
            adr, errs = parse_artifact(path, ADR)
            if errs:
                continue
            adr_id = os.path.basename(path)[len("adr-"):-len(".md")]
            for d in adr.decisions:
                lines.append(f"- [{adr_id}:{d.id}] {d.decision}")
        if lines:
            self._set_claude_section(
                "Key Architectural Decisions", "\n".join(lines)
            )

    # ------------------------------------------------------------------ #
    # prompts (B3)
    # ------------------------------------------------------------------ #
    def _base_prompt(self, body: str) -> str:
        decisions = self._prior_decisions().strip()
        parts = [
            "The constitution in .agentorg/schemas/ and CLAUDE.md is binding. "
            "Follow the constitution-first principle.",
            body,
        ]
        if decisions:
            parts.append(
                "Decisions on record (already made by the user — honour them, "
                "do not re-ask):\n" + decisions
            )
        return "\n\n".join(parts)

    def _phase_prompt(self, phase: str) -> str:
        bodies = {
            "research": (
                "You are leading the RESEARCH phase. Read "
                ".agentorg/runs/latest/init-context.md and "
                ".agentorg/runs/latest/handoffs/research-brief.md. Produce the "
                "findings (findings/finding-*.md), PRDs "
                "(handoffs/prd-*.md), and handoffs/research-output-manifest.md "
                "per your agent instructions. Ensure every artifact validates."
            ),
            "architect": (
                "You are the ARCHITECT. Read the research-output-manifest and "
                "every PRD in handoffs/. Produce one ADR per PRD "
                "(handoffs/adr-*.md, each including an idiom_deviations "
                "section) and handoffs/task-breakdown.md."
            ),
            "engineering": (
                "You are leading the ENGINEERING phase. Read "
                "handoffs/task-breakdown.md and the ADRs. Implement every task "
                "via your SDE/reviewer subagents, then write "
                "handoffs/engineering-completion-report.md with exact, "
                "reproducible build_command and test_command — the orchestrator "
                "re-runs them independently."
            ),
            "devops": (
                "You are leading the DEVOPS phase. Read "
                "handoffs/deployment-brief.md. Run CI and deploy via your "
                "subagents, then write handoffs/deployment-report.md. Provide a "
                "verification_command for each success criterion where possible "
                "— the orchestrator re-executes them."
            ),
        }
        return self._base_prompt(bodies[phase])

    def _cto_prompt(self, step: str) -> str:
        if step == "survey-and-brief":
            body = (
                "Perform the SURVEY-AND-BRIEF step only. Read "
                ".agentorg/runs/latest/init-context.md. If the project has "
                "existing code, survey it (use the graphify report if present, "
                "else structured exploration). Write "
                ".agentorg/runs/latest/handoffs/research-brief.md including a "
                "codebase_summary and the mandatory internal-API primary "
                "questions. Do not do anything else."
            )
        else:  # deployment-brief
            body = (
                "Perform the DEPLOYMENT-BRIEF step only. Read "
                "handoffs/engineering-completion-report.md and the ADRs, and "
                "write handoffs/deployment-brief.md. Do not do anything else."
            )
        return self._base_prompt(body)

    # ------------------------------------------------------------------ #
    # invocation
    # ------------------------------------------------------------------ #
    def _invoke(self, agent_name: str, prompt: str, phase: str):
        result = invoke_agent(
            agent_name,
            prompt,
            cwd=self.project_root,
            timeout=self._timeout(phase if phase in PHASE_ORDER else "research"),
        )
        self._fold("cto_steps" if agent_name == "cto" else phase, result)
        return result

    # ------------------------------------------------------------------ #
    # gate
    # ------------------------------------------------------------------ #
    def _run_gate(self, phase: str):
        kwargs = {}
        if phase in ("engineering", "devops"):
            kwargs = dict(
                project_root=self.project_root,
                code_root=self.code_root,
                run_prefix=self.run_prefix,
                command_timeout=self._command_timeout(),
            )
        return gates.run_gate(phase, run_dir=self.run_dir, **kwargs)

    # ------------------------------------------------------------------ #
    # blocked detection / resolution (B4, G3)
    # ------------------------------------------------------------------ #
    def _unresolved_blocked(self) -> list[str]:
        return sorted(glob.glob(os.path.join(self.blocked_dir, "blocked-*.md")))

    def _resolve_blocked(self, path: str) -> str:
        """Render a BLOCKED file, get the user's decision, record and archive it."""
        blocked, errs = parse_artifact(path, Blocked)
        click.echo("")
        if errs:
            click.echo(f"A blocker was raised ({os.path.basename(path)}) but did "
                       f"not parse cleanly: {errs[0]}")
            summary = "unparseable blocker"
            options = []
            recommendation = ""
            agent = "unknown"
            btype = "unknown"
            description = "see file"
        else:
            first_sentence = blocked.description.split(".")[0].strip()
            click.echo(f"⚠ {blocked.raised_by} is blocked: {first_sentence}")
            click.echo("")
            options = blocked.options
            for i, opt in enumerate(options, 1):
                mark = " → recommended" if opt.label == blocked.recommendation else ""
                click.echo(f"  {i}. {opt.label} — {opt.description} "
                           f"(tradeoff: {opt.tradeoff}){mark}")
            recommendation = blocked.recommendation
            agent = blocked.raised_by
            btype = blocked.type.value
            description = blocked.description
            summary = first_sentence

        # Prior decisions visible so repeat questions surface.
        prior = self._prior_decisions().strip()
        if prior:
            click.echo("")
            click.echo("Prior decisions on record:")
            click.echo(prior)

        click.echo("")
        click.echo("--- full blocked file (skip if you like) ---")
        with open(path) as f:
            click.echo(f.read())
        click.echo("--- end ---")

        n = len(options)
        answer = click.prompt(
            f"Choose 1-{n}, press Enter for the recommendation, or type a "
            f"free-text answer",
            default="",
            show_default=False,
        ).strip()

        if not answer:
            decision = recommendation or "(recommendation)"
        elif answer.isdigit() and 1 <= int(answer) <= n:
            decision = options[int(answer) - 1].label
        else:
            decision = answer

        self._append_decision(agent, btype, description, decision)

        # Archive the resolved file.
        resolved_dir = os.path.join(self.blocked_dir, "resolved")
        os.makedirs(resolved_dir, exist_ok=True)
        shutil.move(path, os.path.join(resolved_dir, os.path.basename(path)))
        return decision

    def _handle_blocked_files(self, phase: str, agent_name: str) -> bool:
        """Resolve all pending blocked files. Returns True if any were resolved."""
        pending = self._unresolved_blocked()
        if not pending:
            return False
        for path in pending:
            decision = self._resolve_blocked(path)
            reinvoke = self._base_prompt(
                f"A blocker you raised has been resolved. Blocked file: "
                f"{os.path.basename(path)}. User decision: {decision}. "
                f"Incorporate it and continue the {phase} phase."
            )
            self._invoke(agent_name, reinvoke, phase)
        return True

    def _synthesize_blocked(self, phase: str, agent_name: str, gate_report: str) -> str:
        """Write a BLOCKED file from gate errors after the retry cap (B1 step 5)."""
        ts = _now_iso().replace(":", "").replace("-", "")
        path = os.path.join(self.blocked_dir, f"blocked-{agent_name}-{ts}.md")
        os.makedirs(self.blocked_dir, exist_ok=True)
        content = (
            f"raised_by: {agent_name}\n"
            f"raised_at: {_now_iso()}\n"
            f"phase: {phase}\n"
            f"escalation_target: user\n"
            f"type: repeated_failure\n"
            f"description: The {phase} gate failed after {GATE_RETRY_CAP} retries.\n"
            f"context: |\n"
        )
        for ln in gate_report.splitlines():
            content += f"  {ln}\n"
        content += (
            f"attempts: {GATE_RETRY_CAP}\n"
            f"blocks_tasks: []\n"
            f"blocks_phase: true\n"
            f"estimated_cost_if_unresolved: phase cannot complete\n"
            f"options:\n"
            f"  - label: retry\n"
            f"    description: provide guidance and retry the phase\n"
            f"    tradeoff: more tokens spent\n"
            f"  - label: abort\n"
            f"    description: stop the run\n"
            f"    tradeoff: no deliverable\n"
            f"recommendation: retry\n"
            f"rationale: the gate errors may be addressable with guidance\n"
            f"response_needed: decision\n"
        )
        with open(path, "w") as f:
            f.write(content)
        return path

    # ------------------------------------------------------------------ #
    # estimation pass (C4)
    # ------------------------------------------------------------------ #
    def _idiom_deviations(self) -> list[str]:
        out = []
        for path in sorted(glob.glob(os.path.join(self.handoffs, "adr-*.md"))):
            adr, errs = parse_artifact(path, ADR)
            if errs:
                continue
            for d in adr.idiom_deviations:
                out.append(
                    f"[{d.api_or_pattern}] found in {d.found_in}: {d.decision} "
                    f"(reversible={d.reversible}) — {d.rationale}"
                )
        return out

    def estimation_pass(self) -> bool:
        """Run the estimation pass; return True to proceed, False to abort."""
        tb_path = os.path.join(self.handoffs, "task-breakdown.md")
        tb, errs = parse_artifact(tb_path, TaskBreakdown)
        if errs:
            self._log("Cannot run estimation pass — task-breakdown invalid.")
            return False

        while True:
            calib = budgetmod.load_calibration(self.calibration_path)
            est = budgetmod.estimate_engineering_and_devops(
                tb, calib["tokens_per_unit"]
            )
            # Persist estimate into the ledger.
            ledger = self._load_ledger()
            ledger["estimate"] = {
                "low_tokens": est.low_tokens,
                "high_tokens": est.high_tokens,
                "low_usd": est.low_usd,
                "high_usd": est.high_usd,
            }
            budgetmod.save_ledger(ledger, self.ledger_path)

            click.echo("")
            click.echo("ESTIMATION PASS (engineering + devops)")
            click.echo(f"  Tasks: sde1={est.task_counts['sde1']} "
                       f"sde2={est.task_counts['sde2']} "
                       f"sde3={est.task_counts['sde3']}")
            deviations = self._idiom_deviations()
            if deviations:
                click.echo("  Idiom deviations recorded by the architect "
                           "(review these):")
                for d in deviations:
                    click.echo(f"    - {d}")
            else:
                click.echo("  Idiom deviations: none")
            click.echo(f"  Estimated tokens: {est.low_tokens:,} – "
                       f"{est.high_tokens:,}")
            click.echo(f"  Estimated cost:   ${est.low_usd:,.2f} – "
                       f"${est.high_usd:,.2f}")

            # Cap projection.
            if ledger.get("cap_tokens") and ledger.get("usage_source") != "unavailable":
                overrun, projected, cap = budgetmod.projected_overrun(
                    ledger, est.point_tokens
                )
                if overrun:
                    click.echo(f"  ⚠ Projected total ~{projected:,} tokens exceeds "
                               f"the cap ({cap:,}).")

            choice = click.prompt(
                "  [p]roceed / [r]educe scope / [a]bort", default="p"
            ).strip().lower()[:1]

            if choice == "p":
                self._append_decision(
                    "orchestrator", "estimation",
                    "Proceed with engineering at the estimated cost?", "proceed"
                )
                return True
            if choice == "a":
                self._append_decision(
                    "orchestrator", "estimation",
                    "Proceed with engineering at the estimated cost?", "abort"
                )
                return False
            # reduce scope
            instructions = click.prompt(
                "  Describe the scope reduction", default=""
            ).strip()
            self._append_decision(
                "orchestrator", "estimation", "Scope reduction requested",
                f"reduce: {instructions}"
            )
            revise = self._base_prompt(
                "REVISION PASS. Reduce scope per this instruction and rewrite "
                f"the ADRs and task-breakdown accordingly: {instructions}"
            )
            self._invoke("architect", revise, "architect")
            gate = self._run_gate("architect")
            if not gate.passed:
                self._log(gate.report())
                # fall through to re-estimate anyway (user will see counts)
            tb, errs = parse_artifact(tb_path, TaskBreakdown)
            if errs:
                self._log("Revised task-breakdown invalid; aborting estimation.")
                return False

    # ------------------------------------------------------------------ #
    # phase driver
    # ------------------------------------------------------------------ #
    def run_phase(self, phase: str) -> PhaseOutcome:
        agent_name = PHASE_LEAD[phase]
        self._set_phase_status(phase, "active")
        started = _now_iso()

        # Initial invocation.
        result = self._invoke(agent_name, self._phase_prompt(phase), phase)

        # BLOCKED files (do not count against the retry cap).
        self._handle_blocked_files(phase, agent_name)

        retries = 0
        while True:
            gate = self._run_gate(phase)
            if gate.passed:
                self._append_run_log(
                    f"- {phase}: started {started} ended {_now_iso()} "
                    f"invocations>=1 gate=PASS"
                )
                self._set_phase_status(phase, "complete")
                if phase == "architect":
                    self._record_adr_decisions()
                return PhaseOutcome(phase, True)

            self._log(gate.report())
            if retries >= GATE_RETRY_CAP:
                # Synthesize a BLOCKED and enter the user-decision flow.
                bpath = self._synthesize_blocked(phase, agent_name, gate.report())
                decision = self._resolve_blocked(bpath)
                if decision == "abort":
                    self._append_run_log(
                        f"- {phase}: started {started} ended {_now_iso()} "
                        f"gate=FAIL (aborted by user)"
                    )
                    return PhaseOutcome(phase, False, aborted=True)
                # retry after guidance resets the counter.
                retries = 0
                reinvoke = self._base_prompt(
                    f"Your previous {phase} output failed structural "
                    f"verification and the user chose to retry with guidance: "
                    f"{decision}. Errors:\n{gate.report()}\nFix your artifacts "
                    f"and re-verify."
                )
                result = self._invoke(agent_name, reinvoke, phase)
                self._handle_blocked_files(phase, agent_name)
                continue

            retries += 1
            reinvoke = self._base_prompt(
                f"Your previous output failed structural verification. "
                f"Errors:\n{gate.report()}\nFix your artifacts and re-verify."
            )
            result = self._invoke(agent_name, reinvoke, phase)
            self._handle_blocked_files(phase, agent_name)

    def _devops_cap_check(self) -> bool:
        """Cap check at the devops boundary (C5). Returns True to continue."""
        ledger = self._load_ledger()
        cap = ledger.get("cap_tokens")
        if not cap or ledger.get("usage_source") == "unavailable":
            return True
        calib = budgetmod.load_calibration(self.calibration_path)
        remaining = budgetmod.estimate_devops_tokens(calib["tokens_per_unit"])
        overrun, projected, cap = budgetmod.projected_overrun(ledger, remaining)
        if not overrun:
            return True
        self._log("")
        self._log(f"⚠ Projected total ~{projected:,} tokens would exceed the "
                  f"cap ({cap:,}) after the devops phase.")
        proceed = click.confirm("Continue past the budget cap?", default=False)
        self._append_decision(
            "orchestrator", "budget_cap",
            "Projected total exceeds the token cap at the devops boundary",
            "continue" if proceed else "abort",
        )
        return proceed

    # ------------------------------------------------------------------ #
    # top-level run
    # ------------------------------------------------------------------ #
    def run(self) -> bool:
        # Stack living section at run start.
        stack = self.env.get("stack", "")
        if stack:
            self._set_claude_section("Stack", stack)

        # Pre-research: CTO survey-and-brief if the brief is absent.
        brief_path = os.path.join(self.handoffs, "research-brief.md")
        if not os.path.exists(brief_path):
            self._log("CTO: survey-and-brief …")
            self._invoke("cto", self._cto_prompt("survey-and-brief"), "research")
            _, errs = parse_artifact(brief_path, ResearchBrief)
            if errs:
                self._log("research-brief.md failed validation:")
                for e in errs:
                    self._log(f"  {e}")
                return False

        for phase in PHASE_ORDER:
            # Resume: skip a phase whose primary artifact already exists (B5).
            if self._phase_complete(phase):
                self._log(f"Phase {phase} already complete — skipping.")
                if phase == "architect":
                    self._record_adr_decisions()
                continue

            # The estimation pass gates the start of engineering (C4).
            if phase == "engineering":
                if not self.estimation_pass():
                    self._log("Run aborted at the estimation pass.")
                    return False

            # Cap check at the devops phase boundary (C5).
            if phase == "devops":
                if not self._devops_cap_check():
                    self._log("Run aborted at the devops budget checkpoint.")
                    return False

            # CTO deployment-brief before devops, if not yet written.
            if phase == "devops" and not os.path.exists(
                os.path.join(self.handoffs, "deployment-brief.md")
            ):
                self._log("CTO: deployment-brief …")
                self._invoke("cto", self._cto_prompt("deployment-brief"), "devops")

            self._log("")
            self._log(f"=== PHASE: {phase} ===")
            outcome = self.run_phase(phase)
            if not outcome.passed:
                self._log(f"Phase {phase} did not pass. Stopping.")
                return False

        # Calibration flywheel: record the run's actual vs estimated.
        self._finalize_calibration()
        self._log("")
        self._log("RUN COMPLETE — all phases passed their gates.")
        return True

    def _finalize_calibration(self) -> None:
        ledger = self._load_ledger()
        if ledger.get("usage_source") == "unavailable":
            return
        est = ledger.get("estimate", {})
        low, high = est.get("low_tokens"), est.get("high_tokens")
        if not low or not high:
            return
        point_units = 0.0
        tb_path = os.path.join(self.handoffs, "task-breakdown.md")
        tb, errs = parse_artifact(tb_path, TaskBreakdown)
        if errs:
            return
        calib = budgetmod.load_calibration(self.calibration_path)
        e = budgetmod.estimate_engineering_and_devops(tb, calib["tokens_per_unit"])
        actual = budgetmod.total_tokens(ledger)
        run_id = os.path.basename(os.path.realpath(self.run_dir))
        budgetmod.update_calibration(calib, run_id, e.total_units, actual)
        budgetmod.save_calibration(calib, self.calibration_path)
        # Estimation-accuracy log.
        point = (low + high) / 2
        err_pct = round((actual - point) / point * 100, 1) if point else 0
        note = "" if ledger["usage_source"] == "measured" else " (partial usage)"
        os.makedirs(os.path.join(self.project_root, ".agentorg", "logs"), exist_ok=True)
        with open(os.path.join(self.project_root, ".agentorg", "logs",
                               "estimation-accuracy.log"), "a") as f:
            f.write(f"{run_id}, est_low={low}, est_high={high}, actual={actual}, "
                    f"error_pct={err_pct}{note}\n")


def run_orchestrator(project_root: str = ".", run_dir: str | None = None,
                     claude_bin: str | None = None) -> bool:
    return Orchestrator(project_root, run_dir, claude_bin).run()

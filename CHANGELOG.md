# Changelog

## 0.3.0 — Orchestrator inversion

The major architectural revision: **Python becomes the orchestrator; the LLM
stops being the process supervisor.** Phase sequencing, gate validation, budget
accounting, retry limits, escalation routing, and liveness are now deterministic
code. LLM agents are invoked headlessly per phase and do only judgment work.

### Added
- **Python orchestrator** (`orchestrator.py`) — owns the run: per-phase headless
  invocation, measured budget fold-in, BLOCKED detection/resolution, a 2-retry
  gate cap, the estimation pass, and CLAUDE.md living-section maintenance.
- **Invocation adapter** (`invoke.py`) — one `invoke_agent()` interface over the
  headless CLI (`claude -p --agent --output-format json --permission-mode
  acceptEdits`), extracting measured usage.
- **Mechanical gates** (`gates.py`, `agentorg gate <phase>`) — deterministic
  pass/fail with exit codes; engineering/devops gates independently re-run the
  build, test, and verification commands.
- **Artifact models + parser** (`artifacts.py`) — pydantic v2 models for all 11
  artifact types with a section-YAML parser returning structured errors.
- **Real budget governor** (`budget.py`, `pricing.py`) — ledger v2 (measured
  only), calibration flywheel, pure-Python estimation pass with a dollar range.
- **Enforcement** — `settings.json` deny rules + a PreToolUse guard hook
  (`hooks/guard.py`); `agentorg audit` reports per-agent write-boundary
  violations.
- **Non-technical UX** — objective wizard in `agentorg start`, `agentorg status`
  (zero LLM calls), dollar-denominated estimation, plain-language BLOCKED
  rendering.
- **New commands**: `gate`, `status`, `audit`.
- `pydantic>=2` dependency; `IMPLEMENTATION_NOTES.md` (Phase-0 verification).

### Changed
- `agentorg run`/`start` launch the orchestrator directly (no `claude --agent
  cto` handoff). `resume` re-enters the orchestrator loop (semantic, no step
  numbers).
- CTO decomposed to a **judgment-only agent** — two steps (survey-and-brief,
  deployment-brief); no lifecycle supervision, delegation, or budget management.
- Reviewer tiering: `reviewer` is now Sonnet (SDE1/SDE2 work); new
  `reviewer-senior` (Opus) reviews SDE3 work and does one integration review per
  component.
- Research findings live in a dedicated `findings/` directory.
- Escalation is now "write a BLOCKED file and stop"; the orchestrator surfaces it
  to the user. Retry limits are orchestrator-enforced.
- Schemas: added `build_command`, `test_command`, `verification_command`,
  `unanswered_rationale`, `idiom_deviations`, `codebase_summary`; kept in sync
  with the models via `tests/test_schema_docs_sync.py`.
- Documentation distinguishes **enforced** (deny rules + hook) from **audited**
  (per-agent boundaries).

### Removed
- All token fields from artifacts (`tokens_used`, `tokens_remaining`,
  `token_budget`) and the `## Budget Consumed` / `## Budget Allocation` sections.
- The experimental `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` flag — the design has
  **zero dependency on experimental Claude Code features**.
- Dead code: `_count_sentences`; all dangling `spec/…` references.

### Fixed (the six structural faults)
1. **Prompt-level "gates"** → deterministic gate code with exit codes that
   re-run build/test/verification commands (no self-attestation trusted).
2. **findings/ vs handoffs/ contradiction** → dedicated `findings/` directory,
   cleared correctly on research restart.
3. **`resume` step arithmetic** (`index * 3 + 2`) → deleted; artifact-based,
   semantic resume.
4. **Fabricated token ledger** → measured-only ledger; agents never report
   tokens; graceful degradation when measurement is unavailable.
5. **Path/repo incoherence** → single git-root resolution in `run()`,
   `{{CODE_ROOT}}` substitution (no hardcoded `src/`), reviewer worktree
   visibility, explicit sequential merge policy, correct `.gitignore` wildcard.
6. **Judgment gap** (custom code over existing idioms) → architect
   `idiom_deviations` rule, surfaced to the user at the estimation pass; gate
   re-verification independent of the report.

Pre-merge fixes:
- Venv activation prefix now uses POSIX dot-sourcing (`. <venv>/bin/activate`)
  instead of the bashism `source`, so gate re-runs (which execute via
  `/bin/sh`, i.e. dash on Debian/Ubuntu) no longer fail with exit 127 when the
  venv fallback is active.
- Cap enforcement is now also applied at the devops phase boundary, not only at
  the estimation pass.

## 0.2.0 — Feature release

### Added
- `agentorg resume` — resume interrupted runs from where they stopped
  - Detects completed phases by scanning handoff artifacts
  - `--from` flag to restart from a specific phase
  - Warns if objective.md changed mid-run
- `agentorg start` — full automated flow: init, wait for objective, run, launch CTO
- `agentorg doctor` — prerequisite and environment checker
- `start.sh` — one-command launcher script
- Existing codebase support: codebase survey, constitutional rules,
  read-before-write enforcement, existing test preservation
- `## Code Root` field in objective.md for specifying code location
- Stack-aware environment isolation (conda/venv for Python, native for others)
- Runtime prerequisite checks with version validation
- Graphify code knowledge graph integration (optional)
- KDense scientific-agent-skills integration (optional)
- Caveman token reduction support with BLOCKED file exemption (optional)
- SWE-bench evaluation against django__django-16631 (0/19 pass rate task)

### Changed
- Template renamed to `objective.template.md` (schema reference only)
- Goal validation: removed 5-sentence limit, kept paragraph format check
- Agent prompts: added Agent tool to CTO and all leads for subagent spawning
- Agent prompts: added existing codebase principles to SDE, Architect, Reviewer
- Agent prompts: CTO research-brief requires internal API discovery questions
- SDE agents: new principle to search for existing APIs before custom logic
- Reviewer checklist: existing internal API usage check
- Environment scan: code-root-aware stack and git detection
- CLI handoff message: prints exact working claude command

### Fixed
- Claude CLI invocation: use positional arg, not --prompt flag
- Version regex: word boundary prevents "Django" matching "go"
- Scaffold: no src/ creation for existing codebases
- Agent spec references: spec/ paths replaced with .agentorg/schemas/

## 0.1.0 — Initial release

First public release of agentorg.

### Included
- CTO orchestrator
- Research org: Research Lead, Researcher, PM
- Architect
- Engineering org: Engineering Lead, SDE1, SDE2, SDE3, Reviewer
- DevOps org: DevOps Lead, CI Agent, Deploy Agent
- Full escalation protocol
- Budget governor with estimation pass
- Init flow with objective.md validation and env scan
- CLI: agentorg init, agentorg run, agentorg version

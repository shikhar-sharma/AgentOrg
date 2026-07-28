# agentorg

## Description

agentorg is a structured multi-agent system for building production-grade software on real codebases, not just greenfield demos. Instead of loosely coordinated “bags of agents,” it enforces a strict lifecycle — Research, Architecture, Engineering, DevOps — where every phase produces schema-validated artifacts that must pass **deterministic verification gates** before progressing.

In **v0.3.0 the orchestrator is Python, not an LLM.** Phase sequencing, gate validation, budget accounting, retry limits, escalation routing, and liveness are all code with exit codes. LLM agents are invoked headlessly per phase and do only judgment work. Gates are real programs (they even re-run your build and test commands independently), the budget ledger contains only measured token counts, and the system needs **zero experimental Claude Code features**.

Drop in an objective. Run one command. Get working software.

## Quick start

```bash
pip install agentorg

cd your-project
agentorg start
```

That's it. `agentorg start` will:
1. Create `objective.template.md` (schema reference) and project config
2. Offer a **plain-language wizard** to draft `objective.md` for you, or wait for you to drop one in
3. Validate, scan your environment, check prerequisites
4. Scaffold the run and launch the **Python orchestrator**, which drives the whole lifecycle autonomously (you're only prompted for the estimation checkpoint and any blockers)

### Creating objective.md

`objective.md` is the only file you write. Use `objective.template.md` as the
schema reference. You can create it however you want:

- Write it manually
- Paste your existing PRD into ChatGPT/Claude and ask it to convert
- Use any AI tool with the template as a schema guide

Required sections: **Goal**, **Constraints**, **Out of Scope**.
Optional: **Success Criteria**, **Code Root**, **Budget Cap**, **Notes**.

```markdown
## Goal
Build a REST API that serves weather data from a PostgreSQL database.

## Constraints
- Python 3.11 only
- Must use existing PostgreSQL database

## Out of Scope
- No frontend
- No production deployment

## Code Root
backend/

## Budget Cap
100000
```

Drop `objective.md` into your project directory and `agentorg start` picks it up.

## Works with existing codebases

agentorg isn't limited to greenfield projects. Point it at an existing codebase
and it will read, understand, and build on top of it:

1. Clone your repo into the project directory
2. Set `## Code Root` in objective.md to the repo folder (e.g. `myapp/`)
3. Run `agentorg start`

The system surveys the existing architecture, follows existing patterns, and
runs existing tests after every change to ensure nothing breaks.

If [Graphify](https://github.com/safishamsi/graphify) is installed, the CTO's
survey-and-brief step builds a code knowledge graph before research starts,
giving every downstream agent a structural map of the codebase.

## How it works

The **Python orchestrator** sits at the top. For each phase it builds a prompt,
invokes that phase's lead agent **headlessly** (`claude -p --agent <lead>
--output-format json`), folds the measured token usage into the budget ledger,
then runs a **deterministic gate**. A phase advances only when its gate exits 0.

```
You create objective.md  (or use the wizard)
         │
agentorg run  →  Python ORCHESTRATOR  (sequences phases, runs gates,
         │                             measures budget, routes blockers)
         │
         ├─ CTO (judgment step) ──────────── writes research-brief.md
         │
         ├─ Research Lead  ─ headless ─▶  findings + PRDs + manifest
         │        └─ spawns Researcher / PM subagents in its own session
         │   gate research  ✅
         │
         ├─ Architect      ─ headless ─▶  ADRs + task-breakdown
         │   gate architect  ✅   →  ESTIMATION PASS ($ range, your OK)
         │
         ├─ Engineering Lead ─ headless ─▶  code + reviews + completion report
         │        └─ spawns SDE / reviewer subagents in its own session
         │   gate engineering  ✅  (re-runs your build_command & test_command)
         │
         ├─ CTO (judgment step) ──────────── writes deployment-brief.md
         │
         └─ DevOps Lead    ─ headless ─▶  CI + deploy + deployment report
             gate devops  ✅  (re-runs each verification_command)
         │
Working software
```

The leads still spawn their own subagents via the built-in agent mechanism —
that part runs *inside* each lead's headless session, with no experimental flag.

## The org chart

```
Python orchestrator  (deterministic — not an LLM)
├── CTO (Opus)  — two judgment steps only: research-brief, deployment-brief
├── Research Lead (Opus)     ── headless top-level session
│   ├── Researcher subagents (Sonnet)
│   └── PM subagent (Sonnet)
├── Architect (Opus)         ── headless top-level session
├── Engineering Lead (Opus)  ── headless top-level session
│   ├── SDE1 subagents (Sonnet) — simple tasks
│   ├── SDE2 subagents (Sonnet) — moderate tasks
│   ├── SDE3 subagents (Opus)   — complex tasks
│   ├── Reviewer (Sonnet)        — reviews SDE1/SDE2 work
│   └── Reviewer-senior (Opus)   — reviews SDE3 work + component integration
└── DevOps Lead (Opus)       ── headless top-level session
    ├── CI subagent (Sonnet)
    └── Deploy subagent (Sonnet)
```

## CLI commands

```
agentorg start     Full flow: init, wizard-or-wait for objective, run
agentorg init      Create template, config, .gitignore, hooks
agentorg run       Validate + scaffold + launch the orchestrator
agentorg resume    Resume a previous run from where it stopped
agentorg gate P    Run a phase gate standalone (research|architect|engineering|devops)
agentorg status    Show the latest run's phase/blocker/budget status (no LLM calls)
agentorg audit     Report per-agent write-boundary violations for the latest run
agentorg doctor    Check all prerequisites
agentorg version   Print version
```

`agentorg run` **is** the run — it launches the orchestrator itself. There is no
separate `claude --agent cto` command to run in v0.3.0.

### Gates

Each gate is deterministic code with an exit code, callable standalone:

```bash
agentorg gate engineering    # parses the completion report, cross-checks task
                             # coverage, then re-runs build_command & test_command
                             # from a clean checkout and requires exit 0 from each
```

Gates never trust an agent's self-attestation. The engineering gate re-runs your
build and tests; the devops gate re-runs each success criterion's
`verification_command`; if a report claims a passing build but the re-run fails,
the gate names the discrepancy.

### Status and audit

```bash
agentorg status   # ✓/▶/• per phase, unresolved blockers, tokens + dollars spent
                  # (measured), calibration state — safe to run in a second terminal
agentorg audit    # every write the guard hook logged, checked against each
                  # agent's declared write_paths
```

## Budget: measured, calibrated, dollar-denominated

The budget ledger contains **only measured numbers** — no LLM ever writes a
token count. After every headless invocation the orchestrator folds the CLI's
reported usage (including subagent consumption) into
`budget-ledger.json`.

- **Estimation pass.** After the architect gate, the orchestrator computes an
  estimate purely from the parsed task-breakdown (invocation counts × effort
  units × calibrated tokens-per-unit), converts it to a **dollar range** via
  `agentorg/pricing.py`, surfaces any architect `idiom_deviations` for your
  review, and asks: proceed / reduce scope / abort.
- **Calibration flywheel.** Each completed run records estimated-vs-actual and
  recomputes tokens-per-unit as the median of observed runs, so estimates get
  better over time.
- **Graceful degradation.** If token usage can't be measured on your Claude Code
  version, the ledger says so plainly and cap enforcement is disabled — the
  system never fabricates numbers to fill the gap.

Set a rough budget in dollars in the wizard, or an integer token cap via
`## Budget Cap` in objective.md. Caps are checked at each phase boundary.

## Constitution: enforced vs audited

Be precise about what is guaranteed:

- **Enforced** (deterministic): global write invariants — no agent may write
  `objective.md`, `CLAUDE.md`, the schemas, the ledger, decisions, calibration,
  config, or init-context. These are blocked by `settings.json` deny rules **and**
  a PreToolUse guard hook.
- **Audited** (reported, not blocked): per-agent `write_paths` boundaries. The
  guard hook logs every allowed write with the acting agent's identity;
  `agentorg audit` reports any write that fell outside an agent's declared
  boundary.

The docs never claim enforcement where there is only audit.

## Resuming a run

If a run is interrupted — user cancellation, error, or you need to fix your
objective — resume from where it stopped:

```bash
agentorg resume                        # resume latest run
agentorg resume 20260413T120520        # resume a specific run
agentorg resume --from architect       # restart from a specific phase
```

The system detects which phases completed by checking for handoff artifacts.
If `objective.md` was modified after the run started, it warns you and
re-validates before continuing.

The `--from` flag discards artifacts from that phase forward and restarts
from there. Useful when Research was fine but Architecture needs a redo.

## Prerequisites

- Python 3.10+
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) installed and authenticated
- `ANTHROPIC_API_KEY` set (for success criteria auto-generation)

Run `agentorg doctor` to check everything:

```
$ agentorg doctor

agentorg v0.1.0

Checking prerequisites...

  ok  Python 3.12.7
  ok  Claude Code CLI
  ok  ANTHROPIC_API_KEY set
  ok  anthropic SDK installed
  ok  conda available
  ok  git available
  ok  graphify available
  ok  scientific-agent-skills installed
```

### Optional tools

These are not required but significantly improve results:

- **[Graphify](https://github.com/safishamsi/graphify)** — builds a knowledge graph
  of your codebase so agents understand module relationships, god nodes, and
  cross-cutting connections without reading every file. Especially valuable for
  large existing codebases (500+ files). Install: `pip install graphifyy && graphify install`

- **[Scientific Agent Skills](https://github.com/K-Dense-AI/scientific-agent-skills)** —
  135 pre-built skills giving Research agents structured access to 78+ scientific
  databases (PubChem, ChEMBL, UniProt, etc.) and 70+ optimized Python packages
  (RDKit, Scanpy, BioPython, etc.). Install: `npx skills add K-Dense-AI/scientific-agent-skills`

- **[Caveman](https://github.com/JuliusBrussee/caveman)** — reduces agent output
  tokens by ~55-60% per run by making agent reasoning terse while preserving all
  technical content, code, and structured artifacts. Cuts a $20 run to ~$8-9.
  BLOCKED escalation files are automatically exempted to preserve full context
  for user decisions. Install: `curl -fsSL https://raw.githubusercontent.com/JuliusBrussee/caveman/main/install.sh | bash`

## Environment isolation

- **Python projects**: agentorg creates an isolated conda env (or venv fallback)
  automatically. All agent commands run inside it.
- **Java/Node/Go/Rust projects**: native build tools are used directly.
  agentorg detects the stack and skips Python env creation.

## Runtime prerequisite checks

Before engineering starts, agentorg verifies that the required runtimes and
build tools are installed. A Java project without `java` or `mvn` on PATH
will halt immediately with install instructions — not fail 30 minutes into
the engineering phase.

## For developers

All agent definitions are in `.claude/agents/` after a run.
You can inspect and modify them.

Run `agentorg init` to see the full template schema in `objective.template.md`.

## Roadmap

- `agentorg inspect` -- browse prior run artifacts
- Fast-track mode for small tasks (compressed phases, not skipped)
- Parallel orgs for multi-repo objectives
- Formal complexity rubric
- Architect subagents for large PRD sets

## License

MIT

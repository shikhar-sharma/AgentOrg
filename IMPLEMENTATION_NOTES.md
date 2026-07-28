# agentorg v0.3.0 — Implementation Notes

This document records the Phase-0 environment verification (V1–V8, plus the C2
subagent-usage check) performed on this machine before implementation, and any
deviations from the build spec.

## Environment verified against

- **Claude Code CLI:** `2.1.220`
- **Platform:** macOS (darwin 25.5.0)
- **Date of verification:** 2026-07-28
- Verification method: `claude --help`, live headless experiments in a scratch
  directory (named agents in `.claude/agents/`, a PreToolUse hook logging its
  stdin payload), and current official docs.

## Phase-0 verification table

| # | Capability | Status | Mechanism used | Fallback triggered |
|---|------------|--------|----------------|--------------------|
| V1 | Headless invocation + structured usage | ✅ works | `claude -p "<prompt>" --output-format json`. Result JSON carries `result` (text), `total_cost_usd`, `usage.{input_tokens,output_tokens,cache_creation_input_tokens,cache_read_input_tokens}`, and per-model `modelUsage.{id}.{inputTokens,outputTokens,cacheReadInputTokens,cacheCreationInputTokens,costUSD,canonicalModel}`, plus `num_turns`, `duration_ms`, `is_error`, `subtype`. Cache tokens reported separately. | No |
| V2 | Named-agent selection headless | ✅ works | `--agent <name>` selects an agent from `.claude/agents/`. Confirmed a `lead` agent ran. | No |
| V3 | Subagent spawning from headless top-level session | ✅ works | A headless top-level `lead` (with `Task` in frontmatter `tools`) spawned the `helper` subagent via the built-in Task mechanism, discovered from `.claude/agents/`. **No experimental flag set.** | No — CLI backend used; SDK fallback NOT needed |
| V4 | Permissions headless (read/write/Bash, no prompts) | ✅ works | `--permission-mode acceptEdits` permits Write/Edit and Bash without prompts in `-p` mode. We additionally pass `--allowedTools` derived from each agent's frontmatter `tools:` (least privilege). Writes **outside** the project directory are denied by default (observed). | No (no blanket `--dangerously-skip-permissions`) |
| V5 | PreToolUse hook + agent identity in payload | ✅ works, **per-agent** | Payload delivered on stdin includes: `hook_event_name`, `tool_name`, `tool_input`, `session_id`, `cwd`, `transcript_path`, `permission_mode`, `agent_type`, and (for subagents) `agent_id`. **`agent_type` carries the agent's `.claude/agents/` name for BOTH top-level and subagent writes** → audit is per-agent (preferred), not per-phase. Deny via exit 0 + `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"..."}}`. | No (per-phase fallback NOT needed) |
| V6 | Honored frontmatter fields | ✅ works | `name`, `description`, `tools`, `model` are honored. `model:` aliases resolve: `haiku`→`claude-haiku-4-5`, `sonnet`→`claude-sonnet-5`, `opus`→`claude-opus-4-8` (from `modelUsage.canonicalModel`). Extra keys (`tier`, `custom_field`, etc.) are ignored by the runtime — they are agentorg-internal metadata parsed by agentorg's own code. | No |
| V7 | Model pricing | ✅ recorded | Fetched from official pricing docs; stored in `agentorg/pricing.py` with `PRICING_AS_OF`. See table below. | No |
| V8 | `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` | ✅ not needed | Subagent spawning (V3) works without it. Flag removed from `templates/settings.json`. | No |
| C2 | Subagent usage included in top-level report | ✅ included (full) | With `lead`=sonnet delegating to `helper`=haiku, the top-level `--output-format json` `modelUsage` reported **both** `claude-sonnet-5` and `claude-haiku-4-5`. Therefore `usage_source: "measured"` (full), not `measured_partial`. | No |

## Pricing recorded (V7), USD per million tokens, first-party standard

| Model (alias) | canonicalModel | Input | Output | 5m cache write | 1h cache write | Cache read |
|---|---|---|---|---|---|---|
| opus | claude-opus-4-8 | $5 | $25 | $6.25 | $10 | $0.50 |
| sonnet | claude-sonnet-5 | $3 | $15 | $3.75 | $6 | $0.30 |
| haiku | claude-haiku-4-5 | $1 | $5 | $1.25 | $2 | $0.10 |

Notes: Sonnet 5 has introductory pricing of $2/$10 (in/out) through 2026-08-31;
we record the **standard** $3/$15 in `pricing.py` so budget estimates do not
silently rise when the introductory window closes. Recorded `PRICING_AS_OF =
"2026-07-28"`. All dollar figures in the product derive from `pricing.py`.

## Design consequences of the findings

- **Invocation adapter (Workstream B2):** single CLI backend
  (`claude -p ... --output-format json --agent <name> --permission-mode acceptEdits
  --allowedTools <from frontmatter>`). The SDK backend interface is defined but
  not required on this version.
- **Budget measurement (Workstream C):** `usage_source: "measured"` — subagent
  tokens are captured. `measured_partial` and `unavailable` remain implemented
  for other CLI versions / degradation.
- **Audit (Workstream E):** per-agent audit is used (`agent_type` in the hook
  payload). The guard hook is the authoritative enforcement layer (fully
  deterministic Python path-matching); settings.json `permissions.deny` rules
  are defense-in-depth.

## Deviations from the build spec

No spec mechanism proved impossible — every Phase-0 fallback was checked and
none was triggered. The design is implemented as specified. Two minor,
non-behavioural notes:

- **Commit grouping.** Agent-prompt *prose* edits that Workstreams D3/D4 touch
  (the `src/`→`{{CODE_ROOT}}` replacement, reviewer `.worktrees/` visibility,
  worktree/merge policy wording) were made together with the other agent-file
  edits in the Workstream F commit, so each agent `.md` is rewritten once rather
  than twice. The Python plumbing for D3 (`_copy_agents` substitution) shipped in
  the D commit as specified. Net content matches the spec.
- **Enforcement layering (E1/E2).** Both layers are implemented as specified.
  In practice the **PreToolUse guard hook is the authoritative enforcement**
  because its path-matching is deterministic Python we control; the
  `settings.json` `permissions.deny` rules are the defense-in-depth first layer.
  This matches the spec's "defense in depth" framing for E2 and the
  enforced-vs-audited language for E3.

## Final self-verification (v0.3.0)

All nine checklist items pass: `pytest` (147 green); `agentorg doctor` clean;
fresh-directory smoke test with the fake-claude stub (init → valid objective →
`agentorg run` completes all four phases → `agentorg status` shows complete →
`agentorg resume` reports nothing to resume → `agentorg gate engineering`
passes standalone); interrupt-and-resume (abort at the estimation pass, then
`agentorg resume` continues semantically from engineering); no literal `src/` in
`agentorg/agents/`; no dangling `spec/` references; no token fields in
schemas/agents; `git check-ignore` behaviour correct.

# Escalation Protocol — Constitution Reference

This document is the authoritative source for escalation rules in v0.3.0. All
agents must follow these rules without exception.

## Escalation Chain

    SDE subagents          → Engineering Lead   (intra-session)
    Reviewer subagents     → Engineering Lead   (intra-session)
    Research subagents     → Research Lead       (intra-session)
    PM subagent            → Research Lead       (intra-session)
    DevOps subagents       → DevOps Lead         (intra-session)
    Engineering Lead       → orchestrator → USER
    Research Lead          → orchestrator → USER
    Architect              → orchestrator → USER
    DevOps Lead            → orchestrator → USER
    CTO                    → orchestrator → USER

A worker escalates to its lead within the same session, as before. A lead no
longer escalates "to the CTO" as a conversational act. Instead a lead (or the
architect, or the CTO) that cannot proceed **writes a BLOCKED file to
`.agentorg/runs/latest/blocked/` following the blocked schema, then stops.** The
orchestrator detects the file, surfaces it to the user, records the decision in
`decisions.md`, and re-invokes the phase with the resolution.

## Hard Rules

- No agent fails silently — every unresolved blocker produces a BLOCKED file.
- Escalation is a written artifact, not a conversation: write the BLOCKED file
  and stop.
- Retry limits are enforced by the **orchestrator** (2 gate-failure retries per
  phase), not by the agents. The frontmatter `retry_limit` is documentation.
- The orchestrator prints prior `decisions.md` entries before every user
  prompt, so the same question is never asked twice.
- Reviewer produces its report and stops (it does not retry).
- Rollback is never a silent DevOps decision.
- DevOps never patches application code.
- No agent hands off with an unresolved blocker.

## BLOCKED File Location

`.agentorg/runs/latest/blocked/blocked-[agent-name]-[timestamp].md`

Resolved blocked files are moved to `.agentorg/runs/latest/blocked/resolved/` by
the orchestrator. The blocked schema is in `.agentorg/schemas/blocked.md` and is
validated by the `Blocked` pydantic model.

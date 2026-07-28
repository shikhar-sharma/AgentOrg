# deployment-brief.md — Schema

## Deployment Context
goal_summary: string

## Codebase Handoff
branch: string
last_commit: string
test_coverage: string
build_status: enum[passing]

## Deployment Target
environment: string
infrastructure: string[]

## Success Criteria
# verification_command is re-executed by the orchestrator at the devops gate
# when non-null (exit 0 required). Criteria without a command are accepted on
# report evidence but flagged as unverified.
criteria:
  - criterion: string
    verification_method: string
    verification_command: string | null

## Rollback Condition
rollback_triggers: string[]

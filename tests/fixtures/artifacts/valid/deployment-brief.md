# deployment-brief.md

## Deployment Context
goal_summary: ship the auth service

## Codebase Handoff
branch: engineering
last_commit: abc123
test_coverage: 90%
build_status: passing

## Deployment Target
environment: production
infrastructure:
  - app server

## Success Criteria
criteria:
  - criterion: health endpoint returns 200
    verification_method: curl the endpoint
    verification_command: "true"

## Rollback Condition
rollback_triggers:
  - error rate exceeds 5%

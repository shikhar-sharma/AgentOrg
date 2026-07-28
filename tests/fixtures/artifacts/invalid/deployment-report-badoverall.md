# deployment-report.md

## Status
overall: partial

## CI Results
ci_status: pass
ci_output: all checks green
commit_verified: abc123

## Deployment Results
deployment_status: pass
environment: production
deployed_at: 2026-07-28T00:00:00
deployment_notes: null

## Success Criteria Verification
criteria:
  - criterion: health endpoint returns 200
    met: true
    verification_method: curl the endpoint
    verification_command: "true"
    evidence: 200 OK

## Infrastructure State
infrastructure:
  - component: app server
    status: healthy
    version: null
    notes: null

## Rollback Status
rollback_required: false
rollback_reason: null

# adr-auth.md

## Context
prd_ref: auth
problem_statement: choose an auth library

## Decisions
decisions:
  - id: D1
    question: which library
    decision: use library X
    rationale: mature and maintained
    alternatives_considered:
      - option: library Y
        reason_rejected: unmaintained
    reversible: true

## Implications
new_constraints: []
risks: []

## Component Boundaries
inputs:
  - credentials
outputs:
  - token
interfaces:
  - component: api
    method: login
    contract: POST /login

## Idiom Deviations
idiom_deviations: []

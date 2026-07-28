# adr-[id].md — Schema

## Context
prd_ref: string
problem_statement: string

## Decisions
decisions:
  - id: string
    question: string
    decision: string
    rationale: string
    alternatives_considered:
      - option: string
        reason_rejected: string
    reversible: bool

## Implications
new_constraints: string[]
risks: string[]

## Component Boundaries
inputs: string[]
outputs: string[]
interfaces:
  - component: string
    method: string
    contract: string

## Idiom Deviations
# When research findings identify an existing framework or internal API
# purpose-built for an operation in scope, using it is the default. Declining
# it is permitted only as an explicit, recorded decision here. May be an empty
# list [], but the field must be present.
idiom_deviations:
  - api_or_pattern: string
    found_in: string
    decision: string
    rationale: string
    reversible: bool

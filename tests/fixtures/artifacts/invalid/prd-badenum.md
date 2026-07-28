# prd-auth.md

## Component
name: auth
scope: authentication

## Problem Statement
what_we_are_solving: users cannot log in
why_it_matters: security and access control

## Findings
background: OAuth is the standard
data_requirements:
  - users table
external_dependencies: []
known_constraints: []

## Functional Requirements
requirements:
  - id: FR1
    description: login returns a token
    priority: critical

## Non-Functional Requirements
performance: null
scalability: null
reliability: null
security: null

## Open Questions
questions: []

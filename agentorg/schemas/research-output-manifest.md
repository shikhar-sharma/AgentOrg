# research-output-manifest.md — Schema

## Summary
brief: string
primary_questions_answered: string[]
primary_questions_unanswered: string[]
secondary_questions_answered: string[]
open_risks: string[]

## PRD Index
prds:
  - id: string
    title: string
    file: string
    component: string

## Unanswered Rationale
# Map of unanswered primary question -> rationale for leaving it unanswered.
# Required (may be an empty map {}). Every primary_questions_unanswered entry
# must have a rationale here, or the research gate fails.
unanswered_rationale: {question: string}

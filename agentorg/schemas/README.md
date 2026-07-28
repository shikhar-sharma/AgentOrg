# Schemas

This directory holds one reference file per handoff artifact type. Each file
documents the artifact's sections and fields for agents to consult directly.

## Canonical format

Every handoff artifact is a markdown file where each `## Section` heading's
body is **valid YAML**. Prose is allowed only inside YAML string values. A
parser (`agentorg/artifacts.py`) splits on `## `, runs `yaml.safe_load` on each
section body, merges the sections, and validates the result against a
pydantic v2 model. (The `blocked` artifact is a single flat YAML document with
no `## ` sections — the parser handles that too.)

These reference files are the human-readable half of that contract. The
machine-readable half lives in `agentorg/artifacts.py`. A test
(`tests/test_schema_docs_sync.py`) asserts the two never drift: every field in
each pydantic model appears in the corresponding `*.md` file here, and vice
versa.

## Validation and gates

Artifacts are mechanically validated by `agentorg gate <phase>`
(`agentorg/gates.py`), which parses each artifact, runs cross-checks (reference
resolution, counts, dependency cycles, requirement coverage), and — for the
engineering and devops phases — independently re-runs the build/test and
verification commands declared in the reports. Gates are deterministic code
with exit codes, not instructions to a model.

## Note on budgets

Artifacts contain **no** token counts. Budget accounting is owned entirely by
the orchestrator (`budget-ledger.json`, measured usage); no agent reads or
writes token numbers. Earlier schema versions had `## Budget Consumed` /
`## Budget Allocation` sections — these were removed in v0.3.0.

"""Pydantic models and a parser for agentorg handoff artifacts.

The canonical artifact format (Workstream A1): a markdown file where each
``## Section`` heading's body is valid YAML. ``parse_artifact`` splits on
``^## `` (the same technique as ``validator._parse_sections``), runs
``yaml.safe_load`` on each section body, merges the section dicts into a single
flat mapping, and validates it against a pydantic model. Prose is allowed only
inside YAML string values.

A few artifacts (notably ``blocked``) are a single flat YAML document with no
``## `` sections; the parser handles that case by loading the whole body.

Errors are returned as a structured list — ``ArtifactError(section, field,
message)`` — because they are fed back to agents verbatim on a gate-failure
retry and must be human-readable.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Type

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError


def _coerce_yaml(value):
    """Normalise YAML-loaded values for validation.

    YAML's safe_load turns unquoted ISO timestamps into ``date``/``datetime``
    objects. Artifact string fields expect strings, and agents will not always
    quote timestamps, so we coerce date/datetime back to ISO strings
    (recursively through lists and dicts). Nothing else is altered.
    """
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if isinstance(value, list):
        return [_coerce_yaml(v) for v in value]
    if isinstance(value, dict):
        return {k: _coerce_yaml(v) for k, v in value.items()}
    return value


# --------------------------------------------------------------------------- #
# Structured error type
# --------------------------------------------------------------------------- #
@dataclass
class ArtifactError:
    """A single human-readable validation error."""

    section: str
    field: Optional[str]
    message: str

    def __str__(self) -> str:  # pragma: no cover - formatting only
        loc = f"[{self.section}]"
        if self.field:
            loc += f" field '{self.field}'"
        return f"{loc}: {self.message}"


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #
class Confidence(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class SourceType(str, Enum):
    primary = "primary"
    secondary = "secondary"


class Priority(str, Enum):
    must = "must"
    should = "should"
    could = "could"


class Impact(str, Enum):
    high = "high"
    low = "low"


class Complexity(str, Enum):
    simple = "simple"
    moderate = "moderate"
    complex = "complex"


class Severity(str, Enum):
    critical = "critical"
    major = "major"
    minor = "minor"


class ReviewStatus(str, Enum):
    passed = "pass"
    failed = "fail"


class TaskStatus(str, Enum):
    complete = "complete"
    skipped = "skipped"
    added = "added"


class Tier(str, Enum):
    sde1 = "sde1"
    sde2 = "sde2"
    sde3 = "sde3"


class PassOnly(str, Enum):
    passing = "passing"


class OverallPass(str, Enum):
    passed = "pass"


class PassFail(str, Enum):
    passed = "pass"
    failed = "fail"


class InfraStatus(str, Enum):
    healthy = "healthy"
    degraded = "degraded"
    missing = "missing"


class BlockedType(str, Enum):
    ambiguity = "ambiguity"
    missing_input = "missing_input"
    technical_failure = "technical_failure"
    budget_exceeded = "budget_exceeded"
    repeated_failure = "repeated_failure"
    external_dependency = "external_dependency"
    constraint_violation = "constraint_violation"


class ResponseNeeded(str, Enum):
    decision = "decision"
    information = "information"
    confirmation = "confirmation"


# --------------------------------------------------------------------------- #
# Base model — forbid unknown fields so schema drift surfaces as an error
# --------------------------------------------------------------------------- #
class _Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Nested models
# --------------------------------------------------------------------------- #
class Source(_Artifact):
    title: str
    url: Optional[str] = None
    type: SourceType
    notes: Optional[str] = None


class Requirement(_Artifact):
    id: str
    description: str
    priority: Priority


class OpenQuestion(_Artifact):
    question: str
    impact: Impact
    recommendation: str


class PRDIndexEntry(_Artifact):
    id: str
    title: str
    file: str
    component: str


class AlternativeConsidered(_Artifact):
    option: str
    reason_rejected: str


class Decision(_Artifact):
    id: str
    question: str
    decision: str
    rationale: str
    alternatives_considered: list[AlternativeConsidered]
    reversible: bool


class Interface(_Artifact):
    component: str
    method: str
    contract: str


class IdiomDeviation(_Artifact):
    api_or_pattern: str
    found_in: str
    decision: str
    rationale: str
    reversible: bool


class Task(_Artifact):
    id: str
    title: str
    description: str
    adr_ref: str
    prd_requirements: list[str]
    complexity: Complexity
    depends_on: list[str]
    acceptance_criteria: list[str]


class IntegrationPoint(_Artifact):
    task_a: str
    task_b: str
    nature: str
    validation: str


class TaskOpenQuestion(_Artifact):
    question: str
    impact: Impact
    recommendation: str
    affects_tasks: list[str]


class Issue(_Artifact):
    id: str
    severity: Severity
    location: str
    description: str
    recommendation: str
    acceptance_criterion_ref: Optional[str] = None


class CriterionCheck(_Artifact):
    criterion: str
    met: bool
    notes: Optional[str] = None


class TaskReport(_Artifact):
    id: str
    title: str
    status: TaskStatus
    assigned_tier: Tier
    complexity_actual: Complexity
    files_affected: list[str]
    acceptance_criteria_met: list[str]
    retry_count: int


class IntegrationValidation(_Artifact):
    task_a: str
    task_b: str
    validation_result: OverallPass
    notes: Optional[str] = None


class SuccessCriterion(_Artifact):
    criterion: str
    met: bool
    evidence: str


class Option(_Artifact):
    label: str
    description: str
    tradeoff: str


class DeploymentCriterion(_Artifact):
    criterion: str
    verification_method: str
    verification_command: Optional[str] = None


class DeploymentCriterionResult(_Artifact):
    criterion: str
    met: bool
    verification_method: str
    verification_command: Optional[str] = None
    evidence: str


class InfrastructureState(_Artifact):
    component: str
    status: InfraStatus
    version: Optional[str] = None
    notes: Optional[str] = None


# --------------------------------------------------------------------------- #
# Top-level artifact models
# --------------------------------------------------------------------------- #
class ResearchBrief(_Artifact):
    # Objective Summary
    goal: str
    phase_success_criteria: list[str]
    # Codebase Summary
    codebase_summary: Optional[str] = None
    # Research Directives
    primary_questions: list[str]
    secondary_questions: list[str]
    # Constraints Passed Down
    hard_constraints: list[str]
    out_of_scope: list[str]
    # Deliverable Specification
    prd_count_guidance: str
    prd_format: str


class Finding(_Artifact):
    question_id: str
    assigned_question: str
    answer: str
    confidence: Confidence
    sources: list[Source]
    caveats: list[str]
    related_risks: list[str]


class PRD(_Artifact):
    # Component
    name: str
    scope: str
    # Problem Statement
    what_we_are_solving: str
    why_it_matters: str
    # Findings
    background: str
    data_requirements: list[str]
    external_dependencies: list[str]
    known_constraints: list[str]
    # Functional Requirements
    requirements: list[Requirement]
    # Non-Functional Requirements
    performance: Optional[str] = None
    scalability: Optional[str] = None
    reliability: Optional[str] = None
    security: Optional[str] = None
    # Open Questions
    questions: list[OpenQuestion]


class ResearchOutputManifest(_Artifact):
    # Summary
    brief: str
    primary_questions_answered: list[str]
    primary_questions_unanswered: list[str]
    secondary_questions_answered: list[str]
    open_risks: list[str]
    # PRD Index
    prds: list[PRDIndexEntry]
    # Unanswered Rationale (map question -> rationale)
    unanswered_rationale: dict[str, str]


class ADR(_Artifact):
    # Context
    prd_ref: str
    problem_statement: str
    # Decisions
    decisions: list[Decision]
    # Implications
    new_constraints: list[str]
    risks: list[str]
    # Component Boundaries
    inputs: list[str]
    outputs: list[str]
    interfaces: list[Interface]
    # Idiom Deviations (may be empty, must be present)
    idiom_deviations: list[IdiomDeviation]


class TaskBreakdown(_Artifact):
    # Architecture Summary
    overview: str
    component_order: list[str]
    # Tasks
    tasks: list[Task]
    # Integration Points
    integrations: list[IntegrationPoint]
    # Open Questions
    questions: list[TaskOpenQuestion]


class ReviewReport(_Artifact):
    # Review Metadata
    task_id: str
    cycle: int
    reviewer_tier: str
    reviewed_commit: str
    # Verdict
    status: ReviewStatus
    summary: str
    # Issues
    issues: list[Issue]
    # Acceptance Criteria Check
    criteria: list[CriterionCheck]


class EngineeringCompletionReport(_Artifact):
    # Status
    overall: OverallPass
    # Task Summary
    tasks: list[TaskReport]
    # Sequence Adherence
    component_order_followed: bool
    deviations: list[str]
    # Integration Validation
    integrations: list[IntegrationValidation]
    # Review Summary
    total_review_cycles: int
    issues_raised: int
    issues_resolved: int
    outstanding_issues: list[str]
    # Engineering Success Criteria
    criteria: list[SuccessCriterion]
    # Codebase State
    branch: str
    last_commit: str
    test_coverage: str
    build_status: PassOnly
    build_command: str
    test_command: str


class DeploymentBrief(_Artifact):
    # Deployment Context
    goal_summary: str
    # Codebase Handoff
    branch: str
    last_commit: str
    test_coverage: str
    build_status: PassOnly
    # Deployment Target
    environment: str
    infrastructure: list[str]
    # Success Criteria
    criteria: list[DeploymentCriterion]
    # Rollback Condition
    rollback_triggers: list[str]


class DeploymentReport(_Artifact):
    # Status
    overall: PassFail
    # CI Results
    ci_status: PassFail
    ci_output: str
    commit_verified: str
    # Deployment Results
    deployment_status: PassFail
    environment: str
    deployed_at: str
    deployment_notes: Optional[str] = None
    # Success Criteria Verification
    criteria: list[DeploymentCriterionResult]
    # Infrastructure State
    infrastructure: list[InfrastructureState]
    # Rollback Status
    rollback_required: bool
    rollback_reason: Optional[str] = None


class Blocked(_Artifact):
    raised_by: str
    raised_at: str
    phase: str
    escalation_target: str
    type: BlockedType
    description: str
    context: str
    attempts: int
    blocks_tasks: list[str]
    blocks_phase: bool
    estimated_cost_if_unresolved: str
    options: list[Option]
    recommendation: str
    rationale: str
    response_needed: ResponseNeeded


# --------------------------------------------------------------------------- #
# Filename-pattern → model loader
# --------------------------------------------------------------------------- #
_FILENAME_PATTERNS: list[tuple[re.Pattern, Type[_Artifact]]] = [
    (re.compile(r"^research-brief\.md$"), ResearchBrief),
    (re.compile(r"^research-output-manifest\.md$"), ResearchOutputManifest),
    (re.compile(r"^finding-.*\.md$"), Finding),
    (re.compile(r"^prd-.*\.md$"), PRD),
    (re.compile(r"^adr-.*\.md$"), ADR),
    (re.compile(r"^task-breakdown\.md$"), TaskBreakdown),
    (re.compile(r"^review-report-.*\.md$"), ReviewReport),
    (re.compile(r"^engineering-completion-report\.md$"), EngineeringCompletionReport),
    (re.compile(r"^deployment-brief\.md$"), DeploymentBrief),
    (re.compile(r"^deployment-report\.md$"), DeploymentReport),
    (re.compile(r"^blocked-.*\.md$"), Blocked),
]


def model_for_filename(filename: str) -> Optional[Type[_Artifact]]:
    """Map a bare filename to its artifact model, or None if unrecognised."""
    for pattern, model_cls in _FILENAME_PATTERNS:
        if pattern.match(filename):
            return model_cls
    return None


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _split_sections(text: str) -> tuple[list[tuple[str, str]], bool]:
    """Split markdown into (section_name, yaml_body) pairs.

    Returns (sections, had_headings). If the document has no ``## `` headings
    (e.g. blocked artifacts, which are flat YAML), returns a single synthetic
    ``("(root)", body)`` section with the leading ``# title`` comment stripped.
    """
    parts = re.split(r"^## ", text, flags=re.MULTILINE)
    if len(parts) > 1:
        sections: list[tuple[str, str]] = []
        for part in parts[1:]:
            lines = part.split("\n", 1)
            raw_heading = lines[0].strip()
            body = lines[1] if len(lines) > 1 else ""
            name = re.sub(r"\s*\[.*?\]\s*$", "", raw_heading).strip()
            sections.append((name, body))
        return sections, True

    # No ## sections — strip single-# comment/title lines, treat rest as YAML.
    kept = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            continue
        kept.append(line)
    return [("(root)", "\n".join(kept))], False


def parse_artifact(
    path: str, model_cls: Type[_Artifact]
) -> tuple[Optional[_Artifact], list[ArtifactError]]:
    """Parse and validate an artifact file against ``model_cls``.

    Returns ``(model_instance, [])`` on success or ``(None, errors)`` with a
    structured, human-readable error list naming the offending section/field.
    """
    try:
        with open(path, "r") as f:
            text = f.read()
    except OSError as exc:
        return None, [ArtifactError("(file)", None, f"cannot read file: {exc}")]

    sections, _ = _split_sections(text)

    data: dict = {}
    field_section: dict[str, str] = {}
    errors: list[ArtifactError] = []

    for name, body in sections:
        try:
            loaded = yaml.safe_load(body)
        except yaml.YAMLError as exc:
            msg = str(exc).replace("\n", " ")
            errors.append(ArtifactError(name, None, f"invalid YAML: {msg}"))
            continue
        if loaded is None:
            continue
        if not isinstance(loaded, dict):
            errors.append(
                ArtifactError(
                    name,
                    None,
                    "section body must be a YAML mapping (key: value), "
                    f"got {type(loaded).__name__}",
                )
            )
            continue
        for key, value in _coerce_yaml(loaded).items():
            if key in data:
                errors.append(
                    ArtifactError(
                        name, str(key), f"duplicate field also defined in "
                        f"section [{field_section.get(key, '?')}]"
                    )
                )
            data[key] = value
            field_section[key] = name

    if errors:
        return None, errors

    try:
        model = model_cls.model_validate(data)
    except ValidationError as exc:
        for err in exc.errors():
            loc = err.get("loc", ())
            top = str(loc[0]) if loc else None
            field_path = ".".join(str(p) for p in loc) if loc else None
            section = field_section.get(top, "(root)") if top else "(root)"
            errors.append(
                ArtifactError(section, field_path, err.get("msg", "invalid"))
            )
        return None, errors

    return model, []

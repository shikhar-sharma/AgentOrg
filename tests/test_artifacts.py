"""Tests for artifact parsing and validation (Workstream A1)."""

import os

import pytest

from agentorg import artifacts as A
from agentorg.artifacts import ArtifactError, model_for_filename, parse_artifact

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "artifacts")
VALID = os.path.join(FIXTURES, "valid")
INVALID = os.path.join(FIXTURES, "invalid")

# Names that do not match a filename pattern get an explicit model.
_SPECIAL = {
    "research-brief.md": A.ResearchBrief,
    "review-report-T1-1.md": A.ReviewReport,
}

_INVALID_MODELS = {
    "prd-badenum.md": A.PRD,
    "research-brief-missing.md": A.ResearchBrief,
    "research-output-manifest-badyaml.md": A.ResearchOutputManifest,
    "blocked-badtype.md": A.Blocked,
    "engineering-completion-report-nocmd.md": A.EngineeringCompletionReport,
    "adr-noidiom.md": A.ADR,
    "task-breakdown-badtask.md": A.TaskBreakdown,
    "finding-badconf.md": A.Finding,
    "review-report-badstatus.md": A.ReviewReport,
    "deployment-report-badoverall.md": A.DeploymentReport,
    "deployment-brief-notmapping.md": A.DeploymentBrief,
}


def _model_for(name):
    return model_for_filename(name) or _SPECIAL.get(name)


def test_loader_maps_filenames():
    assert model_for_filename("prd-auth.md") is A.PRD
    assert model_for_filename("adr-x.md") is A.ADR
    assert model_for_filename("finding-q1.md") is A.Finding
    assert model_for_filename("blocked-cto-1.md") is A.Blocked
    assert model_for_filename("review-report-T1-1.md") is A.ReviewReport
    assert model_for_filename("something-else.md") is None


@pytest.mark.parametrize("name", sorted(os.listdir(VALID)))
def test_valid_fixtures_parse(name):
    model = _model_for(name)
    assert model is not None, f"no model for {name}"
    obj, errors = parse_artifact(os.path.join(VALID, name), model)
    assert errors == [], f"{name} should parse cleanly, got {errors}"
    assert obj is not None


@pytest.mark.parametrize("name", sorted(_INVALID_MODELS))
def test_invalid_fixtures_fail(name):
    obj, errors = parse_artifact(os.path.join(INVALID, name), _INVALID_MODELS[name])
    assert obj is None
    assert errors, f"{name} should have produced errors"
    # Errors are structured and name a section (and usually a field).
    for e in errors:
        assert isinstance(e, ArtifactError)
        assert e.section
        assert e.message


def test_error_names_section_and_field():
    obj, errors = parse_artifact(os.path.join(INVALID, "prd-badenum.md"), A.PRD)
    assert obj is None
    joined = "\n".join(str(e) for e in errors)
    assert "priority" in joined
    assert "Functional Requirements" in joined


def test_blocked_flat_yaml_parses():
    # blocked artifacts are flat YAML with no ## sections.
    name = "blocked-cto-20260728T000000.md"
    obj, errors = parse_artifact(os.path.join(VALID, name), A.Blocked)
    assert errors == []
    assert obj.type.value == "ambiguity"
    assert obj.response_needed.value == "decision"
    assert len(obj.options) == 2


def test_missing_file_returns_error():
    obj, errors = parse_artifact("/nonexistent/path.md", A.PRD)
    assert obj is None
    assert errors and "cannot read" in errors[0].message

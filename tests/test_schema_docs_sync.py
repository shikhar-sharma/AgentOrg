"""Assert pydantic models and schemas/*.md never drift (Workstream A3).

For each artifact model, every field name (recursively through nested models)
must appear in the corresponding schemas/*.md file, and every key defined in the
schema file must be a model field. A simple key-presence check — enough to catch
drift when someone edits one side but not the other.
"""

import os
import re
import typing

from pydantic import BaseModel

from agentorg import artifacts as A

SCHEMAS = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "agentorg", "schemas"
)

MODEL_TO_SCHEMA = {
    A.ResearchBrief: "research-brief.md",
    A.Finding: "finding.md",
    A.PRD: "prd.md",
    A.ResearchOutputManifest: "research-output-manifest.md",
    A.ADR: "adr.md",
    A.TaskBreakdown: "task-breakdown.md",
    A.ReviewReport: "review-report.md",
    A.EngineeringCompletionReport: "engineering-completion-report.md",
    A.DeploymentBrief: "deployment-brief.md",
    A.DeploymentReport: "deployment-report.md",
    A.Blocked: "blocked.md",
}


def _nested_models(annotation):
    """Yield BaseModel subclasses referenced anywhere in a type annotation."""
    if annotation is None:
        return
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        return
    for arg in typing.get_args(annotation):
        yield from _nested_models(arg)


def _collect_field_names(model_cls, seen=None):
    seen = seen if seen is not None else set()
    if model_cls in seen:
        return set()
    seen.add(model_cls)
    names = set()
    for fname, finfo in model_cls.model_fields.items():
        names.add(fname)
        for sub in _nested_models(finfo.annotation):
            names |= _collect_field_names(sub, seen)
    return names


def _schema_keys(path):
    keys = set()
    with open(path) as f:
        for line in f:
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            m = re.match(r"^\s*-?\s*([A-Za-z_][A-Za-z0-9_]*):", line)
            if m:
                keys.add(m.group(1))
    return keys


def test_every_model_has_schema_file():
    for schema in MODEL_TO_SCHEMA.values():
        assert os.path.exists(os.path.join(SCHEMAS, schema)), schema


def test_model_fields_match_schema_keys():
    problems = []
    for model_cls, schema_name in MODEL_TO_SCHEMA.items():
        model_fields = _collect_field_names(model_cls)
        schema_keys = _schema_keys(os.path.join(SCHEMAS, schema_name))

        missing_in_schema = model_fields - schema_keys
        missing_in_model = schema_keys - model_fields
        if missing_in_schema:
            problems.append(
                f"{schema_name}: fields in model but not in schema: "
                f"{sorted(missing_in_schema)}"
            )
        if missing_in_model:
            problems.append(
                f"{schema_name}: keys in schema but not in model: "
                f"{sorted(missing_in_model)}"
            )
    assert not problems, "schema/model drift:\n" + "\n".join(problems)


def test_no_budget_fields_remain_in_schemas():
    # A3: token fields removed from every schema.
    banned = ("tokens_used", "tokens_remaining", "token_budget")
    for schema_name in os.listdir(SCHEMAS):
        if not schema_name.endswith(".md"):
            continue
        with open(os.path.join(SCHEMAS, schema_name)) as f:
            text = f.read()
        for word in banned:
            assert word not in text, f"{schema_name} still contains {word}"

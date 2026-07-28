#!/usr/bin/env python3
"""PreToolUse guard hook (Workstream E2).

Installed by ``agentorg init`` into ``.agentorg/hooks/guard.py`` and wired in
``.claude/settings.json`` as a PreToolUse hook on Write/Edit. It:

- Re-checks the settings.json denylist (defense in depth) and denies protected
  writes (objective.md, CLAUDE.md, schemas, ledger, decisions, calibration,
  config, init-context).
- Blocks writes into any *prior* run directory (`.agentorg/runs/<ts>/` where ts
  is not the current run).
- Blocks writes to `.agentorg/memory/<agent>/` from a different agent, when the
  payload identifies the agent (V5: it does, via `agent_type`).
- Appends every allowed write to
  `.agentorg/runs/latest/logs/write-audit.log` as
  `ISO | agent-or-unknown | tool | path`.

Denials use exit 0 + `{"hookSpecificOutput": {"permissionDecision": "deny",
...}}`. Allowed writes exit 0 with no decision so normal permission handling
(incl. the settings deny rules) still applies.
"""

import datetime
import fnmatch
import json
import os
import sys

# Exact project-relative paths no agent may write.
DENY_EXACT = {
    "objective.md",
    "CLAUDE.md",
    ".agentorg/calibration.json",
    ".agentorg/decisions.md",
    ".agentorg/config.json",
}

# Glob patterns (project-relative) no agent may write.
DENY_GLOBS = [
    ".agentorg/schemas/*",
    ".agentorg/schemas/**",
    ".agentorg/runs/*/init-context.md",
    ".agentorg/runs/*/budget-ledger.json",
]


def _rel(path: str, project_root: str) -> str:
    """Project-relative POSIX path, or '' if outside the project."""
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(project_root))
    except ValueError:
        return ""
    if rel.startswith(".."):
        return ""
    return rel.replace(os.sep, "/")


def _matches_denylist(rel: str) -> bool:
    if rel in DENY_EXACT:
        return True
    for pat in DENY_GLOBS:
        if fnmatch.fnmatch(rel, pat):
            return True
    return False


def _current_run(project_root: str) -> str | None:
    link = os.path.join(project_root, ".agentorg", "runs", "latest")
    if os.path.islink(link):
        return os.readlink(link)
    return None


def evaluate(payload: dict, project_root: str) -> tuple[str, str, str | None]:
    """Return (decision, reason, audit_line).

    decision is 'allow' or 'deny'. audit_line is set for allowed writes.
    """
    tool = payload.get("tool_name", "")
    if tool not in ("Write", "Edit"):
        return "allow", "", None

    file_path = (payload.get("tool_input") or {}).get("file_path", "")
    agent = payload.get("agent_type") or "unknown"
    rel = _rel(file_path, project_root)

    # Writes outside the project are not our concern (Claude Code blocks them).
    if not rel:
        return "allow", "", None

    if _matches_denylist(rel):
        return "deny", f"{rel} is orchestrator-owned and write-protected for agents", None

    # Prior run directory.
    parts = rel.split("/")
    if len(parts) >= 3 and parts[0] == ".agentorg" and parts[1] == "runs":
        ts = parts[2]
        current = _current_run(project_root)
        if ts not in ("latest", current):
            return "deny", f"write into a prior run directory ({ts}) is not allowed", None

    # Cross-agent memory.
    if len(parts) >= 3 and parts[0] == ".agentorg" and parts[1] == "memory":
        owner = parts[2]
        if agent != "unknown" and owner != agent:
            return "deny", (
                f"agent '{agent}' may not write into another agent's memory "
                f"('{owner}')"
            ), None

    ts_now = datetime.datetime.now().isoformat(timespec="seconds")
    audit = f"{ts_now} | {agent} | {tool} | {rel}"
    return "allow", "", audit


def _append_audit(project_root: str, line: str) -> None:
    log_dir = os.path.join(project_root, ".agentorg", "runs", "latest", "logs")
    try:
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "write-audit.log"), "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # fail open — never block on a malformed payload

    project_root = payload.get("cwd") or os.getcwd()
    decision, reason, audit = evaluate(payload, project_root)

    if decision == "deny":
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }))
        return 0

    if audit:
        _append_audit(project_root, audit)
    return 0


if __name__ == "__main__":
    sys.exit(main())

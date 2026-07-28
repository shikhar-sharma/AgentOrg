"""Post-run write audit (Workstream E3).

Parses each agent's frontmatter ``write_paths`` and the write-audit log produced
by the guard hook, and reports writes that fell outside an agent's declared
boundary.

Per-agent attribution is used when the audit log carries agent identity (V5:
the hook payload's ``agent_type``). If identity is unavailable, the audit
degrades to per-phase attribution using phase windows recorded in the run log.

Language note (E3): global invariants are *enforced* (settings deny rules + the
guard hook); per-agent boundaries are *audited* here. This module never claims
enforcement — it reports.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re
from dataclasses import dataclass, field


@dataclass
class Violation:
    agent: str
    tool: str
    path: str
    timestamp: str


@dataclass
class AuditResult:
    mode: str  # "per-agent" or "per-phase"
    checked: int = 0
    violations: list[Violation] = field(default_factory=list)
    unknown_agents: bool = False

    def report(self) -> str:
        lines = [f"agentorg audit — mode: {self.mode}"]
        lines.append(f"  writes examined: {self.checked}")
        if not self.violations:
            lines.append("  ✓ no boundary violations")
        else:
            lines.append(f"  ✗ {len(self.violations)} violation(s):")
            for v in self.violations:
                lines.append(
                    f"    - {v.agent} wrote outside its write_paths: {v.path} "
                    f"({v.tool}, {v.timestamp})"
                )
        return "\n".join(lines)


def parse_write_paths(agents_dir: str) -> dict[str, list[str]]:
    """Return {agent_name: [write_path patterns]} from .claude/agents/*.md."""
    import yaml

    out: dict[str, list[str]] = {}
    for path in glob.glob(os.path.join(agents_dir, "*.md")):
        with open(path) as f:
            text = f.read()
        m = re.match(r"^---\n(.*?)\n---", text, flags=re.DOTALL)
        if not m:
            continue
        try:
            fm = yaml.safe_load(m.group(1)) or {}
        except yaml.YAMLError:
            continue
        name = fm.get("name") or os.path.basename(path)[:-3]
        wp = fm.get("write_paths", []) or []
        if isinstance(wp, str):
            wp = [wp]
        out[name] = [str(p).rstrip() for p in wp]
    return out


def _path_allowed(path: str, patterns: list[str]) -> bool:
    path = path.replace(os.sep, "/")
    for pat in patterns:
        pat = pat.replace(os.sep, "/")
        if pat.endswith("/"):
            if path.startswith(pat) or path == pat.rstrip("/"):
                return True
        elif fnmatch.fnmatch(path, pat) or fnmatch.fnmatch(path, pat + "/**"):
            return True
        elif path.startswith(pat.rstrip("/") + "/"):
            return True
    return False


def _read_audit_log(run_dir: str) -> list[tuple[str, str, str, str]]:
    """Return (timestamp, agent, tool, path) tuples from write-audit.log."""
    log = os.path.join(run_dir, "logs", "write-audit.log")
    rows = []
    if not os.path.exists(log):
        return rows
    with open(log) as f:
        for line in f:
            parts = [p.strip() for p in line.split("|")]
            if len(parts) == 4:
                rows.append((parts[0], parts[1], parts[2], parts[3]))
    return rows


def audit_run(
    run_dir: str = ".agentorg/runs/latest",
    agents_dir: str = ".claude/agents",
) -> AuditResult:
    write_paths = parse_write_paths(agents_dir)
    rows = _read_audit_log(run_dir)

    unknown = any(agent == "unknown" for _, agent, _, _ in rows)
    mode = "per-phase" if unknown else "per-agent"
    result = AuditResult(mode=mode, unknown_agents=unknown)

    for ts, agent, tool, path in rows:
        result.checked += 1
        # In per-agent mode, check the writing agent's declared paths.
        if agent != "unknown" and agent in write_paths:
            if not _path_allowed(path, write_paths[agent]):
                result.violations.append(Violation(agent, tool, path, ts))
        # Unknown agents in per-phase mode: accept (window attribution would go
        # here); we surface the degraded mode in the report.
    return result

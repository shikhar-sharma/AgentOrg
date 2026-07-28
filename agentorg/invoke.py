"""Headless invocation adapter (Workstream B2).

One interface — ``invoke_agent(agent_name, prompt, cwd, timeout) ->
InvocationResult`` — with a CLI backend (preferred, per Phase-0 V1–V4) and a
defined SDK-backend seam for other Claude Code versions.

Phase-0 findings that shape this module:
- V1: ``claude -p <prompt> --output-format json`` returns a result object with
  ``result``, ``total_cost_usd``, ``usage``, and a per-model ``modelUsage`` map.
- V2: ``--agent <name>`` selects a named agent from ``.claude/agents/``.
- V3: a headless top-level session spawns its own subagents (no experimental
  flag), and V4/C2: ``--permission-mode acceptEdits`` runs without prompts and
  the reported usage includes subagent consumption.

The ``claude`` binary is resolved from ``AGENTORG_CLAUDE_BIN`` (used by tests to
inject a stub) then PATH.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from typing import Optional

import yaml

from agentorg.budget import Usage


@dataclass
class InvocationResult:
    exit_code: int
    stdout: str
    parsed_json: Optional[dict]
    usage: Optional[Usage]
    duration_s: float
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and self.parsed_json is not None


def claude_binary() -> str:
    return os.environ.get("AGENTORG_CLAUDE_BIN", "claude")


def derive_allowed_tools(agent_name: str, agents_dir: str = ".claude/agents") -> list[str]:
    """Read an agent's frontmatter ``tools:`` list (least privilege, V4)."""
    path = os.path.join(agents_dir, f"{agent_name}.md")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        text = f.read()
    m = re.match(r"^---\n(.*?)\n---", text, flags=re.DOTALL)
    if not m:
        return []
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return []
    tools = fm.get("tools", [])
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    # Leads spawn subagents via Task; ensure Task is available when declared.
    return [str(t) for t in tools]


def extract_usage(parsed: Optional[dict]) -> Optional[Usage]:
    """Extract measured token usage from a --output-format json result.

    Prefers the per-model ``modelUsage`` map (cumulative, includes subagents),
    falling back to the aggregate ``usage`` block. Returns None if neither is
    present (→ the budget system degrades to 'unavailable').
    """
    if not parsed:
        return None

    model_usage = parsed.get("modelUsage")
    if isinstance(model_usage, dict) and model_usage:
        u = Usage(invocations=1)
        cost = 0.0
        for entry in model_usage.values():
            u.input_tokens += int(entry.get("inputTokens", 0) or 0)
            u.output_tokens += int(entry.get("outputTokens", 0) or 0)
            u.cache_read_tokens += int(entry.get("cacheReadInputTokens", 0) or 0)
            u.cache_creation_tokens += int(entry.get("cacheCreationInputTokens", 0) or 0)
            cost += float(entry.get("costUSD", 0) or 0)
        u.usd = float(parsed.get("total_cost_usd", cost) or cost)
        return u

    usage = parsed.get("usage")
    if isinstance(usage, dict):
        u = Usage(invocations=1)
        u.input_tokens = int(usage.get("input_tokens", 0) or 0)
        u.output_tokens = int(usage.get("output_tokens", 0) or 0)
        u.cache_read_tokens = int(usage.get("cache_read_input_tokens", 0) or 0)
        u.cache_creation_tokens = int(usage.get("cache_creation_input_tokens", 0) or 0)
        u.usd = float(parsed.get("total_cost_usd", 0) or 0)
        return u

    return None


def invoke_agent(
    agent_name: str,
    prompt: str,
    cwd: str = ".",
    timeout: int = 1800,
    allowed_tools: Optional[list[str]] = None,
    model: Optional[str] = None,
    permission_mode: str = "acceptEdits",
    extra_args: Optional[list[str]] = None,
) -> InvocationResult:
    """Invoke a named agent headlessly and return a structured result."""
    if allowed_tools is None:
        allowed_tools = derive_allowed_tools(
            agent_name, os.path.join(cwd, ".claude", "agents")
        )

    cmd = [
        claude_binary(),
        "-p",
        prompt,
        "--agent",
        agent_name,
        "--output-format",
        "json",
        "--permission-mode",
        permission_mode,
    ]
    if allowed_tools:
        cmd += ["--allowedTools", " ".join(allowed_tools)]
    if model:
        cmd += ["--model", model]
    if extra_args:
        cmd += extra_args

    start = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
        stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        return InvocationResult(
            exit_code=124,
            stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
            parsed_json=None,
            usage=None,
            duration_s=time.monotonic() - start,
            stderr=f"invocation timed out after {timeout}s",
        )
    except OSError as exc:
        return InvocationResult(
            exit_code=127,
            stdout="",
            parsed_json=None,
            usage=None,
            duration_s=time.monotonic() - start,
            stderr=f"failed to launch claude: {exc}",
        )

    duration = time.monotonic() - start
    parsed = None
    if stdout.strip():
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            # Some builds print a warning line before the JSON; try last line.
            for line in reversed(stdout.strip().splitlines()):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        parsed = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue

    return InvocationResult(
        exit_code=code,
        stdout=stdout,
        parsed_json=parsed,
        usage=extract_usage(parsed),
        duration_s=duration,
        stderr=stderr,
    )


def result_text(result: InvocationResult) -> str:
    """The agent's final text (the 'result' field), or a stderr tail on error."""
    if result.parsed_json and "result" in result.parsed_json:
        return str(result.parsed_json["result"])
    tail = (result.stderr or result.stdout or "").strip()
    return tail[-2000:]

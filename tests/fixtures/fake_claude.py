#!/usr/bin/env python3
"""A fake `claude` binary for orchestrator tests.

Given ``--agent <name>`` and a ``-p <prompt>``, it writes canned valid artifacts
(copied from the valid fixtures) into ``.agentorg/runs/latest/`` and emits a
canned ``--output-format json`` result with usage. Behaviour is tuned by env
vars so tests can exercise retries and BLOCKED handling:

  AGENTORG_FIXTURES        path to the valid-fixtures directory (required)
  AGENTORG_STUB_BLOCK      agent name that should drop a blocked file on its
                           first call (then behave normally)
  AGENTORG_STUB_FAIL_FIRST agent name that should produce a gate-failing output
                           on its first call (then valid)
"""
import json
import os
import shutil
import sys

FIX = os.environ["AGENTORG_FIXTURES"]
RUN = os.path.join(".agentorg", "runs", "latest")
H = os.path.join(RUN, "handoffs")
F = os.path.join(RUN, "findings")
B = os.path.join(RUN, "blocked")


def argval(flag):
    if flag in sys.argv:
        return sys.argv[sys.argv.index(flag) + 1]
    return ""


def emit(result="DONE"):
    print(json.dumps({
        "result": result,
        "total_cost_usd": 0.1,
        "num_turns": 1,
        "usage": {"input_tokens": 1000, "output_tokens": 500,
                  "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
        "modelUsage": {"claude-opus-4-8": {
            "inputTokens": 1000, "outputTokens": 500,
            "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
            "costUSD": 0.1, "canonicalModel": "claude-opus-4-8"}},
    }))


def cp(name, dst_dir, dst_name=None):
    os.makedirs(dst_dir, exist_ok=True)
    shutil.copy(os.path.join(FIX, name), os.path.join(dst_dir, dst_name or name))


def bump(agent):
    p = os.path.join(RUN, "stub-calls.json")
    d = json.load(open(p)) if os.path.exists(p) else {}
    d[agent] = d.get(agent, 0) + 1
    json.dump(d, open(p, "w"))
    order = os.path.join(RUN, "logs", "stub-order.log")
    os.makedirs(os.path.dirname(order), exist_ok=True)
    with open(order, "a") as f:
        f.write(agent + "\n")
    return d[agent]


def main():
    agent = argval("--agent")
    prompt = argval("-p")
    n = bump(agent)

    block = os.environ.get("AGENTORG_STUB_BLOCK")
    if block == agent and n == 1:
        os.makedirs(B, exist_ok=True)
        cp("blocked-cto-20260728T000000.md", B, f"blocked-{agent}-0001.md")
        emit("BLOCKED")
        return

    fail_first = os.environ.get("AGENTORG_STUB_FAIL_FIRST")

    if agent == "cto":
        if "SURVEY-AND-BRIEF" in prompt or "survey" in prompt.lower():
            cp("research-brief.md", H)
        else:
            cp("deployment-brief.md", H)
    elif agent == "research-lead":
        if not os.path.exists(os.path.join(H, "research-brief.md")):
            cp("research-brief.md", H)
        cp("research-output-manifest.md", H)
        cp("prd-auth.md", H)
        cp("finding-q1.md", F)
    elif agent == "architect":
        cp("adr-auth.md", H)
        if fail_first == "architect" and n == 1:
            # Omit task-breakdown -> gate fails "missing task-breakdown".
            pass
        else:
            cp("task-breakdown.md", H)
    elif agent == "engineering-lead":
        cp("engineering-completion-report.md", H)
    elif agent == "devops-lead":
        cp("deployment-report.md", H)

    emit()


if __name__ == "__main__":
    main()

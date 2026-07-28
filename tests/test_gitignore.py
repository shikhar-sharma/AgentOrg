"""Tests for the .gitignore block written by agentorg init (Workstream D5)."""

import os
import shutil
import subprocess

import pytest

from agentorg.init_flow import _ensure_gitignore


@pytest.fixture
def work_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_creates_gitignore_when_absent(work_dir):
    assert _ensure_gitignore() is True
    text = open(".gitignore").read()
    assert ".agentorg/*" in text
    assert "!.agentorg/decisions.md" in text
    assert ".worktrees/" in text


def test_wildcard_form_not_directory_form(work_dir):
    _ensure_gitignore()
    text = open(".gitignore").read()
    # Must be the wildcard form so the negation can take effect.
    assert ".agentorg/*" in text
    assert "\n.agentorg/\n" not in text


def test_idempotent_append(work_dir):
    with open(".gitignore", "w") as f:
        f.write("node_modules/\n")
    assert _ensure_gitignore() is True
    assert _ensure_gitignore() is False  # second call is a no-op
    text = open(".gitignore").read()
    assert text.count("# agentorg") == 1
    assert "node_modules/" in text


def test_preserves_existing_content(work_dir):
    with open(".gitignore", "w") as f:
        f.write("*.log")  # no trailing newline
    _ensure_gitignore()
    text = open(".gitignore").read()
    assert "*.log" in text
    assert ".agentorg/*" in text


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_git_check_ignore_behavior(work_dir):
    subprocess.run(["git", "init"], capture_output=True, check=True)
    _ensure_gitignore()
    os.makedirs(os.path.join(".agentorg", "runs", "x"), exist_ok=True)
    with open(os.path.join(".agentorg", "runs", "x", "f.txt"), "w") as f:
        f.write("x")
    with open(os.path.join(".agentorg", "decisions.md"), "w") as f:
        f.write("d")

    def ignored(path):
        return (
            subprocess.run(
                ["git", "check-ignore", "-q", path], capture_output=True
            ).returncode
            == 0
        )

    assert ignored(os.path.join(".agentorg", "runs", "x", "f.txt"))
    assert not ignored(os.path.join(".agentorg", "decisions.md"))

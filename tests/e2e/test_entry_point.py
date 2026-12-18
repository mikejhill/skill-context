from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from tests.conftest import Workspace

pytestmark = pytest.mark.e2e


def test_hook_through_python_m(ws: Workspace) -> None:
    ws.context("home", "a.md", "name: a\nskills: s", "Use com.example")
    env = {
        **os.environ,
        "HOME": str(ws.home),
        "USERPROFILE": str(ws.home),
        "SKILL_CONTEXT_CACHE_DIR": str(ws.root / "cache"),
    }
    payload = json.dumps(
        {
            "session_id": "e2e",
            "hook_event_name": "PostToolUse",
            "tool_name": "Skill",
            "tool_input": {"skill": "s"},
            "cwd": str(ws.repo),
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "skill_context", "hook", "--harness", "claude"],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=ws.repo,
        check=True,
        timeout=60,
    )
    output = json.loads(result.stdout)
    assert "Use com.example" in output["hookSpecificOutput"]["additionalContext"]

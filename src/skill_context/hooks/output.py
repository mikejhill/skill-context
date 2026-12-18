"""Shape injected text as each harness's hook output."""

from __future__ import annotations

import json

from skill_context.hooks.payload import Harness


def hook_output(harness: Harness, event: str, text: str) -> str:
    """The JSON a harness reads from the hook's stdout to add context."""
    if harness is Harness.COPILOT:
        payload: dict[str, object] = {"additionalContext": text}
    else:
        payload = {
            "hookSpecificOutput": {"hookEventName": event, "additionalContext": text}
        }
    return json.dumps(payload, ensure_ascii=False)

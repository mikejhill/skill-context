"""The hook entries skill-context adds to each harness."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import env_folder

if TYPE_CHECKING:
    from collections.abc import Mapping

TIMEOUT_SECONDS = 30
OWN_MARKERS = ("skill-context", "skill_context")
HOOK_VERB = " hook --harness "


class Target(StrEnum):
    """A harness skill-context can register hooks in."""

    CLAUDE = "claude"
    CODEX = "codex"
    COPILOT = "copilot"


@dataclass(frozen=True, slots=True)
class Registration:
    """One hook: the event, an optional matcher, and the command to run."""

    event: str
    command: str
    matcher: str | None = None


def is_own(command: object) -> bool:
    """Whether a configured hook command is one skill-context installed."""
    return (
        isinstance(command, str)
        and HOOK_VERB in command
        and any(marker in command for marker in OWN_MARKERS)
    )


def is_launcher(base: str) -> bool:
    """Whether a launcher names skill-context, so its hooks can be found again."""
    return any(marker in base for marker in OWN_MARKERS)


def registrations(target: Target, base: str) -> tuple[Registration, ...]:
    """The hooks for a harness; `base` runs skill-context (for example via uvx)."""
    run = f"{base}{HOOK_VERB}{target.value}"
    if target is Target.CLAUDE:
        return (
            Registration("PostToolUse", run, "Skill"),
            Registration("UserPromptExpansion", run),
            Registration("SessionStart", run, "compact|clear"),
        )
    if target is Target.CODEX:
        return (
            Registration("PostToolUse", run, "Bash"),
            Registration("UserPromptSubmit", run),
            Registration("SessionStart", run, "compact|clear"),
        )
    return (
        Registration("postToolUse", f"{run} --event postToolUse", "skill"),
        Registration("userPromptSubmitted", f"{run} --event userPromptSubmitted"),
        Registration("preCompact", f"{run} --event preCompact"),
    )


def config_path(target: Target, home: Path, env: Mapping[str, str]) -> Path:
    """The user-level file that holds the harness's hooks."""
    if target is Target.CLAUDE:
        return env_folder(env, "CLAUDE_CONFIG_DIR", home / ".claude") / "settings.json"
    if target is Target.CODEX:
        return env_folder(env, "CODEX_HOME", home / ".codex") / "hooks.json"
    copilot = env_folder(env, "COPILOT_HOME", home / ".copilot")
    return copilot / "hooks" / "skill-context.json"

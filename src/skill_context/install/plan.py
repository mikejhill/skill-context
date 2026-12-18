"""The hook entries skill-context adds to each harness."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import env_folder

if TYPE_CHECKING:
    from collections.abc import Mapping

TIMEOUT_SECONDS = 30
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


_WORD = r"""[^\s;&|<>()`]+"""
_MARKER = (
    r"""["']?(?:[^\s"';&|<>()`]*[/\\])?"""
    r"""(?:skill-context(?:@[^\s"';&|<>()`]+)?|skill_context)(?:\.exe)?["']?"""
)
_LAUNCHER = re.compile(rf"^\s*(?:{_WORD}\s+)*?{_MARKER}\s*$")
_OWN_HOOK = re.compile(
    rf"^\s*(?:{_WORD}\s+)*?{_MARKER}\s+hook --harness (?:claude|codex|copilot)"
    r"(?:\s+--event\s+\w+)?\s*$"
)


def is_own(command: object) -> bool:
    """Whether a configured hook command is one skill-context installed.

    The whole command must be a plain launcher (no shell operators) ending in
    `skill-context` (optionally `@version`) or the `skill_context` module,
    then `hook --harness <name>` and an optional `--event`.
    """
    return isinstance(command, str) and _OWN_HOOK.match(command) is not None


def is_launcher(base: str) -> bool:
    """Whether a launcher ends in skill-context, so its hooks can be found again."""
    return _LAUNCHER.match(base) is not None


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

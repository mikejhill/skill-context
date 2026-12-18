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


_PATH = r"""(?:"[^"\n]*[/\\]|'[^'\n]*[/\\]|[^\s"'\n;&|<>()`$]*[/\\])?"""
_EXE = r"""skill-context(?:\.exe)?["']?"""
_PIN = r"""skill-context(?:@[A-Za-z0-9.+_-]+)?"""
# Every launcher skill-context accepts, as one closed grammar: uvx or `uv tool
# run` with the package, a Python with `-m skill_context`, or the executable.
_LAUNCHERS = (
    rf"""(?:{_PATH}uvx(?:\.exe)?["']?|{_PATH}uv(?:\.exe)?["']?[ \t]+tool[ \t]+run)"""
    rf"""[ \t]+{_PIN}""",
    rf"""{_PATH}(?:python3?|py)(?:\.exe)?["']?[ \t]+-m[ \t]+skill_context""",
    rf"""{_PATH}{_EXE}""",
)
_LAUNCHER = "(?:" + "|".join(_LAUNCHERS) + ")"
_LAUNCHER_ONLY = re.compile(rf"[ \t]*{_LAUNCHER}[ \t]*")
# PowerShell needs `& ` before a quoted program, so it may lead a hook command.
_OWN_HOOK = re.compile(
    rf"[ \t]*(?:&[ \t]+)?{_LAUNCHER}[ \t]+hook --harness (?:claude|codex|copilot)"
    r"(?: --event [A-Za-z]+)?[ \t]*"
)


def is_own(command: object) -> bool:
    """Whether a configured hook command is exactly one skill-context installed.

    The whole command must be a known launcher (`uvx skill-context[@version]`,
    `uv tool run skill-context[@version]`, `python -m skill_context`, or the
    `skill-context` executable, each optionally with a path) followed by
    `hook --harness <name>` and an optional `--event`. Nothing else may be in
    the command, so a user's command is never mistaken for one.
    """
    return isinstance(command, str) and _OWN_HOOK.fullmatch(command) is not None


def is_launcher(base: str) -> bool:
    """Whether `base` is a launcher whose hooks `is_own` will recognize."""
    return _LAUNCHER_ONLY.fullmatch(base) is not None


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

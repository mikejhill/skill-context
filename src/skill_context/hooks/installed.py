"""Check whether a name from a prompt is an installed skill."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import env_folder, project_chain

if TYPE_CHECKING:
    from collections.abc import Mapping

PROJECT_SKILL_DIRS = (
    Path(".agents/skills"),
    Path(".claude/skills"),
    Path(".github/skills"),
    Path(".codex/skills"),
)


def skill_folders(cwd: Path, home: Path, env: Mapping[str, str]) -> list[Path]:
    """Folders that may hold `<name>/SKILL.md`, nearest first."""
    folders = [
        folder / sub
        for folder in reversed(project_chain(cwd))
        for sub in PROJECT_SKILL_DIRS
    ]
    folders += [
        home / ".agents" / "skills",
        env_folder(env, "CLAUDE_CONFIG_DIR", home / ".claude") / "skills",
        env_folder(env, "CODEX_HOME", home / ".codex") / "skills",
        env_folder(env, "COPILOT_HOME", home / ".copilot") / "skills",
    ]
    return folders


def is_installed(name: str, folders: list[Path]) -> bool:
    """Whether any folder holds `<name>/SKILL.md`; plugin prefixes are ignored."""
    bare = name.rsplit(":", 1)[-1]
    if not bare or bare in {".", ".."} or os.sep in bare or "/" in bare:
        return False
    return any((folder / bare / "SKILL.md").is_file() for folder in folders)

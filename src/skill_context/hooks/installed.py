"""Check whether a name from a prompt is an installed skill."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import env_folder, project_chain
from skill_context.hooks.payload import Harness

if TYPE_CHECKING:
    from collections.abc import Mapping

PROJECT_SKILL_DIRS: dict[Harness, tuple[str, ...]] = {
    Harness.CLAUDE: (".claude/skills",),
    Harness.CODEX: (".agents/skills",),
    Harness.COPILOT: (".github/skills", ".claude/skills", ".agents/skills"),
}


def _user_folders(harness: Harness, home: Path, env: Mapping[str, str]) -> list[Path]:
    if harness is Harness.CLAUDE:
        return [env_folder(env, "CLAUDE_CONFIG_DIR", home / ".claude") / "skills"]
    if harness is Harness.CODEX:
        return [
            home / ".agents" / "skills",
            env_folder(env, "CODEX_HOME", home / ".codex") / "skills",
        ]
    extra = [Path(p) for p in env.get("COPILOT_SKILLS_DIRS", "").split(os.pathsep) if p]
    return [
        env_folder(env, "COPILOT_HOME", home / ".copilot") / "skills",
        home / ".agents" / "skills",
        *extra,
    ]


def skill_folders(
    harness: Harness, cwd: Path, home: Path, env: Mapping[str, str]
) -> list[Path]:
    """Folders the harness loads `<name>/SKILL.md` from, nearest first."""
    folders = [
        folder / sub
        for folder in reversed(project_chain(cwd))
        for sub in PROJECT_SKILL_DIRS[harness]
    ]
    return folders + _user_folders(harness, home, env)


def is_installed(name: str, folders: list[Path]) -> bool:
    """Whether any folder holds `<name>/SKILL.md`; plugin prefixes are ignored."""
    bare = name.rsplit(":", 1)[-1]
    if not bare or bare in {".", ".."} or os.sep in bare or "/" in bare:
        return False
    return any((folder / bare / "SKILL.md").is_file() for folder in folders)

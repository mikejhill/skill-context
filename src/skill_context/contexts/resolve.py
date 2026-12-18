"""Choose the contexts that apply to one skill load."""

from __future__ import annotations

import os
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.model import Problem, Severity

if TYPE_CHECKING:
    from collections.abc import Iterable

    from skill_context.contexts.model import Catalog, ContextFile

_CASE_SENSITIVE_PATHS = os.name != "nt"


@dataclass(frozen=True, slots=True)
class Request:
    """One skill load: which skill, in which harness, from which folder.

    `harness` is None when unknown; then `harnesses` filters do not apply.
    `home` is what `~` means in `workspaces` patterns.
    """

    skill: str
    cwd: Path
    home: Path
    harness: str | None = None


def skill_names(skill: str) -> tuple[str, ...]:
    """The names a skill answers to: `plugin:name` also answers to `name`."""
    bare = skill.rsplit(":", 1)[-1]
    return (skill,) if bare == skill else (skill, bare)


def matches_skill(context: ContextFile, skill: str) -> bool:
    """Whether a `skills` entry (a name or glob) matches the skill."""
    return any(
        fnmatchcase(name, pattern)
        for name in skill_names(skill)
        for pattern in context.skills
    )


def matches_harness(context: ContextFile, harness: str | None) -> bool:
    """Whether the context allows the harness; unknown harnesses always pass."""
    if context.harnesses is None or harness is None:
        return True
    return harness.casefold() in {h.casefold() for h in context.harnesses}


def expand_home(pattern: str, home: Path) -> Path:
    """Replace a leading `~` with the home folder."""
    if pattern == "~":
        return home
    if pattern.startswith(("~/", "~\\")):
        return home / pattern[2:]
    return Path(pattern)


def matches_workspace(context: ContextFile, cwd: Path, home: Path) -> bool:
    """Whether `cwd`, or a folder above it, matches a `workspaces` pattern.

    Patterns use `~` for the home folder and `**` for any depth. A relative
    pattern resolves against the folder that holds the context's `.agents`.
    """
    if context.workspaces is None:
        return True
    folders = (cwd, *cwd.parents)
    for raw in context.workspaces:
        pattern = expand_home(raw, home)
        if not pattern.is_absolute():
            pattern = context.root.anchor / pattern
        if any(
            folder.full_match(pattern, case_sensitive=_CASE_SENSITIVE_PATHS)
            for folder in folders
        ):
            return True
    return False


def effective(
    contexts: Iterable[ContextFile],
) -> tuple[list[ContextFile], list[Problem]]:
    """Apply name overrides: a nearer context replaces a farther one of the same name.

    Returns the survivors, farthest first, and a problem for each name that
    appears twice in one root (the first by path is kept).
    """
    chosen: dict[str, ContextFile] = {}
    problems: list[Problem] = []
    for context in sorted(contexts, key=lambda c: (c.root.rank, str(c.path))):
        current = chosen.get(context.name)
        if current is not None and current.root.rank == context.root.rank:
            problems.append(
                Problem(
                    context.path,
                    f"name '{context.name}' is also used by {current.path}; "
                    "this file is ignored",
                    Severity.ERROR,
                )
            )
            continue
        chosen[context.name] = context
    survivors = sorted(chosen.values(), key=lambda c: (c.root.rank, str(c.path)))
    return survivors, problems


def resolve(catalog: Catalog, request: Request) -> list[ContextFile]:
    """The contexts for a skill load, farthest first so later ones win."""
    survivors, _ = effective(catalog.contexts)
    return [
        context
        for context in survivors
        if context.enabled
        and matches_skill(context, request.skill)
        and matches_harness(context, request.harness)
        and matches_workspace(context, request.cwd, request.home)
    ]

"""Render resolved contexts as the text a harness adds to the conversation."""

from __future__ import annotations

import hashlib
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from skill_context.contexts.model import ContextFile

MARKER = "Skill context for"
SIZE_LIMIT = 8 * 1024
MAX_LISTED_FILES = 50


def marker(skill: str) -> str:
    """The first line of a block; the fallback instruction looks for it."""
    return f"{MARKER} {skill} (later sections win on conflict):"


def fingerprint(context: ContextFile) -> str:
    """A short hash of everything rendered for the context.

    A change to the body, description, location, or bundled files changes it.
    """
    section = _section(context, with_body=True)
    return hashlib.sha256(section.encode("utf-8")).hexdigest()[:16]


def _header(context: ContextFile) -> str:
    title = context.name
    if context.description is not None:
        title = f"{title}: {context.description}"
    lines = [
        f"--- {title}",
        f"File: {context.path}",
        f"Base directory: {context.base_directory}{os.sep}"
        "  (relative links resolve here)",
    ]
    if context.bundled_files:
        listed = list(context.bundled_files[:MAX_LISTED_FILES])
        extra = len(context.bundled_files) - len(listed)
        if extra > 0:
            listed.append(f"and {extra} more")
        lines.append(f"Bundled files: {', '.join(listed)}")
    return "\n".join(lines)


def _section(context: ContextFile, *, with_body: bool) -> str:
    header = _header(context)
    if with_body:
        return f"{header}\n\n{context.body.strip()}"
    return (
        f"{header}\n\n(Body omitted: the context is over the size limit. "
        "Read the file before you follow the skill.)"
    )


def _compact(context: ContextFile) -> str:
    return (
        f"--- {context.name}\nFile: {context.path}\n\n(Omitted: over the size "
        "limit. Read the file before you follow the skill.)"
    )


def _size(text: str) -> int:
    return len(text.encode("utf-8"))


def render(skill: str, contexts: Sequence[ContextFile], limit: int = SIZE_LIMIT) -> str:
    """One block for the skill, farthest context first, at most `limit` bytes.

    Over the limit, sections shrink from the farthest context first: the body
    goes, then the header shrinks to the name and file, then the section is
    dropped and counted in a closing note. The nearest context keeps the most.
    """
    if not contexts:
        return ""
    count = len(contexts)
    # Level per context: 0 full, 1 header only, 2 name and file, 3 dropped.
    levels = [0] * count
    for target in (1, 2, 3):
        for index in range(count):
            if _size(_join(skill, contexts, levels)) <= limit:
                return _join(skill, contexts, levels)
            levels[index] = target
    return _truncate(_join(skill, contexts, levels), limit)


def _join(skill: str, contexts: Sequence[ContextFile], levels: Sequence[int]) -> str:
    sections: list[str] = []
    for context, level in zip(contexts, levels, strict=True):
        if level == 0:
            sections.append(_section(context, with_body=True))
        elif level == 1:
            sections.append(_section(context, with_body=False))
        elif level == 2:  # noqa: PLR2004 - the compact level
            sections.append(_compact(context))
    dropped = levels.count(3)
    if dropped:
        sections.append(
            f"({dropped} more contexts omitted over the size limit; run "
            f"`skill-context resolve {skill}` to see them.)"
        )
    return "\n\n".join([marker(skill), *sections])


def _truncate(text: str, limit: int) -> str:
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")

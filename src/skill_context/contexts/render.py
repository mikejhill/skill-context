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
    """A short hash of the body, so an edited context is injected again."""
    return hashlib.sha256(context.body.encode("utf-8")).hexdigest()[:16]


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


def _size(text: str) -> int:
    return len(text.encode("utf-8"))


def render(skill: str, contexts: Sequence[ContextFile], limit: int = SIZE_LIMIT) -> str:
    """One block for the skill, farthest context first.

    When the block would pass `limit` bytes, bodies are kept from the nearest
    context back while they fit; the rest show only their header, which names
    the file to read.
    """
    if not contexts:
        return ""
    keep = [True] * len(contexts)
    used = _size(marker(skill)) + sum(
        _size(_section(c, with_body=False)) + 2 for c in contexts
    )
    if _size(_join(skill, contexts, keep)) > limit:
        for index in range(len(contexts) - 1, -1, -1):
            full = _size(_section(contexts[index], with_body=True))
            short = _size(_section(contexts[index], with_body=False))
            if used - short + full <= limit:
                used += full - short
            else:
                keep[index] = False
    return _join(skill, contexts, keep)


def _join(skill: str, contexts: Sequence[ContextFile], keep: Sequence[bool]) -> str:
    sections = [_section(c, with_body=k) for c, k in zip(contexts, keep, strict=True)]
    return "\n\n".join([marker(skill), *sections])

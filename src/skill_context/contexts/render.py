"""Render resolved contexts as the text a harness adds to the conversation."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from skill_context._version import VERSION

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


@dataclass(frozen=True, slots=True)
class Rendered:
    """A rendered block, the contexts it names, and those it shows in full."""

    text: str
    included: tuple[ContextFile, ...]
    complete: tuple[ContextFile, ...] = ()


_DROPPED = 3


def _omitted_note(skill: str, dropped: int, harness: str | None) -> str:
    scope = f" --harness {harness}" if harness is not None else ""
    example = "" if VERSION == "0.0.0" else f", such as `uvx skill-context@{VERSION}`"
    return (
        f"({dropped} more contexts omitted over the size limit. List every "
        f"matching file with `skill-context resolve {skill}{scope} --json`, run "
        f"the way the hooks run it{example}, and read them.)"
    )


def render(
    skill: str,
    contexts: Sequence[ContextFile],
    limit: int = SIZE_LIMIT,
    harness: str | None = None,
) -> Rendered:
    """One block for the skill, farthest context first, at most `limit` bytes.

    Over the limit, the farthest context shrinks first, step by step (body
    gone, then only its name and file, then dropped and counted in a closing
    note), before the next nearer one is touched. The nearest keeps the most.
    """
    if not contexts:
        return Rendered("", ())
    variants = [
        (
            _section(c, with_body=True),
            _section(c, with_body=False),
            _compact(c),
        )
        for c in contexts
    ]
    sizes = [tuple(_size(v) + 2 for v in options) for options in variants]
    levels = [0] * len(contexts)
    kept = _size(marker(skill)) + sum(size[0] for size in sizes)
    dropped = 0

    def total() -> int:
        note = _size(_omitted_note(skill, dropped, harness)) + 2 if dropped else 0
        return kept + note

    for index in range(len(contexts)):
        while total() > limit and levels[index] < _DROPPED:
            kept -= sizes[index][levels[index]]
            levels[index] += 1
            if levels[index] < _DROPPED:
                kept += sizes[index][levels[index]]
            else:
                dropped += 1
    sections = [variants[i][lv] for i, lv in enumerate(levels) if lv < _DROPPED]
    dropped = levels.count(_DROPPED)
    if dropped:
        sections.append(_omitted_note(skill, dropped, harness))
    text = "\n\n".join([marker(skill), *sections])
    truncated = _size(text) > limit
    if truncated:
        text = text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")
    paired = list(zip(contexts, levels, strict=True))
    included = tuple(c for c, lv in paired if lv < _DROPPED)
    complete = () if truncated else tuple(c for c, lv in paired if lv == 0)
    return Rendered(text, included, complete)

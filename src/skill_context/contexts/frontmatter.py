"""Parse and validate the YAML frontmatter of a context file."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING

import yaml

from skill_context.contexts.model import ContextFile, Problem, Severity
from skill_context.exceptions import ContextFileError

if TYPE_CHECKING:
    from pathlib import Path

    from skill_context.contexts.model import ContextRoot

KNOWN_FIELDS = frozenset(
    {"name", "skills", "description", "harnesses", "workspaces", "enabled", "metadata"}
)
_FENCE = "---"
_CLOSERS = frozenset({"---", "..."})


@dataclass(frozen=True, slots=True)
class Document:
    """A Markdown file split into frontmatter and body."""

    frontmatter: Mapping[str, object] | None
    body: str


def split(text: str) -> Document:
    """Split `text` into its YAML frontmatter mapping and the body after it.

    Raises:
        ContextFileError: The frontmatter is unterminated, is not valid YAML,
            or is not a mapping.
    """
    lines = text.lstrip("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].rstrip() != _FENCE:
        return Document(None, text)
    for index, line in enumerate(lines[1:], start=1):
        if line.rstrip() in _CLOSERS:
            raw = "".join(lines[1:index])
            body = "".join(lines[index + 1 :])
            break
    else:
        raise ContextFileError("frontmatter has no closing '---' line")
    try:
        data = yaml.safe_load(raw) if raw.strip() else {}
    except (
        yaml.YAMLError,
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
    ) as err:
        raise ContextFileError(f"frontmatter is not valid YAML: {err}") from err
    if not isinstance(data, Mapping):
        raise ContextFileError("frontmatter must be a YAML mapping")
    _require_encodable(data)
    return Document(data, body)


def _require_encodable(data: object) -> None:
    """Reject text no UTF-8 output can hold: YAML escapes can spell lone surrogates."""
    pending, visited = [data], set[int]()
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            try:
                item.encode("utf-8")
            except UnicodeEncodeError as err:
                msg = f"frontmatter has text that is not valid Unicode: {err}"
                raise ContextFileError(msg) from err
        elif isinstance(item, Mapping | list | tuple | set) and id(item) not in visited:
            visited.add(id(item))
            if isinstance(item, Mapping):
                pending.extend(item.keys())
                pending.extend(item.values())
            else:
                pending.extend(item)


def declares_context(frontmatter: Mapping[str, object] | None) -> bool:
    """Whether a loose Markdown file opts in by naming both `name` and `skills`."""
    return frontmatter is not None and "name" in frontmatter and "skills" in frontmatter


@dataclass(frozen=True, slots=True)
class Parsed:
    """The result of building a context from a file's frontmatter."""

    context: ContextFile | None
    problems: tuple[Problem, ...]


class ContextBuilder:
    """Turn a file's frontmatter into a validated `ContextFile`."""

    def __init__(self, path: Path, root: ContextRoot) -> None:
        self._path = path
        self._root = root
        self._problems: list[Problem] = []

    def build(self, document: Document, bundled_files: tuple[str, ...] = ()) -> Parsed:
        """Validate every field; return a context only when nothing is an error."""
        data = document.frontmatter or {}
        for key in sorted(set(data) - KNOWN_FIELDS, key=str):
            self._warn(f"unknown frontmatter field '{key}' is ignored")
        name = self._required_text(data, "name")
        skills = self._patterns(data, "skills", required=True)
        description = self._optional_text(data, "description")
        harnesses = self._patterns(data, "harnesses", required=False)
        workspaces = self._patterns(data, "workspaces", required=False)
        enabled = self._flag(data, "enabled")
        metadata = self._mapping(data, "metadata")
        if any(p.severity is Severity.ERROR for p in self._problems):
            return Parsed(None, tuple(self._problems))
        context = ContextFile(
            name=name or "",
            skills=skills or (),
            body=document.body,
            path=self._path,
            root=self._root,
            description=description,
            harnesses=harnesses,
            workspaces=workspaces,
            enabled=enabled,
            metadata=metadata,
            bundled_files=bundled_files,
        )
        return Parsed(context, tuple(self._problems))

    def _error(self, message: str) -> None:
        self._problems.append(Problem(self._path, message))

    def _warn(self, message: str) -> None:
        self._problems.append(Problem(self._path, message, Severity.WARNING))

    def _required_text(self, data: Mapping[str, object], key: str) -> str | None:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            self._error(f"'{key}' must be a non-empty string")
            return None
        return value.strip()

    def _optional_text(self, data: Mapping[str, object], key: str) -> str | None:
        if key not in data or data[key] is None:
            return None
        value = data[key]
        if not isinstance(value, str):
            self._error(f"'{key}' must be a string")
            return None
        return value.strip() or None

    def _patterns(
        self, data: Mapping[str, object], key: str, *, required: bool
    ) -> tuple[str, ...] | None:
        if key not in data or data[key] is None:
            if required:
                self._error(f"'{key}' is required")
            return None
        value = data[key]
        items = [value] if isinstance(value, str) else value
        if (
            not isinstance(items, list)
            or not items
            or not all(isinstance(item, str) and item.strip() for item in items)
        ):
            self._error(f"'{key}' must be a non-empty string or list of strings")
            return None
        return tuple(str(item).strip() for item in items)

    def _flag(self, data: Mapping[str, object], key: str) -> bool:
        value = data.get(key, True)
        if not isinstance(value, bool):
            self._error(f"'{key}' must be true or false")
            return True
        return value

    def _mapping(self, data: Mapping[str, object], key: str) -> Mapping[str, object]:
        value = data.get(key)
        if value is None:
            return {}
        if not isinstance(value, Mapping):
            self._error(f"'{key}' must be a mapping")
            return {}
        try:
            return _Plain().mapping(value)
        except ValueError as err:
            self._error(f"'{key}' {err}")
            return {}


MAX_METADATA_DEPTH = 32
MAX_METADATA_NODES = 10_000


class _Plain:
    """Copy YAML metadata into JSON-compatible values, refusing cycles and bombs."""

    def __init__(self) -> None:
        self._nodes = 0

    def mapping(
        self, value: Mapping[object, object], depth: int = 0
    ) -> dict[str, object]:
        """Copy a mapping, with string keys."""
        return {str(k): self.copy(v, depth + 1) for k, v in value.items()}

    def copy(self, value: object, depth: int = 0) -> object:
        self._nodes += 1
        if depth > MAX_METADATA_DEPTH or self._nodes > MAX_METADATA_NODES:
            raise ValueError("is nested too deeply, cyclic, or too large")
        if isinstance(value, Mapping):
            return self.mapping(value, depth)
        if isinstance(value, list | tuple | set):
            return [self.copy(v, depth + 1) for v in value]
        if isinstance(value, date | datetime):
            return value.isoformat()
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)
        if value is None or isinstance(value, str | int | float | bool):
            return value
        return str(value)

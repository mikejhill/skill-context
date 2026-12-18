"""Value types shared by discovery, resolution, and rendering."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class ContextRoot:
    """A `.agents/context` folder and where it sits in the precedence order.

    Attributes:
        path: The `.agents/context` folder.
        anchor: The folder that holds `.agents` (the home or a project folder).
            Relative `workspaces` patterns resolve against it.
        rank: 0 for the farthest root (home); larger is nearer the working
            directory. A nearer context wins over a farther one.
        confined: Links may not lead outside the root. True for project
            roots, so a repository cannot pull in files from elsewhere;
            False for the home root, whose links the user made.
    """

    path: Path
    anchor: Path
    rank: int
    confined: bool = True


@dataclass(frozen=True, slots=True)
class ContextFile:
    """One context: a single Markdown file, or a bundle's `CONTEXT.md`."""

    name: str
    skills: tuple[str, ...]
    body: str
    path: Path
    root: ContextRoot
    description: str | None = None
    harnesses: tuple[str, ...] | None = None
    workspaces: tuple[str, ...] | None = None
    enabled: bool = True
    metadata: Mapping[str, object] = field(default_factory=dict)
    bundled_files: tuple[str, ...] = ()

    @property
    def base_directory(self) -> Path:
        """The folder its relative links resolve against."""
        return self.path.parent


class Severity(StrEnum):
    """How serious a problem with a context file is."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class Problem:
    """Something wrong with a context file, reported by `check`."""

    path: Path
    message: str
    severity: Severity = Severity.ERROR

    @override
    def __str__(self) -> str:
        """Format as `path: severity: message`."""
        return f"{self.path}: {self.severity}: {self.message}"


@dataclass(frozen=True, slots=True)
class Catalog:
    """Every context found under the roots, with the problems met on the way."""

    roots: tuple[ContextRoot, ...]
    contexts: tuple[ContextFile, ...]
    problems: tuple[Problem, ...]

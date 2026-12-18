"""Find context roots and the context files under them."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.frontmatter import (
    ContextBuilder,
    Document,
    Parsed,
    declares_context,
    split,
)
from skill_context.contexts.model import (
    Catalog,
    ContextFile,
    ContextRoot,
    Problem,
    Severity,
)
from skill_context.exceptions import ContextFileError

if TYPE_CHECKING:
    from collections.abc import Mapping

CONTEXT_DIR = Path(".agents") / "context"
BUNDLE_ENTRY = "CONTEXT.md"
MAX_DEPTH = 8
# Top-level `name:` and `skills:` keys: a loose file whose frontmatter fails to
# parse is reported only when it was evidently meant to be a context.
_NAME_KEY = re.compile(r"^name[ \t]*:", re.MULTILINE)
_SKILLS_KEY = re.compile(r"^skills[ \t]*:", re.MULTILINE)
MAX_BUNDLED_FILES = 200


def project_chain(cwd: Path) -> list[Path]:
    """Folders from the repository root (or `cwd` outside a repository) to `cwd`.

    The repository root is the nearest ancestor of `cwd` that holds `.git`.
    """
    chain: list[Path] = []
    for folder in (cwd, *cwd.parents):
        chain.append(folder)
        if (folder / ".git").exists():
            return chain[::-1]
    return [cwd]


def env_folder(env: Mapping[str, str], key: str, fallback: Path) -> Path:
    """The folder an environment variable names, or `fallback` when unset or empty."""
    value = env.get(key, "")
    return Path(value).expanduser() if value != "" else fallback


def _key(path: Path) -> str:
    return os.path.normcase(str(path))


def find_roots(cwd: Path, home: Path) -> tuple[ContextRoot, ...]:
    """Every existing context root, farthest (home) first, nearest (`cwd`) last."""
    anchors = [home, *(f for f in project_chain(cwd) if _key(f) != _key(home))]
    roots: list[ContextRoot] = []
    for anchor in anchors:
        path = anchor / CONTEXT_DIR
        if path.is_dir():
            confined = _key(anchor) != _key(home)
            roots.append(
                ContextRoot(
                    path=path, anchor=anchor, rank=len(roots), confined=confined
                )
            )
    return tuple(roots)


class Scanner:
    """Read every context file under one root."""

    def __init__(self, root: ContextRoot) -> None:
        self._root = root
        self._contexts: list[ContextFile] = []
        self._problems: list[Problem] = []
        self._visited: set[str] = set()
        self._boundary = root.path.resolve() if root.confined else None

    def _inside(self, path: Path) -> bool:
        """Whether `path` resolves inside the root, when the root is confined."""
        if self._boundary is None:
            return True
        return path.resolve().is_relative_to(self._boundary)

    def _outside(self, path: Path) -> bool:
        if self._inside(path):
            return False
        self._problems.append(
            Problem(
                path,
                "links outside the project's context folder; ignored",
                Severity.WARNING,
            )
        )
        return True

    def scan(self) -> tuple[list[ContextFile], list[Problem]]:
        """Walk the root; a folder with `CONTEXT.md` is a bundle and ends the walk."""
        self._walk(self._root.path, depth=0)
        return self._contexts, self._problems

    def _walk(self, folder: Path, depth: int) -> None:
        real = _key(folder.resolve())
        if real in self._visited or self._outside(folder):
            return
        if depth > MAX_DEPTH:
            self._problems.append(
                Problem(
                    folder,
                    f"nested deeper than {MAX_DEPTH} folders; not searched",
                    Severity.WARNING,
                )
            )
            return
        self._visited.add(real)
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name)
        except OSError as err:
            self._problems.append(Problem(folder, f"cannot list folder: {err}"))
            return
        # Match the entry's exact spelling, so a loose `context.md` is not a
        # bundle on a case-insensitive file system either.
        # An entry linking out of a confined root is ignored, not a bundle.
        if depth > 0 and any(
            e.name == BUNDLE_ENTRY and e.is_file() and self._inside(e) for e in entries
        ):
            self._read_bundle(folder, depth)
            return
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                self._walk(entry, depth + 1)
            elif (
                entry.suffix.lower() == ".md"
                and entry.is_file()
                and not self._outside(entry)
            ):
                self._read_single(entry)

    def _read_single(self, path: Path) -> None:
        document = self._load(path, loose=True)
        if document is None or not declares_context(document.frontmatter):
            return
        self._add(ContextBuilder(path, self._root).build(document))

    def _read_bundle(self, folder: Path, depth: int) -> None:
        path = folder / BUNDLE_ENTRY
        document = self._load(path)
        if document is None:
            return
        if document.frontmatter is None:
            self._problems.append(Problem(path, "bundle entry has no frontmatter"))
            return
        bundled = tuple(
            f
            for f in _bundled_files(folder, MAX_DEPTH - depth, self._problems)
            if not self._outside(folder / f)
        )
        self._add(ContextBuilder(path, self._root).build(document, bundled))

    def _load(self, path: Path, *, loose: bool = False) -> Document | None:
        """Read and split a file; a loose file reports only if it looks declared."""
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as err:
            self._problems.append(Problem(path, f"cannot read file: {err}"))
            return None
        try:
            return split(text)
        except ContextFileError as err:
            if not loose or _looks_declared(text):
                self._problems.append(Problem(path, str(err)))
        return None

    def _add(self, parsed: Parsed) -> None:
        self._problems.extend(parsed.problems)
        if parsed.context is not None:
            self._contexts.append(parsed.context)


def _looks_declared(text: str) -> bool:
    """Whether unparsable frontmatter still names top-level `name` and `skills`.

    Only the frontmatter counts: the lines between the fences, or, with no
    closing fence, the lines up to the first blank line.
    """
    lines = text.lstrip("\ufeff").splitlines()[1:]
    closers = [i for i, line in enumerate(lines) if line.rstrip() in {"---", "..."}]
    if closers:
        region = lines[: closers[0]]
    else:
        blank = [i for i, line in enumerate(lines) if not line.strip()]
        region = lines[: blank[0]] if blank else lines
    head = "\n".join(region)
    return bool(_NAME_KEY.search(head) and _SKILLS_KEY.search(head))


def _bundled_files(
    folder: Path, budget: int, problems: list[Problem]
) -> tuple[str, ...]:
    """Files under a bundle, at most `budget` folders below it."""
    files: list[str] = []
    for current, dirs, names in os.walk(folder):
        base = Path(current)
        kept = sorted(d for d in dirs if not d.startswith("."))
        if len(base.relative_to(folder).parts) >= budget:
            problems.extend(
                Problem(
                    base / d,
                    f"nested deeper than {MAX_DEPTH} folders; not searched",
                    Severity.WARNING,
                )
                for d in kept
            )
            kept = []
        dirs[:] = kept
        for name in sorted(names):
            if name.startswith("."):
                continue
            relative = (base / name).relative_to(folder).as_posix()
            if relative != BUNDLE_ENTRY:
                files.append(relative)
        if len(files) >= MAX_BUNDLED_FILES:
            break
    return tuple(sorted(files)[:MAX_BUNDLED_FILES])


def _strictly_inside(path: Path, anchor: Path) -> bool:
    """Whether `path` resolves below `anchor`, never to it or above it."""
    resolved, base = path.resolve(), anchor.resolve()
    return resolved != base and resolved.is_relative_to(base)


def discover(cwd: Path, home: Path) -> Catalog:
    """Scan every root that applies to `cwd`."""
    contexts: list[ContextFile] = []
    problems: list[Problem] = []
    roots: list[ContextRoot] = []
    for root in find_roots(cwd, home):
        if root.confined and not _strictly_inside(root.path, root.anchor):
            problems.append(
                Problem(
                    root.path,
                    "the context folder links outside its project; ignored",
                    Severity.WARNING,
                )
            )
            continue
        roots.append(root)
        found, issues = Scanner(root).scan()
        contexts.extend(found)
        problems.extend(issues)
    return Catalog(
        roots=tuple(roots), contexts=tuple(contexts), problems=tuple(problems)
    )

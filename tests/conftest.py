from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest


@dataclass
class Workspace:
    """A fake home and repository on disk."""

    root: Path

    @property
    def home(self) -> Path:
        return self.root / "home"

    @property
    def repo(self) -> Path:
        return self.root / "repo"

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def context(
        self, where: str, relative: str, frontmatter: str, body: str = ""
    ) -> Path:
        base = "home" if where == "home" else where
        return self.write(
            f"{base}/.agents/context/{relative}", f"---\n{frontmatter}\n---\n{body}"
        )

    def skill(self, name: str, where: str = "home") -> Path:
        return self.write(f"{where}/.agents/skills/{name}/SKILL.md", f"# {name}\n")


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    workspace = Workspace(tmp_path.resolve())
    workspace.home.mkdir()
    (workspace.repo / ".git").mkdir(parents=True)
    return workspace

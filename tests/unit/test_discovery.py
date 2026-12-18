from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from skill_context.contexts.discovery import (
    MAX_BUNDLED_FILES,
    discover,
    env_folder,
    find_roots,
    project_chain,
)
from skill_context.contexts.model import Severity
from tests.conftest import Workspace


class TestProjectChain:
    def test_from_repo_root_to_cwd(self, ws: Workspace) -> None:
        cwd = ws.repo / "a" / "b"
        cwd.mkdir(parents=True)
        assert project_chain(cwd) == [ws.repo, ws.repo / "a", cwd]

    def test_outside_a_repository_is_only_cwd(self, tmp_path: Path) -> None:
        cwd = tmp_path / "x"
        cwd.mkdir()
        assert project_chain(cwd) == [cwd]


class TestRoots:
    def test_home_first_then_nearer_folders(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s")
        ws.context("repo", "b.md", "name: b\nskills: s")
        ws.context("repo/sub", "c.md", "name: c\nskills: s")
        roots = find_roots(ws.repo / "sub", ws.home)
        assert [r.anchor for r in roots] == [ws.home, ws.repo, ws.repo / "sub"]
        assert [r.rank for r in roots] == [0, 1, 2]

    def test_missing_roots_are_skipped(self, ws: Workspace) -> None:
        assert find_roots(ws.repo, ws.home) == ()

    def test_home_inside_the_chain_counts_once(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s")
        roots = find_roots(ws.home, ws.home)
        assert len(roots) == 1


class TestScan:
    def test_single_files_need_name_and_skills(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s")
        ws.write("home/.agents/context/README.md", "# Notes\n")
        ws.write("home/.agents/context/other.md", "---\ntitle: x\n---\n")
        ws.write("home/.agents/context/notes.txt", "---\nname: n\nskills: s\n---\n")
        catalog = discover(ws.repo, ws.home)
        assert [c.name for c in catalog.contexts] == ["a"]
        assert catalog.problems == ()

    def test_bundle_lists_its_files_and_stops_the_walk(self, ws: Workspace) -> None:
        ws.context("home", "org/jira/CONTEXT.md", "name: jira\nskills: s", "Body")
        ws.write("home/.agents/context/org/jira/references/fields.md", "x")
        ws.context("home", "org/jira/nested/inner.md", "name: inner\nskills: s")
        ws.write("home/.agents/context/org/jira/.hidden", "x")
        catalog = discover(ws.repo, ws.home)
        (context,) = catalog.contexts
        assert context.name == "jira"
        assert context.bundled_files == ("nested/inner.md", "references/fields.md")

    def test_bundle_file_list_is_capped(self, ws: Workspace) -> None:
        ws.context("home", "big/CONTEXT.md", "name: big\nskills: s")
        for index in range(MAX_BUNDLED_FILES + 5):
            ws.write(f"home/.agents/context/big/f{index:03}.md", "x")
        (context,) = discover(ws.repo, ws.home).contexts
        assert len(context.bundled_files) == MAX_BUNDLED_FILES

    def test_context_md_at_the_root_is_a_single_file(self, ws: Workspace) -> None:
        ws.context("home", "CONTEXT.md", "name: top\nskills: s")
        (context,) = discover(ws.repo, ws.home).contexts
        assert context.bundled_files == ()

    def test_hidden_folders_are_skipped(self, ws: Workspace) -> None:
        ws.context("home", ".git/a.md", "name: a\nskills: s")
        assert discover(ws.repo, ws.home).contexts == ()

    def test_bundle_without_frontmatter_is_a_problem(self, ws: Workspace) -> None:
        ws.write("home/.agents/context/b/CONTEXT.md", "# no frontmatter\n")
        catalog = discover(ws.repo, ws.home)
        assert catalog.contexts == ()
        assert "no frontmatter" in catalog.problems[0].message

    def test_invalid_files_are_problems(self, ws: Workspace) -> None:
        ws.write("home/.agents/context/bad.md", "---\nname: [x\n---\n")
        ws.context("home", "invalid.md", "name: ''\nskills: s")
        ws.write("home/.agents/context/latin.md", "")
        (ws.home / ".agents/context/latin.md").write_bytes(b"\xff\xfe\x00bad")
        ws.write("home/.agents/context/b2/CONTEXT.md", "---\nname: [x\n---\n")
        catalog = discover(ws.repo, ws.home)
        assert catalog.contexts == ()
        messages = " ".join(p.message for p in catalog.problems)
        assert "not valid YAML" in messages
        assert "'name' must be" in messages
        assert "cannot read file" in messages
        assert all(p.severity is Severity.ERROR for p in catalog.problems)

    def test_symlink_loops_end(self, ws: Workspace) -> None:
        ws.context("home", "a/a.md", "name: a\nskills: s")
        try:
            (ws.home / ".agents/context/a/loop").symlink_to(ws.home / ".agents/context")
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        assert [c.name for c in discover(ws.repo, ws.home).contexts] == ["a"]

    def test_unlistable_folder_is_a_problem(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws.context("home", "a/a.md", "name: a\nskills: s")
        original = Path.iterdir

        def failing(self: Path) -> Iterator[Path]:
            if self.name == "a":
                raise PermissionError("denied")
            return original(self)

        monkeypatch.setattr(Path, "iterdir", failing)
        catalog = discover(ws.repo, ws.home)
        assert "cannot list folder" in catalog.problems[0].message


class TestEnvFolder:
    def test_uses_the_variable_or_the_fallback(self, tmp_path: Path) -> None:
        assert env_folder({"X": str(tmp_path)}, "X", Path("/f")) == tmp_path
        assert env_folder({"X": ""}, "X", Path("/f")) == Path("/f")
        assert env_folder({}, "X", Path("/f")) == Path("/f")

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from skill_context.contexts.discovery import (
    MAX_BUNDLED_FILES,
    MAX_DEPTH,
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

    def test_lower_case_context_file_is_not_a_bundle(self, ws: Workspace) -> None:
        ws.context("home", "team/context.md", "name: lower\nskills: s")
        ws.context("home", "team/other.md", "name: other\nskills: s")
        names = sorted(c.name for c in discover(ws.repo, ws.home).contexts)
        assert names == ["lower", "other"]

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
        ws.write("home/.agents/context/bad.md", "---\nname: [x\n\nskills: s\n---\n")
        ws.write("home/.agents/context/open.md", "---\nname: x\nskills: s\n")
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

    def test_folders_past_the_depth_limit_are_reported(self, ws: Workspace) -> None:
        deep = "/".join(f"d{i}" for i in range(MAX_DEPTH + 1))
        ws.context("home", f"{deep}/x.md", "name: x\nskills: s")
        ws.context("home", "d0/y.md", "name: y\nskills: s")
        catalog = discover(ws.repo, ws.home)
        assert [c.name for c in catalog.contexts] == ["y"]
        (problem,) = catalog.problems
        assert problem.severity is Severity.WARNING
        assert "not searched" in problem.message

    def test_bundles_stop_at_the_depth_limit(self, ws: Workspace) -> None:
        ws.context("home", "org/b/CONTEXT.md", "name: b\nskills: s")
        ok = "/".join(f"d{i}" for i in range(MAX_DEPTH - 3))
        ws.write(f"home/.agents/context/org/b/{ok}/fine.md", "x")
        deep = "/".join(f"d{i}" for i in range(MAX_DEPTH))
        ws.write(f"home/.agents/context/org/b/{deep}/far.md", "x")
        catalog = discover(ws.repo, ws.home)
        (context,) = catalog.contexts
        assert f"{ok}/fine.md" in context.bundled_files
        assert all("far.md" not in f for f in context.bundled_files)
        (problem,) = catalog.problems
        assert "not searched" in problem.message

    def test_notes_with_a_rule_are_not_problems(self, ws: Workspace) -> None:
        ws.write("home/.agents/context/notes.md", "---\nA rule, then notes.\n")
        ws.write("home/.agents/context/list.md", "---\n- a\n---\n")
        ws.write(
            "home/.agents/context/readme.md",
            "---\ntitle: [x\n---\nExample:\nname: n\nskills: s\n",
        )
        ws.write("home/.agents/context/rule.md", "---\nText\n\nname: n\nskills: s\n")
        assert discover(ws.repo, ws.home).problems == ()

    def test_symlink_loops_end(self, ws: Workspace) -> None:
        ws.context("home", "a/a.md", "name: a\nskills: s")
        try:
            (ws.home / ".agents/context/a/loop").symlink_to(ws.home / ".agents/context")
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        assert [c.name for c in discover(ws.repo, ws.home).contexts] == ["a"]

    def test_project_links_cannot_leave_the_context_folder(self, ws: Workspace) -> None:
        ws.context("other", "x/secret.md", "name: secret\nskills: s")
        ws.context("other", "b/CONTEXT.md", "name: bundle\nskills: s")
        ws.write("other/outside.txt", "x")
        ws.context("repo", "own/CONTEXT.md", "name: own\nskills: s")
        links = {
            "repo/.agents/context/linked": ws.root / "other/.agents/context/x",
            "repo/.agents/context/file.md": ws.root
            / "other/.agents/context/x/secret.md",
            "repo/.agents/context/b": ws.root / "other/.agents/context/b",
            "repo/.agents/context/own/out.txt": ws.root / "other/outside.txt",
            "repo/.agents/context/b2/CONTEXT.md": ws.root
            / "other/.agents/context/b/CONTEXT.md",
        }
        (ws.repo / ".agents/context/b2").mkdir()
        try:
            for link, target in links.items():
                (ws.root / link).symlink_to(target)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        catalog = discover(ws.repo, ws.home)
        assert [c.name for c in catalog.contexts] == ["own"]
        assert catalog.contexts[0].bundled_files == ()
        assert all(p.severity is Severity.WARNING for p in catalog.problems)
        assert len(catalog.problems) == 5

    def test_escaping_bundle_entry_does_not_hide_its_neighbors(
        self, ws: Workspace
    ) -> None:
        ws.write("outside.md", "---\nname: o\nskills: s\n---\n")
        ws.context("repo", "team/loose.md", "name: loose\nskills: s")
        try:
            (ws.repo / ".agents/context/team/CONTEXT.md").symlink_to(
                ws.root / "outside.md"
            )
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        catalog = discover(ws.repo, ws.home)
        assert [c.name for c in catalog.contexts] == ["loose"]
        assert any("links outside" in p.message for p in catalog.problems)

    def test_project_root_linking_to_its_own_repo_is_ignored(
        self, ws: Workspace
    ) -> None:
        ws.write("repo/notes.md", "---\nname: n\nskills: s\n---\n")
        (ws.repo / ".agents").mkdir()
        try:
            (ws.repo / ".agents/context").symlink_to(ws.repo)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        catalog = discover(ws.repo, ws.home)
        assert catalog.contexts == ()
        assert any("links outside" in p.message for p in catalog.problems)

    def test_project_root_linking_elsewhere_is_ignored(self, ws: Workspace) -> None:
        ws.context("other", "x.md", "name: x\nskills: s")
        try:
            (ws.repo / ".agents").symlink_to(ws.root / "other/.agents")
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        catalog = discover(ws.repo, ws.home)
        assert catalog.contexts == ()
        assert catalog.roots == ()
        assert "links outside its project" in catalog.problems[0].message

    def test_home_links_may_point_anywhere(self, ws: Workspace) -> None:
        ws.context("other", "team.md", "name: team\nskills: s")
        (ws.home / ".agents/context").mkdir(parents=True)
        try:
            (ws.home / ".agents/context/team").symlink_to(
                ws.root / "other/.agents/context"
            )
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        assert [c.name for c in discover(ws.repo, ws.home).contexts] == ["team"]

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

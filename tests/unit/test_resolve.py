from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from skill_context.contexts.discovery import discover
from skill_context.contexts.model import ContextFile, ContextRoot, Severity
from skill_context.contexts.resolve import (
    Request,
    effective,
    matches_harness,
    matches_skill,
    matches_workspace,
    resolve,
    skill_names,
)
from tests.conftest import Workspace

HOME = Path("/home/u")
ROOT = ContextRoot(path=HOME / ".agents/context", anchor=HOME, rank=0)


BASE = ContextFile(name="c", skills=("s",), body="", path=ROOT.path / "c.md", root=ROOT)


def context(**fields: Any) -> ContextFile:  # noqa: ANN401 - forwards dataclass fields
    return replace(BASE, **fields)


class TestSkill:
    def test_plugin_prefix_also_matches_the_bare_name(self) -> None:
        assert skill_names("plug:java") == ("plug:java", "java")
        assert skill_names("java") == ("java",)
        assert matches_skill(context(skills=("java",)), "plug:java")

    @pytest.mark.parametrize(
        ("patterns", "skill", "expected"),
        [
            (("java-*",), "java-development", True),
            (("java-*",), "javascript", False),
            (("*",), "anything", True),
            (("Java",), "java", False),
            (("a", "b"), "b", True),
        ],
    )
    def test_globs(self, patterns: tuple[str, ...], skill: str, expected: bool) -> None:
        assert matches_skill(context(skills=patterns), skill) is expected


class TestHarness:
    def test_unset_or_unknown_passes(self) -> None:
        assert matches_harness(context(), "codex")
        assert matches_harness(context(harnesses=("claude",)), None)

    def test_filters_case_insensitively(self) -> None:
        assert matches_harness(context(harnesses=("Claude",)), "claude")
        assert not matches_harness(context(harnesses=("claude",)), "codex")


class TestWorkspace:
    def test_unset_passes(self) -> None:
        assert matches_workspace(context(), Path("/x"), HOME)

    def test_home_pattern_matches_cwd_or_an_ancestor(self) -> None:
        ctx = context(workspaces=("~/work/*",))
        assert matches_workspace(ctx, HOME / "work/acme", HOME)
        assert matches_workspace(ctx, HOME / "work/acme/src/deep", HOME)
        assert not matches_workspace(ctx, HOME / "play/acme", HOME)
        assert not matches_workspace(ctx, HOME / "work", HOME)

    def test_double_star_and_absolute(self) -> None:
        ctx = context(workspaces=("/srv/**/acme",))
        assert matches_workspace(ctx, Path("/srv/a/b/acme/x"), HOME)
        assert not matches_workspace(ctx, Path("/srv/a/b/other"), HOME)

    def test_relative_pattern_resolves_against_the_anchor(self) -> None:
        ctx = context(workspaces=("work/acme",))
        assert matches_workspace(ctx, HOME / "work/acme", HOME)

    def test_bare_home_and_literal_anchors(self) -> None:
        assert matches_workspace(context(workspaces=("~",)), HOME, HOME)
        assert not matches_workspace(context(workspaces=("~",)), Path("/x"), HOME)
        odd = Path("/srv/app[dev]")
        root = ContextRoot(path=odd / ".agents/context", anchor=odd, rank=1)
        ctx = context(workspaces=("lib",), root=root)
        assert matches_workspace(ctx, odd / "lib", HOME)
        assert not matches_workspace(ctx, odd, HOME)
        assert matches_workspace(context(workspaces=(".",), root=root), odd / "x", HOME)
        assert not matches_workspace(
            context(workspaces=("~/a",)), Path("/elsewhere/a"), HOME
        )


class TestEffective:
    def test_nearer_replaces_farther_by_name(self) -> None:
        near_root = ContextRoot(
            path=Path("/r/.agents/context"), anchor=Path("/r"), rank=1
        )
        far = context(name="x", body="far")
        near = context(
            name="x", body="near", root=near_root, path=near_root.path / "x.md"
        )
        other = context(name="y")
        survivors, problems = effective([near, far, other])
        assert [c.body for c in survivors if c.name == "x"] == ["near"]
        assert survivors[-1] is near
        assert problems == []

    def test_same_root_duplicates_keep_the_first_by_path(self) -> None:
        first = context(name="x", path=ROOT.path / "a.md")
        second = context(name="x", path=ROOT.path / "b.md")
        survivors, problems = effective([second, first])
        assert survivors == [first]
        assert problems[0].path == second.path
        assert problems[0].severity is Severity.ERROR


class TestResolve:
    def test_filters_and_orders_farthest_first(self, ws: Workspace) -> None:
        ws.context("home", "org.md", "name: org\nskills: java-*", "org")
        ws.context("repo", "repo.md", "name: repo\nskills: [java-development]", "repo")
        ws.context("home", "other.md", "name: other\nskills: python-*")
        ws.context("home", "off.md", "name: off\nskills: '*'\nenabled: false")
        ws.context("home", "codex.md", "name: cx\nskills: '*'\nharnesses: codex")
        catalog = discover(ws.repo, ws.home)
        request = Request("java-development", ws.repo, ws.home, "claude")
        assert [c.name for c in resolve(catalog, request)] == ["org", "repo"]

    def test_disabled_nearer_context_turns_off_a_farther_one(
        self, ws: Workspace
    ) -> None:
        ws.context("home", "org.md", "name: org\nskills: s", "org")
        ws.context("repo", "org.md", "name: org\nskills: s\nenabled: false")
        catalog = discover(ws.repo, ws.home)
        assert resolve(catalog, Request("s", ws.repo, ws.home)) == []

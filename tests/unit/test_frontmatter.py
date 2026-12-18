from __future__ import annotations

from pathlib import Path

import pytest

from skill_context.contexts.frontmatter import (
    ContextBuilder,
    Parsed,
    declares_context,
    split,
)
from skill_context.contexts.model import ContextRoot, Severity
from skill_context.exceptions import ContextFileError

ROOT = ContextRoot(path=Path("/r/.agents/context"), anchor=Path("/r"), rank=0)
PATH = Path("/r/.agents/context/a.md")


def build(text: str) -> Parsed:
    return ContextBuilder(PATH, ROOT).build(split(text))


class TestSplit:
    def test_without_frontmatter_keeps_the_text(self) -> None:
        document = split("# Title\n")
        assert document.frontmatter is None
        assert document.body == "# Title\n"

    def test_reads_mapping_and_body(self) -> None:
        document = split("---\nname: x\n---\nbody\n")
        assert document.frontmatter == {"name": "x"}
        assert document.body == "body\n"

    def test_accepts_dots_as_closer_and_a_bom(self) -> None:
        document = split("\ufeff---\nname: x\n...\nbody")
        assert document.frontmatter == {"name": "x"}
        assert document.body == "body"

    def test_empty_frontmatter_is_an_empty_mapping(self) -> None:
        assert split("---\n---\nbody").frontmatter == {}

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("---\nname: x\n", "no closing"),
            ("---\nname: [x\n---\n", "not valid YAML"),
            ("---\n- a\n---\n", "must be a YAML mapping"),
        ],
    )
    def test_rejects_bad_frontmatter(self, text: str, message: str) -> None:
        with pytest.raises(ContextFileError, match=message):
            split(text)

    def test_deep_nesting_is_a_file_error(self) -> None:
        text = "---\nname: x\nmetadata: " + "[" * 5000 + "]" * 5000 + "\n---\n"
        with pytest.raises(ContextFileError):
            split(text)

    @pytest.mark.parametrize(
        "text",
        [
            '---\nname: x\ndescription: "\\uD800"\n---\n',
            '---\nname: x\nmetadata: {"\\uDC00": 1}\n---\n',
            '---\nname: x\nmetadata: [[ok, "\\uD800"]]\n---\n',
        ],
    )
    def test_lone_surrogates_are_file_errors(self, text: str) -> None:
        with pytest.raises(ContextFileError, match="not valid Unicode"):
            split(text)

    def test_self_referencing_metadata_is_walked_once(self) -> None:
        document = split("---\nmetadata: &a [*a, x]\n---\n")
        assert document.frontmatter is not None

    def test_empty_file(self) -> None:
        assert split("").frontmatter is None


class TestDeclaresContext:
    def test_needs_name_and_skills(self) -> None:
        assert declares_context({"name": "a", "skills": "b"})
        assert not declares_context({"name": "a"})
        assert not declares_context(None)


class TestBuilder:
    def test_full_context(self) -> None:
        parsed = build(
            "---\nname: ' acme '\nskills: [java-*, project-backlog]\n"
            "description: Acme\nharnesses: claude\nworkspaces: [~/work/**]\n"
            "enabled: false\nmetadata: {owner: team}\n---\nBody\n"
        )
        context = parsed.context
        assert context is not None
        assert parsed.problems == ()
        assert context.name == "acme"
        assert context.skills == ("java-*", "project-backlog")
        assert context.description == "Acme"
        assert context.harnesses == ("claude",)
        assert context.workspaces == ("~/work/**",)
        assert context.enabled is False
        assert context.metadata == {"owner": "team"}
        assert context.body == "Body\n"
        assert context.base_directory == PATH.parent

    def test_single_skill_string(self) -> None:
        context = build("---\nname: a\nskills: one\n---\n").context
        assert context is not None
        assert context.skills == ("one",)
        assert context.harnesses is None
        assert context.workspaces is None
        assert context.enabled is True
        assert context.metadata == {}
        assert context.description is None

    def test_blank_description_is_none(self) -> None:
        context = build("---\nname: a\nskills: b\ndescription: '  '\n---\n").context
        assert context is not None
        assert context.description is None

    def test_unknown_field_is_a_warning(self) -> None:
        parsed = build("---\nname: a\nskills: b\nreplaces: c\n---\n")
        assert parsed.context is not None
        assert [p.severity for p in parsed.problems] == [Severity.WARNING]
        assert "replaces" in parsed.problems[0].message

    @pytest.mark.parametrize(
        ("frontmatter", "message"),
        [
            ("skills: b", "'name' must be a non-empty string"),
            ("name: ''\nskills: b", "'name' must be a non-empty string"),
            ("name: 3\nskills: b", "'name' must be a non-empty string"),
            ("name: a", "'skills' is required"),
            ("name: a\nskills: []", "'skills' must be a non-empty"),
            ("name: a\nskills: [1]", "'skills' must be a non-empty"),
            ("name: a\nskills: ['']", "'skills' must be a non-empty"),
            ("name: a\nskills: {x: 1}", "'skills' must be a non-empty"),
            ("name: a\nskills: b\nharnesses: 3", "'harnesses' must be"),
            ("name: a\nskills: b\nenabled: 'no'", "'enabled' must be true or false"),
            ("name: a\nskills: b\nmetadata: [1]", "'metadata' must be a mapping"),
            ("name: a\nskills: b\ndescription: [1]", "'description' must be a string"),
        ],
    )
    def test_errors_reject_the_context(self, frontmatter: str, message: str) -> None:
        parsed = build(f"---\n{frontmatter}\n---\n")
        assert parsed.context is None
        assert any(
            message in p.message and p.severity is Severity.ERROR
            for p in parsed.problems
        )

    def test_metadata_becomes_json_compatible(self) -> None:
        parsed = build(
            "---\nname: a\nskills: b\nmetadata:\n  info: {2026-12-01: todo}\n"
            "  at: 2026-12-01T10:00:00\n  tags: [x, 1, null]\n"
            "  odd: !!binary aGk=\n---\n"
        )
        assert parsed.context is not None
        assert parsed.context.metadata == {
            "info": {"2026-12-01": "todo"},
            "at": "2026-12-01T10:00:00",
            "tags": ["x", 1, None],
            "odd": "b'hi'",
        }

    @pytest.mark.parametrize(
        "metadata",
        [
            "&m {x: *m}",
            "{x: " + "[" * 40 + "1" + "]" * 40 + "}",
            "{"
            + ", ".join(f"k{i}: [{', '.join(['x'] * 200)}]" for i in range(60))
            + "}",
        ],
        ids=["cyclic", "deep", "huge"],
    )
    def test_cyclic_deep_or_huge_metadata_is_an_error(self, metadata: str) -> None:
        parsed = build(f"---\nname: a\nskills: b\nmetadata: {metadata}\n---\n")
        assert parsed.context is None
        assert "nested too deeply, cyclic, or too large" in parsed.problems[0].message

    def test_non_finite_numbers_become_strings(self) -> None:
        parsed = build("---\nname: a\nskills: b\nmetadata: {x: .nan, y: -.inf}\n---\n")
        assert parsed.context is not None
        assert parsed.context.metadata == {"x": "nan", "y": "-inf"}

    def test_null_optional_fields_are_unset(self) -> None:
        context = build(
            "---\nname: a\nskills: b\nharnesses:\ndescription:\nmetadata:\n---\n"
        ).context
        assert context is not None
        assert context.harnesses is None
        assert context.description is None
        assert context.metadata == {}

    def test_problem_formats_with_path_and_severity(self) -> None:
        parsed = build("---\nname: a\n---\n")
        assert str(parsed.problems[0]) == f"{PATH}: error: 'skills' is required"

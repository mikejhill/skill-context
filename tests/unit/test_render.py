from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from skill_context.contexts.model import ContextFile, ContextRoot
from skill_context.contexts.render import (
    MAX_LISTED_FILES,
    fingerprint,
    marker,
    render,
)


def draw(skill: str, contexts: list[ContextFile], limit: int = 8192) -> str:
    return render(skill, contexts, limit).text


ROOT = ContextRoot(path=Path("/h/.agents/context"), anchor=Path("/h"), rank=0)


def context(name: str, body: str = "Body", **fields: Any) -> ContextFile:  # noqa: ANN401
    base = ContextFile(
        name=name,
        skills=("s",),
        body=body,
        path=ROOT.path / name / "CONTEXT.md",
        root=ROOT,
    )
    return replace(base, **fields)


def test_nothing_renders_empty() -> None:
    assert draw("s", []) == ""


def test_marker_and_sections() -> None:
    text = draw(
        "s",
        [
            context("a", "\nFirst\n", description="Alpha", bundled_files=("r/x.md",)),
            context("b", "Second"),
        ],
    )
    sep = os.sep
    assert text == (
        f"{marker('s')}\n\n"
        f"--- a: Alpha\nFile: {ROOT.path / 'a' / 'CONTEXT.md'}\n"
        f"Base directory: {ROOT.path / 'a'}{sep}  (relative links resolve here)\n"
        "Bundled files: r/x.md\n\nFirst\n\n"
        f"--- b\nFile: {ROOT.path / 'b' / 'CONTEXT.md'}\n"
        f"Base directory: {ROOT.path / 'b'}{sep}  (relative links resolve here)\n\n"
        "Second"
    )
    assert marker("s") == "Skill context for s (later sections win on conflict):"


def test_long_file_lists_are_shortened() -> None:
    files = tuple(f"f{i}.md" for i in range(MAX_LISTED_FILES + 3))
    text = draw("s", [context("a", bundled_files=files)])
    assert "and 3 more" in text
    assert f"f{MAX_LISTED_FILES}.md" not in text


def test_over_the_limit_keeps_the_nearest_bodies() -> None:
    far = context("far", "F" * 3000)
    near = context("near", "N" * 3000)
    text = draw("s", [far, near], limit=4000)
    assert "N" * 3000 in text
    assert "F" * 3000 not in text
    assert "Body omitted" in text
    assert len(text.encode()) <= 4000


def test_under_the_limit_keeps_every_body() -> None:
    text = draw("s", [context("a", "A" * 100), context("b", "B" * 100)], limit=4000)
    assert "Body omitted" not in text


def test_fingerprint_follows_what_is_rendered() -> None:
    assert fingerprint(context("a", "x")) == fingerprint(context("a", "x"))
    assert fingerprint(context("a", "x")) != fingerprint(context("a", "y"))
    assert fingerprint(context("a")) != fingerprint(context("a", description="d"))
    assert len(fingerprint(context("a"))) == 16


def test_oversized_headers_shrink_then_drop() -> None:
    contexts = [context(f"c{i}", "B" * 50, description="D" * 2000) for i in range(6)]
    text = draw("s", contexts, limit=4000)
    assert len(text.encode()) <= 4000
    assert text.startswith(marker("s"))
    assert "D" * 2000 in text  # the nearest keeps its full header
    assert "--- c0" not in text  # the farthest went first
    assert "more contexts omitted" in text


def test_too_many_contexts_are_counted() -> None:
    contexts = [context(f"c{i:03}", "B") for i in range(400)]
    text = draw("s", contexts, limit=2000)
    assert len(text.encode()) <= 2000
    assert "more contexts omitted over the size limit" in text
    assert "resolve s --json" in text


def test_absurd_limit_truncates() -> None:
    text = draw("s", [context("a", "é" * 100)], limit=10)
    assert len(text.encode()) <= 10


def test_farther_sections_shrink_fully_before_nearer_bodies() -> None:
    far = context(
        "far", "F" * 10, bundled_files=tuple(f"ref/f{i:02}.md" for i in range(50))
    )
    near = context("near", "N" * 3000)
    out = render("s", [far, near], limit=3400)
    assert "N" * 3000 in out.text
    assert "--- far\nFile:" in out.text
    assert out.included == (far, near)


def test_dropped_contexts_are_not_included() -> None:
    contexts = [context(f"c{i:03}", "B") for i in range(100)]
    out = render("s", contexts, limit=1500, harness="codex")
    assert 0 < len(out.included) < 100
    assert out.included == tuple(contexts[-len(out.included) :])
    assert "--harness codex --json" in out.text


def test_many_contexts_render_quickly() -> None:
    import time

    contexts = [context(f"c{i:04}", "B" * 40) for i in range(2000)]
    start = time.perf_counter()
    render("s", contexts)
    assert time.perf_counter() - start < 2


def test_omitted_note_names_the_pinned_launcher(monkeypatch: Any) -> None:  # noqa: ANN401
    contexts = [context(f"c{i:03}", "B") for i in range(400)]
    assert "uvx" not in draw("s", contexts, limit=2000)
    monkeypatch.setattr("skill_context.contexts.render.VERSION", "1.2.3")
    assert "`uvx skill-context@1.2.3`" in draw("s", contexts, limit=2000)


def test_complete_lists_only_full_bodies() -> None:
    far, near = context("far", "f" * 5000), context("near", "n" * 5000)
    rendered = render("s", [far, near], limit=8192)
    assert rendered.included == (far, near)
    assert rendered.complete == (near,)
    assert render("s", [context("a", "x" * 100)], limit=10).complete == ()

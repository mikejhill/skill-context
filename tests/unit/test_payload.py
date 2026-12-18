from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skill_context.hooks.payload import Harness, parse, skills_in_command

FIXTURES = Path(__file__).parent.parent / "fixtures" / "payloads"
CWD = Path("/fallback")


def recorded(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class TestRecorded:
    def test_claude_skill_tool(self) -> None:
        hook = parse(Harness.CLAUDE, recorded("claude-post-tool-use-skill.json"), CWD)
        assert hook.event == "PostToolUse"
        assert hook.skills == ("probe-skill",)
        assert hook.session_id == "c-1"
        assert hook.cwd == Path("C:\\work\\probe")

    def test_claude_slash_command(self) -> None:
        hook = parse(Harness.CLAUDE, recorded("claude-user-prompt-expansion.json"), CWD)
        assert hook.skills == ("probe-skill",)

    def test_claude_compaction_resets(self) -> None:
        hook = parse(Harness.CLAUDE, recorded("claude-session-start-compact.json"), CWD)
        assert hook.reset
        assert hook.skills == ()

    def test_codex_skill_file_read(self) -> None:
        hook = parse(Harness.CODEX, recorded("codex-post-tool-use-bash.json"), CWD)
        assert hook.skills == ("probe-skill",)
        assert hook.session_id == "x-1"

    def test_codex_dollar_mentions(self) -> None:
        hook = parse(Harness.CODEX, recorded("codex-user-prompt-submit.json"), CWD)
        assert hook.skills == ()
        assert hook.mentioned == ("probe-skill", "HOME")

    def test_copilot_skill_tool(self) -> None:
        payload = recorded("copilot-post-tool-use-skill.json")
        hook = parse(Harness.COPILOT, payload, CWD, "postToolUse")
        assert hook.skills == ("probe-skill",)
        assert hook.session_id == "p-1"

    def test_copilot_slash_prompt(self) -> None:
        payload = recorded("copilot-user-prompt-submitted.json")
        hook = parse(Harness.COPILOT, payload, CWD, "userPromptSubmitted")
        assert hook.mentioned == ("probe-skill",)


def test_relative_cwd_resolves_against_the_fallback() -> None:
    hook = parse(Harness.CLAUDE, {"hook_event_name": "Stop", "cwd": "src"}, CWD)
    assert hook.cwd == (CWD / "src").resolve()
    up = parse(Harness.CLAUDE, {"hook_event_name": "Stop", "cwd": "a/../b"}, CWD)
    assert up.cwd == (CWD / "b").resolve()


def test_unresolvable_cwd_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object, **__: object) -> Path:
        raise OSError("loop")

    monkeypatch.setattr(Path, "resolve", fail)
    payload = {"hook_event_name": "Stop", "cwd": "sub"}
    assert parse(Harness.CLAUDE, payload, CWD).cwd == CWD / "sub"


class TestClaude:
    def test_other_tools_and_events_do_nothing(self) -> None:
        hook = parse(
            Harness.CLAUDE,
            {"hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {}},
            CWD,
        )
        assert hook.skills == ()
        assert not hook.reset
        assert hook.cwd == CWD

    def test_command_key_and_leading_slash(self) -> None:
        hook = parse(
            Harness.CLAUDE,
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Skill",
                "tool_input": {"command": "x"},
            },
            CWD,
        )
        assert hook.skills == ("x",)
        hook = parse(
            Harness.CLAUDE,
            {"hook_event_name": "UserPromptExpansion", "command_name": "/y"},
            CWD,
        )
        assert hook.skills == ("y",)

    @pytest.mark.parametrize(
        ("payload", "reset"),
        [
            ({"hook_event_name": "PreCompact"}, True),
            ({"hook_event_name": "PostCompact"}, True),
            ({"hook_event_name": "SessionStart", "source": "clear"}, True),
            ({"hook_event_name": "SessionStart", "source": "startup"}, False),
            ({}, False),
        ],
    )
    def test_reset_events(self, payload: dict[str, Any], reset: bool) -> None:
        assert parse(Harness.CLAUDE, payload, CWD).reset is reset

    def test_event_override_wins(self) -> None:
        hook = parse(Harness.CLAUDE, {"hook_event_name": "Stop"}, CWD, "PreCompact")
        assert hook.reset

    def test_camel_case_event_key(self) -> None:
        assert parse(Harness.CLAUDE, {"hookEventName": "PreCompact"}, CWD).reset


class TestCodex:
    @pytest.mark.parametrize(
        ("command", "skills"),
        [
            ("cat ~/.agents/skills/a/SKILL.md", ("a",)),
            ('Get-Content "C:\\Users\\u\\.agents\\skills\\b-c\\SKILL.md"', ("b-c",)),
            ("sed -n 1,200p skills/d/SKILL.md && cat x/skills/e/skill.md", ("d", "e")),
            ("cat .agents/skills/a/SKILL.md .agents/skills/a/SKILL.md", ("a",)),
            ("cat skills/a/SKILL.mdx", ()),
            ("cat myskills/a/SKILL.md", ()),
            ("cat .agents/skills/a/references/x.md", ()),
            ("git status -- .agents/skills/review/SKILL.md", ()),
            ("git add skills/a/SKILL.md", ()),
            ("ls skills/a/SKILL.md", ()),
            ("type.exe skills\\a\\SKILL.md", ("a",)),
            ("echo x; head -n 5 skills/a/SKILL.md", ("a",)),
            ("cat README.md && git add skills/review/SKILL.md", ()),
            ("git diff -- skills/review/SKILL.md | head -80", ()),
            ("bash -lc 'cat skills/a/SKILL.md'", ("a",)),
            ("pwsh -NoProfile -Command Get-Content skills/a/SKILL.md", ("a",)),
            ("& /usr/bin/cat skills/a/SKILL.md", ("a",)),
            ('echo "example; cat skills/a/SKILL.md"', ()),
            ("git commit -m 'docs\n\ncat skills/a/SKILL.md'", ()),
            ("cat 'skills/a/SKILL.md' && echo 'a|b'", ("a",)),
            ("cat skills/a/SKILL.md-old", ()),
            ("cat skills/a/SKILL.md~", ()),
            ("cat skills/a/SKILL.md/README", ()),
            ("cat skills/a/SKILL.md;", ("a",)),
            ("sed 's|skills/foo/SKILL.md|x|' README.md", ()),
            ("sed -n 1,80p skills/a/SKILL.md", ("a",)),
            ("sed -e 's/x/y/' skills/a/SKILL.md", ("a",)),
            ("awk '/skills\\/b\\/SKILL.md/' notes.md", ()),
            ("awk -f prog.awk skills/a/SKILL.md", ("a",)),
            ("Get-Content -Path 'C:/x y/skills/a/SKILL.md'", ("a",)),
            ("grep -r skills/a/SKILL.md", ()),
            ('"/usr/bin/cat" "skills/review/SKILL.md"', ("review",)),
            ("cat template.md > skills/review/SKILL.md", ()),
            ("cat >skills/review/SKILL.md <<'EOF'", ()),
            ("cat x.md 2>> skills/a/SKILL.md", ()),
            ("cat < skills/a/SKILL.md", ("a",)),
            ("cat <skills/b/SKILL.md", ("b",)),
        ],
    )
    def test_skill_file_reads(self, command: str, skills: tuple[str, ...]) -> None:
        assert skills_in_command(command) == skills

    def test_list_commands_and_missing_input(self) -> None:
        hook = parse(
            Harness.CODEX,
            {
                "hook_event_name": "PostToolUse",
                "tool_input": {"command": ["bash", "-lc", "cat skills/a/SKILL.md"]},
            },
            CWD,
        )
        assert hook.skills == ("a",)
        hook = parse(Harness.CODEX, {"hook_event_name": "PostToolUse"}, CWD)
        assert hook.skills == ()

    @pytest.mark.parametrize(
        ("argv", "skills"),
        [
            (
                [
                    "C:\\Program Files\\PowerShell\\7\\pwsh.exe",
                    "-Command",
                    "Get-Content .agents/skills/java/SKILL.md",
                ],
                ("java",),
            ),
            (["cat", "C:/My Skills/skills/b/SKILL.md"], ("b",)),
            (["git", "add", "skills/c/SKILL.md"], ()),
        ],
    )
    def test_argument_arrays(self, argv: list[str], skills: tuple[str, ...]) -> None:
        payload = {"hook_event_name": "PostToolUse", "tool_input": {"command": argv}}
        assert parse(Harness.CODEX, payload, CWD).skills == skills

    def test_tool_input_as_json_text(self) -> None:
        hook = parse(
            Harness.CODEX,
            {
                "hook_event_name": "PreToolUse",
                "tool_input": json.dumps({"command": "cat skills/a/SKILL.md"}),
            },
            CWD,
        )
        assert hook.skills == ("a",)

    def test_bad_json_text_is_ignored(self) -> None:
        hook = parse(
            Harness.CODEX,
            {"hook_event_name": "PostToolUse", "tool_input": "{not json"},
            CWD,
        )
        assert hook.skills == ()

    def test_dollar_mentions_skip_prices_and_doubles(self) -> None:
        hook = parse(
            Harness.CODEX,
            {"hook_event_name": "UserPromptSubmit", "prompt": "a$b $$c $d.e $5 $d.e"},
            CWD,
        )
        assert hook.mentioned == ("d.e", "5")

    def test_compaction_resets(self) -> None:
        assert parse(Harness.CODEX, {"hook_event_name": "PostCompact"}, CWD).reset


class TestCopilot:
    def test_args_as_json_text(self) -> None:
        hook = parse(
            Harness.COPILOT,
            {"toolName": "skill", "toolArgs": '{"skill": "x"}'},
            CWD,
            "postToolUse",
        )
        assert hook.skills == ("x",)

    def test_other_tools_do_nothing(self) -> None:
        hook = parse(Harness.COPILOT, {"toolName": "bash"}, CWD, "postToolUse")
        assert hook.skills == ()

    def test_vs_code_style_keys(self) -> None:
        hook = parse(
            Harness.COPILOT,
            {
                "hook_event_name": "PostToolUse",
                "session_id": "s",
                "tool_name": "skill",
                "tool_input": {"skill": "x"},
            },
            CWD,
        )
        assert hook.skills == ("x",)
        assert hook.session_id == "s"

    def test_agent_id(self) -> None:
        hook = parse(
            Harness.COPILOT,
            {"toolName": "skill", "toolArgs": {"skill": "x"}, "agentId": "sub"},
            CWD,
            "postToolUse",
        )
        assert hook.agent_id == "sub"
        assert parse(Harness.COPILOT, {}, CWD, "postToolUse").agent_id is None

    def test_prompt_without_slash_mentions_nothing(self) -> None:
        hook = parse(
            Harness.COPILOT, {"prompt": "please /x"}, CWD, "userPromptSubmitted"
        )
        assert hook.mentioned == ()

    def test_pre_compact_resets(self) -> None:
        assert parse(Harness.COPILOT, {}, CWD, "preCompact").reset

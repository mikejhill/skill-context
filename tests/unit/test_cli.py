from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from skill_context import VERSION
from skill_context.__main__ import Application
from skill_context.cli import CommandLine, default_base, instruction_text
from skill_context.exceptions import UsageError
from skill_context.install.plan import Target
from tests.conftest import Workspace


class Result:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.code = code
        self.out = out
        self.err = err


def run(
    ws: Workspace,
    *argv: str,
    stdin: str = "",
    capsys: pytest.CaptureFixture[str] | None = None,
) -> Result:
    stdout = io.StringIO()
    code = Application.run(
        argv,
        stdin=io.StringIO(stdin),
        stdout=stdout,
        env={"SKILL_CONTEXT_CACHE_DIR": str(ws.root / "cache")},
        home=ws.home,
        cwd=ws.repo,
    )
    err = capsys.readouterr().err if capsys is not None else ""
    return Result(code, stdout.getvalue(), err)


class TestParse:
    def test_relative_cwd_resolves_against_the_working_folder(
        self, tmp_path: Path
    ) -> None:
        invocation = CommandLine.parse(["resolve", "s", "--cwd", "sub"], tmp_path)
        assert invocation.cwd == (tmp_path / "sub").resolve()
        assert invocation.skill == "s"

    def test_harness_list(self, tmp_path: Path) -> None:
        invocation = CommandLine.parse(
            ["install", "--harness", "codex, claude"], tmp_path
        )
        assert invocation.targets == (Target.CODEX, Target.CLAUDE)
        assert CommandLine.parse(["uninstall"], tmp_path).targets == tuple(Target)

    @pytest.mark.parametrize(
        "argv",
        [[], ["nope"], ["install", "--harness", "vim"], ["hook", "--harness", "x"]],
    )
    def test_usage_errors(self, tmp_path: Path, argv: list[str]) -> None:
        with pytest.raises(UsageError):
            CommandLine.parse(argv, tmp_path)


class TestCommands:
    def test_usage_error_exits_2(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        result = run(ws, "bogus", capsys=capsys)
        assert result.code == 2
        assert "invalid choice" in result.err

    def test_resolve_text_and_json(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s\ndescription: A", "Body")
        text = run(ws, "resolve", "s")
        assert text.code == 0
        assert text.out.startswith("Skill context for s")
        data: Any = json.loads(run(ws, "resolve", "s", "--json").out)
        assert data[0]["name"] == "a"
        assert data[0]["harnesses"] is None
        assert run(ws, "resolve", "other").out == ""

    def test_resolve_harness_filter(self, ws: Workspace) -> None:
        ws.context(
            "home",
            "a.md",
            f"name: a\nskills: s\nharnesses: [codex]\nworkspaces: ['{ws.repo}']",
        )
        assert run(ws, "resolve", "s", "--harness", "claude").out == ""
        data: Any = json.loads(
            run(ws, "resolve", "s", "--harness", "codex", "--json").out
        )
        assert data[0]["harnesses"] == ["codex"]
        assert data[0]["workspaces"] == [str(ws.repo)]

    def test_check_reports_problems(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s\nextra: 1")
        ok = run(ws, "check")
        assert ok.code == 0
        assert "1 contexts in 1 roots, 0 errors, 1 warnings" in ok.out
        ws.context("home", "b.md", "name: a\nskills: s")
        ws.context("home", "c.md", "name: ''\nskills: s")
        bad = run(ws, "check")
        assert bad.code == 1
        assert "also used by" in bad.out
        rows: Any = json.loads(run(ws, "check", "--json").out)
        assert {r["severity"] for r in rows} == {"error", "warning"}

    def test_list(self, ws: Workspace) -> None:
        assert run(ws, "list").out == "no contexts found\n"
        ws.context("home", "a.md", "name: a\nskills: s")
        ws.context("repo", "a.md", "name: a\nskills: s")
        ws.context("home", "b.md", "name: b\nskills: [s, t]\nenabled: false")
        lines = run(ws, "list").out.splitlines()
        assert lines[0].startswith("a  [replaced]  skills: s")
        assert lines[1].startswith("b  [disabled]  skills: s, t")
        assert lines[2].startswith("a  [active]")
        rows: Any = json.loads(run(ws, "list", "--json").out)
        assert [r["state"] for r in rows] == ["replaced", "disabled", "active"]

    def test_instruction(self, ws: Workspace) -> None:
        out = run(ws, "instruction").out
        assert out == instruction_text()
        assert out.startswith("# Skill context")

    def test_hook(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s", "Body")
        payload = json.dumps(
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "Skill",
                "tool_input": {"skill": "s"},
            }
        )
        out: Any = json.loads(run(ws, "hook", "--harness", "claude", stdin=payload).out)
        assert "Body" in out["hookSpecificOutput"]["additionalContext"]

    def test_hook_never_fails(
        self, ws: Workspace, caplog: pytest.LogCaptureFixture
    ) -> None:
        result = run(ws, "hook", "--harness", "claude", stdin="{not json")
        assert result.code == 0
        assert result.out == ""
        assert "hook skipped" in caplog.text

    def test_hook_app_errors_are_skipped_too(
        self,
        ws: Workspace,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def fail(*_: object) -> str:
            raise UsageError("boom")

        monkeypatch.setattr("skill_context.hooks.runner.HookRunner.run", fail)
        result = run(ws, "hook", "--harness", "codex", stdin="{}")
        assert result.code == 0
        assert "boom" in caplog.text

    def test_other_crashes_propagate(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(*_: object) -> None:
            raise RuntimeError("bug")

        monkeypatch.setattr("skill_context.cli.discover", fail)
        with pytest.raises(RuntimeError, match="bug"):
            run(ws, "list")

    def test_interrupt_exits_130(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def stop(*_: object) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr("skill_context.cli.discover", stop)
        assert run(ws, "list").code == 130

    def test_unusable_cwd(self, ws: Workspace) -> None:
        assert run(ws, "hook", "--harness", "claude", "--cwd", "a\0b").code == 0
        assert run(ws, "list", "--cwd", "a\0b").code == 2

    def test_interrupted_hook_exits_0(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def stop(*_: object) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr("skill_context.hooks.runner.discover", stop)
        payload = json.dumps(
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "Skill",
                "tool_input": {"skill": "s"},
                "cwd": str(ws.repo),
            }
        )
        result = run(ws, "hook", "--harness", "claude", stdin=payload)
        assert (result.code, result.out) == (0, "")

    def test_install_uninstall_and_doctor(self, ws: Workspace) -> None:
        install = run(ws, "install", "--command", "uvx skill-context@9.9.9")
        assert install.code == 0
        assert "codex: review and trust" in install.out
        settings = json.loads(
            (ws.home / ".claude/settings.json").read_text(encoding="utf-8")
        )
        assert "uvx skill-context@9.9.9 hook --harness claude" in json.dumps(settings)
        doctor = run(ws, "doctor")
        assert "claude: hooks installed" in doctor.out
        assert "roots (farthest first):\n  none" in doctor.out
        assert "copilot: removed" in run(ws, "uninstall").out
        assert "claude: hooks not installed" in run(ws, "doctor").out

    def test_install_one_harness_has_no_codex_note(self, ws: Workspace) -> None:
        result = run(
            ws, "install", "--harness", "claude", "--command", "/x/skill-context"
        )
        assert result.code == 0
        assert "codex" not in result.out

    def test_install_needs_a_command_in_a_dev_build(
        self,
        ws: Workspace,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("skill_context.cli.VERSION", "0.0.0")
        result = run(ws, "install")
        assert result.code == 2
        assert "unreleased build" in caplog.text

    def test_doctor_lists_roots(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s")
        out = run(ws, "doctor").out
        assert f"  {ws.home / '.agents' / 'context'}" in out
        assert "contexts: 1, problems: 0" in out


class TestFindings:
    def test_install_uses_the_released_version(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("skill_context.cli.VERSION", "4.5.6")
        assert run(ws, "install", "--harness", "claude").code == 0
        settings = (ws.home / ".claude/settings.json").read_text(encoding="utf-8")
        assert "uvx skill-context@4.5.6 hook --harness claude" in settings

    def test_install_refuses_an_unrecognizable_launcher(
        self, ws: Workspace, caplog: pytest.LogCaptureFixture
    ) -> None:
        result = run(ws, "install", "--command", "python -m other")
        assert result.code == 2
        assert "plain skill-context launcher" in caplog.text

    def test_hook_argument_errors_do_not_block(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        result = run(ws, "hook", "--harness", "bad", capsys=capsys)
        assert result.code == 0
        assert "invalid choice" in result.err
        assert run(ws, "-v", "resolve").code == 2

    def test_json_handles_yaml_dates(self, ws: Workspace) -> None:
        ws.context("home", "a.md", "name: a\nskills: s\nmetadata: {date: 2026-12-17}")
        rows: Any = json.loads(run(ws, "list", "--json").out)
        assert rows[0]["metadata"] == {"date": "2026-12-17"}
        found: Any = json.loads(run(ws, "resolve", "s", "--json").out)
        assert found[0]["metadata"] == {"date": "2026-12-17"}

    def test_bad_timestamp_is_one_files_problem(self, ws: Workspace) -> None:
        ws.context("home", "bad.md", "name: bad\nskills: s\nmetadata: {d: 2026-13-41}")
        ws.context("home", "good.md", "name: good\nskills: s", "Good")
        result = run(ws, "check")
        assert result.code == 1
        assert "not valid YAML" in result.out
        assert "Good" in run(ws, "resolve", "s").out


def test_main_reads_and_writes_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    raw_in = io.BytesIO('{"x": "日本"}'.encode())
    raw_out = io.BytesIO()
    stdin = io.TextIOWrapper(raw_in, encoding="cp1252")
    stdout = io.TextIOWrapper(raw_out, encoding="cp1252")
    monkeypatch.setattr("sys.stdin", stdin)
    monkeypatch.setattr("sys.stdout", stdout)
    monkeypatch.setattr("sys.argv", ["skill-context", "instruction"])
    with pytest.raises(SystemExit):
        Application.main()
    assert stdin.encoding == "utf-8"
    assert stdout.encoding == "utf-8"


def test_hook_startup_failure_exits_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone() -> Path:
        raise FileNotFoundError("cwd deleted")

    monkeypatch.setattr(Path, "cwd", staticmethod(gone))
    monkeypatch.setattr("sys.argv", ["skill-context", "hook", "--harness", "claude"])
    with pytest.raises(SystemExit) as raised:
        Application.main()
    assert raised.value.code == 0
    monkeypatch.setattr("sys.argv", ["skill-context", "list"])
    with pytest.raises(FileNotFoundError):
        Application.main()


def test_default_base() -> None:
    assert default_base("1.2.3") == "uvx skill-context@1.2.3"
    with pytest.raises(UsageError):
        default_base("0.0.0")
    assert VERSION.count(".") == 2


def test_main_exits_with_the_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["skill-context", "instruction"])
    with pytest.raises(SystemExit) as raised:
        Application.main()
    assert raised.value.code == 0

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from pathlib import Path

import pytest

from skill_context.hooks.installed import is_installed, skill_folders
from skill_context.hooks.ledger import (
    LOCK_STALE_SECONDS,
    STALE_AFTER_SECONDS,
    Ledger,
    cache_dir,
)
from skill_context.hooks.output import hook_output
from skill_context.hooks.payload import Harness
from skill_context.hooks.runner import HookRunner
from tests.conftest import Workspace


class TestInstalled:
    def test_codex_folders(self, ws: Workspace) -> None:
        env = {"CODEX_HOME": str(ws.root / "cx")}
        folders = skill_folders(Harness.CODEX, ws.repo, ws.home, env)
        assert folders[0] == ws.repo / ".agents/skills"
        assert ws.home / ".agents/skills" in folders
        assert ws.root / "cx/skills" in folders
        assert ws.home / ".copilot/skills" not in folders
        assert ws.repo / ".claude/skills" not in folders

    def test_claude_folders(self, ws: Workspace) -> None:
        env = {"CLAUDE_CONFIG_DIR": str(ws.root / "cc")}
        folders = skill_folders(Harness.CLAUDE, ws.repo, ws.home, env)
        assert folders[0] == ws.repo / ".claude/skills"
        assert ws.root / "cc/skills" in folders
        assert ws.home / ".agents/skills" not in folders

    def test_copilot_folders(self, ws: Workspace) -> None:
        extra = os.pathsep.join([str(ws.root / "x1"), "", str(ws.root / "x2")])
        env = {"COPILOT_HOME": str(ws.root / "cp"), "COPILOT_SKILLS_DIRS": extra}
        folders = skill_folders(Harness.COPILOT, ws.repo, ws.home, env)
        for folder in (".github/skills", ".claude/skills", ".agents/skills"):
            assert ws.repo / folder in folders
        assert ws.root / "cp/skills" in folders
        assert ws.root / "x1" in folders
        assert ws.root / "x2" in folders

    def test_finds_skill_files(self, ws: Workspace) -> None:
        ws.skill("a")
        ws.write("repo/.github/skills/b/SKILL.md", "x")
        folders = skill_folders(Harness.COPILOT, ws.repo, ws.home, {})
        assert is_installed("a", folders)
        assert is_installed("plug:b", folders)
        assert not is_installed("c", folders)
        assert not is_installed("b", skill_folders(Harness.CODEX, ws.repo, ws.home, {}))

    @pytest.mark.parametrize("name", ["", ".", "..", "a/b", f"a{os.sep}b"])
    def test_rejects_paths(self, ws: Workspace, name: str) -> None:
        folders = skill_folders(Harness.CODEX, ws.repo, ws.home, {})
        assert not is_installed(name, folders)


def claim(ledger: Ledger, session: str, wanted: dict[str, str]) -> set[str]:
    """Record `wanted`; return the keys whose value changed."""
    changed: set[str] = set()

    def choose(recorded: Mapping[str, str]) -> dict[str, str]:
        changed.update(k for k, v in wanted.items() if recorded.get(k) != v)
        return {k: wanted[k] for k in changed}

    ledger.update(session, choose)
    return changed


class TestLedger:
    def test_claims_changes_resets_and_isolates_sessions(self, tmp_path: Path) -> None:
        ledger = Ledger(tmp_path / "c")
        assert ledger.recorded("s") == {}
        assert claim(ledger, "s", {"a": "1"}) == {"a"}
        assert claim(ledger, "s", {"a": "1", "b": "1"}) == {"b"}
        assert claim(ledger, "s", {"a": "2"}) == {"a"}
        assert claim(ledger, "s", {"a": "1"}) == {"a"}
        assert ledger.recorded("s") == {"a": "1", "b": "1"}
        assert ledger.recorded("other") == {}
        ledger.reset("s")
        assert ledger.recorded("s") == {}
        ledger.reset("never")
        Ledger(tmp_path / "missing").reset("s")

    def test_corrupt_records_count_as_empty(self, tmp_path: Path) -> None:
        ledger = Ledger(tmp_path)
        claim(ledger, "s", {"a": "1"})
        (record,) = tmp_path.glob("*.json")
        record.write_text("{bad", encoding="utf-8")
        assert ledger.recorded("s") == {}
        record.write_text("[1]", encoding="utf-8")
        assert ledger.recorded("s") == {}
        record.write_text('{"a": 1, "b": "x"}', encoding="utf-8")
        assert ledger.recorded("s") == {"b": "x"}

    def test_prunes_only_its_own_stale_records(self, tmp_path: Path) -> None:
        ledger = Ledger(tmp_path)
        claim(ledger, "old", {"a": "1"})
        (old,) = tmp_path.glob("sc-*.json")
        foreign = tmp_path / "settings.json"
        foreign.write_text("{}", encoding="utf-8")
        stale = time.time() - STALE_AFTER_SECONDS - 10
        for path in (old, foreign):
            os.utime(path, (stale, stale))
        claim(ledger, "new", {"b": "1"})
        assert not old.exists()
        assert foreign.exists()

    def test_prune_failure_keeps_the_injection(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(_: Ledger) -> None:
            raise PermissionError("cannot list")

        monkeypatch.setattr(Ledger, "_prune", fail)
        ledger = Ledger(tmp_path)
        assert claim(ledger, "s", {"a": "1"}) == {"a"}
        assert ledger.recorded("s") == {"a": "1"}

    def test_waits_for_and_breaks_stale_locks(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ledger = Ledger(tmp_path)
        claim(ledger, "s", {"a": "1"})
        (record,) = tmp_path.glob("sc-*.json")
        lock = record.with_suffix(".lock")
        lock.mkdir()
        stale = time.time() - LOCK_STALE_SECONDS - 5
        os.utime(lock, (stale, stale))
        assert claim(ledger, "s", {"a": "2"}) == {"a"}
        assert not lock.exists()
        lock.mkdir()
        monkeypatch.setattr("skill_context.hooks.ledger.LOCK_WAIT_SECONDS", 0.05)
        with pytest.raises(TimeoutError, match="locked"):
            claim(ledger, "s", {"a": "3"})

    def test_failed_write_leaves_no_temp_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ledger = Ledger(tmp_path)

        def fail(self: Path, target: Path) -> Path:
            raise OSError("disk full")

        monkeypatch.setattr(Path, "replace", fail)
        with pytest.raises(OSError, match="disk full"):
            claim(ledger, "s", {"a": "1"})
        assert list(tmp_path.iterdir()) == []

    def test_cache_dir(self, tmp_path: Path) -> None:
        home = tmp_path
        tail = Path("agent-skills/skill-context/sessions")
        assert cache_dir(home, {"SKILL_CONTEXT_CACHE_DIR": "/c"}) == Path("/c")
        assert cache_dir(home, {}, "linux") == home / ".cache" / tail
        assert cache_dir(home, {"XDG_CACHE_HOME": "/x"}, "linux") == Path("/x") / tail
        assert cache_dir(home, {}, "darwin") == home / "Library/Caches" / tail
        assert cache_dir(home, {"LOCALAPPDATA": "/l"}, "win32") == Path("/l") / tail
        assert cache_dir(home, {}, "win32") == home / "AppData/Local" / tail


class TestOutput:
    def test_claude_and_codex_use_hook_specific_output(self) -> None:
        for harness in (Harness.CLAUDE, Harness.CODEX):
            assert json.loads(hook_output(harness, "PostToolUse", "ctx")) == {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": "ctx",
                }
            }

    def test_copilot_uses_top_level_context(self) -> None:
        assert json.loads(hook_output(Harness.COPILOT, "postToolUse", "é")) == {
            "additionalContext": "é"
        }


def claude_skill(skill: str, cwd: Path, session: str | None = "s") -> str:
    payload: dict[str, object] = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Skill",
        "tool_input": {"skill": skill},
        "cwd": str(cwd),
    }
    if session is not None:
        payload["session_id"] = session
    return json.dumps(payload)


class TestRunner:
    @pytest.fixture
    def runner(self, ws: Workspace) -> HookRunner:
        return HookRunner(home=ws.home, env={}, ledger=Ledger(ws.root / "cache"))

    def context_of(self, output: str) -> str:
        return str(json.loads(output)["hookSpecificOutput"]["additionalContext"])

    def test_injects_once_per_session(self, ws: Workspace, runner: HookRunner) -> None:
        ws.context("home", "j.md", "name: j\nskills: java-*", "Root: com.x")
        first = runner.run(Harness.CLAUDE, claude_skill("java-a", ws.repo), ws.repo)
        assert "Root: com.x" in self.context_of(first)
        assert (
            runner.run(Harness.CLAUDE, claude_skill("java-a", ws.repo), ws.repo) == ""
        )
        # The shared context is already in the conversation.
        assert (
            runner.run(Harness.CLAUDE, claude_skill("java-b", ws.repo), ws.repo) == ""
        )

    def test_switching_back_to_an_earlier_version_injects_it(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        path = ws.context("home", "j.md", "name: j\nskills: s", "v1")
        for body in ("v1", "v2", "v1"):
            path.write_text(f"---\nname: j\nskills: s\n---\n{body}", encoding="utf-8")
            out = runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
            assert body in self.context_of(out)

    def test_edited_context_is_injected_again(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        path = ws.context("home", "j.md", "name: j\nskills: s", "v1")
        runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        path.write_text("---\nname: j\nskills: s\n---\nv2", encoding="utf-8")
        again = runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        assert "v2" in self.context_of(again)

    def test_unchanged_oversized_stack_is_not_resent(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        for i in range(30):
            ws.context("home", f"c{i:02}.md", f"name: c{i:02}\nskills: s", "x" * 600)
        first = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        )
        assert "omitted" in first
        assert runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo) == ""

    def test_shared_context_once_per_prompt(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.skill("a")
        ws.skill("b")
        ws.context("home", "all.md", "name: all\nskills: '*'", "shared body")
        prompt = json.dumps(
            {
                "hook_event_name": "UserPromptSubmit",
                "session_id": "s",
                "prompt": "use $a and $b",
                "cwd": str(ws.repo),
            }
        )
        out = self.context_of(runner.run(Harness.CODEX, prompt, ws.repo))
        assert out.count("shared body") == 1

    def test_switching_back_restores_the_overridden_context(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "j.md", "name: j\nskills: s", "home rule")
        ws.context("repo", "j.md", "name: j\nskills: s", "repo rule")
        other = ws.root / "other"
        (other / ".git").mkdir(parents=True)

        def load(cwd: Path) -> str:
            return runner.run(Harness.CLAUDE, claude_skill("s", cwd), cwd)

        assert "home rule" in self.context_of(load(other))
        assert "repo rule" in self.context_of(load(ws.repo))
        assert "home rule" in self.context_of(load(other))
        assert load(other) == ""

    def test_shared_edit_replays_each_skills_nearer_context(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        home = ws.context("home", "h.md", "name: h\nskills: '*'", "home v1")
        ws.context("repo", "a.md", "name: a\nskills: a", "near a")
        ws.context("repo", "b.md", "name: b\nskills: b", "near b")
        for skill in ("a", "b"):
            runner.run(Harness.CLAUDE, claude_skill(skill, ws.repo), ws.repo)
        home.write_text("---\nname: h\nskills: '*'\n---\nhome v2", encoding="utf-8")
        first = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("a", ws.repo), ws.repo)
        )
        assert "home v2" in first
        assert "near a" in first
        second = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("b", ws.repo), ws.repo)
        )
        assert "near b" in second
        assert "home v2" not in second

    def test_corrupt_record_entries_are_resent(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "j.md", "name: j\nskills: s", "body")
        runner.ledger.update("s", lambda _: {"\0context\0j": "x", "\0order": "y"})
        out = runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        assert "body" in self.context_of(out)

    def test_shrunken_body_is_sent_in_full_once_room_frees(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "far.md", "name: far\nskills: s", "far body " * 400)
        near = ws.context("repo", "near.md", "name: near\nskills: s", "n" * 6000)
        first = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        )
        assert "far body far body" not in first
        near.unlink()
        second = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        )
        assert "far body far body" in second

    def test_body_shortened_for_one_skill_is_sent_in_full_for_another(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "x.md", "name: x\nskills: [a, b]", "x body " * 400)
        ws.context("repo", "y.md", "name: y\nskills: b", "y" * 6000)

        def load(skill: str) -> str:
            out = runner.run(Harness.CLAUDE, claude_skill(skill, ws.repo), ws.repo)
            return self.context_of(out)

        assert "x body x body" not in load("b")
        assert "x body x body" in load("a")

    def test_problems_are_logged_not_printed(
        self, ws: Workspace, runner: HookRunner, caplog: pytest.LogCaptureFixture
    ) -> None:
        ws.write("home/.agents/context/bad.md", "---\nname: [x\nskills: s\n---\n")
        ws.context("home", "j.md", "name: j\nskills: s", "body")
        out = runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        assert "body" in self.context_of(out)
        assert "bad.md" in caplog.text
        assert "not valid YAML" in caplog.text

    def test_home_edit_resends_the_nearer_context(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        home = ws.context("home", "j.md", "name: j\nskills: s", "home v1")
        ws.context("repo", "p.md", "name: p\nskills: s", "project rule")
        runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        home.write_text("---\nname: j\nskills: s\n---\nhome v2", encoding="utf-8")
        again = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        )
        assert "home v2" in again
        assert "project rule" in again

    def test_each_agent_gets_its_own_injection(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "j.md", "name: j\nskills: s", "body")
        main = claude_skill("s", ws.repo)
        sub = json.loads(main) | {"agent_id": "a1"}
        assert runner.run(Harness.CLAUDE, main, ws.repo)
        assert runner.run(Harness.CLAUDE, json.dumps(sub), ws.repo)
        assert runner.run(Harness.CLAUDE, json.dumps(sub), ws.repo) == ""

    def test_reset_allows_injection_again(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "j.md", "name: j\nskills: s", "body")
        runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        reset = json.dumps({"hook_event_name": "PreCompact", "session_id": "s"})
        assert runner.run(Harness.CLAUDE, reset, ws.repo) == ""
        assert runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo) != ""

    def test_reset_without_session_is_harmless(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        assert (
            runner.run(Harness.CLAUDE, '{"hook_event_name": "PreCompact"}', ws.repo)
            == ""
        )

    def test_without_session_always_injects(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "j.md", "name: j\nskills: s", "body")
        payload = claude_skill("s", ws.repo, session=None)
        assert runner.run(Harness.CLAUDE, payload, ws.repo) != ""
        assert runner.run(Harness.CLAUDE, payload, ws.repo) != ""
        assert not (ws.root / "cache").exists()

    def test_no_match_or_no_skill_prints_nothing(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        assert runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo) == ""
        assert runner.run(Harness.CLAUDE, "", ws.repo) == ""
        assert runner.run(Harness.CLAUDE, "[1]", ws.repo) == ""

    def test_mentions_count_only_for_installed_skills(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context("home", "all.md", "name: all\nskills: '*'", "everything")
        ws.skill("real")
        prompt = json.dumps(
            {
                "hook_event_name": "UserPromptSubmit",
                "session_id": "m",
                "cwd": str(ws.repo),
                "prompt": "use $real and $HOME",
            }
        )
        text = self.context_of(runner.run(Harness.CODEX, prompt, ws.repo))
        assert "Skill context for real" in text
        assert "Skill context for HOME" not in text

    def test_copilot_output_and_harness_filter(
        self, ws: Workspace, runner: HookRunner
    ) -> None:
        ws.context(
            "home", "c.md", "name: c\nskills: s\nharnesses: [claude]", "only claude"
        )
        ws.context(
            "home", "p.md", "name: p\nskills: s\nharnesses: [copilot]", "copilot"
        )
        payload = json.dumps(
            {"sessionId": "p", "toolName": "skill", "toolArgs": {"skill": "s"}}
        )
        output = json.loads(
            runner.run(Harness.COPILOT, payload, ws.repo, "postToolUse")
        )
        assert "copilot" in output["additionalContext"]
        assert "only claude" not in output["additionalContext"]

    def test_contexts_left_out_for_size_stay_pending(
        self, ws: Workspace, runner: HookRunner, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for index in range(80):
            ws.context(
                "home", f"c{index:02}.md", f"name: c{index:02}\nskills: s", "B" * 300
            )
        first = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        )
        assert "more contexts omitted" in first
        assert "--- c00" not in first
        for index in range(1, 80):
            (ws.home / f".agents/context/c{index:02}.md").unlink()
        second = self.context_of(
            runner.run(Harness.CLAUDE, claude_skill("s", ws.repo), ws.repo)
        )
        assert "--- c00" in second

    def test_bad_json_raises(self, ws: Workspace, runner: HookRunner) -> None:
        with pytest.raises(ValueError, match="Expecting"):
            runner.run(Harness.CLAUDE, "{", ws.repo)

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from skill_context.exceptions import InstallError
from skill_context.install.config import (
    add_copilot,
    add_grouped,
    has_own,
    load,
    save,
    strip_copilot,
    strip_grouped,
)
from skill_context.install.installer import Installer
from skill_context.install.plan import (
    Target,
    config_path,
    is_launcher,
    is_own,
    registrations,
)

BASE = "uvx skill-context@1.2.3"
USER_HOOK = {"type": "command", "command": "echo mine"}


class TestPlan:
    def test_is_own(self) -> None:
        assert is_own(f"{BASE} hook --harness claude")
        assert is_own("python -m skill_context hook --harness codex")
        assert is_launcher("python -m skill_context")
        assert is_launcher('"C:/tools/skill-context.exe"')
        assert not is_launcher("python -m other")
        assert not is_own("my-skill-context-logger hook --harness claude")
        assert not is_own("skill-context-extra hook --harness claude")
        assert not is_own("skill-context hook --harness vim")
        assert is_own("/opt/bin/skill-context hook --harness copilot --event x")
        assert not is_own("echo skill-context && another hook --harness claude")
        assert not is_own("skill-context hook --harness claude; rm -rf x")
        assert not is_launcher("echo hi; skill-context")
        assert not is_own("echo skill-context")
        assert not is_own(None)
        assert is_own("uv tool run skill-context@1.2.3 hook --harness codex")
        assert is_own("python3 -m skill_context hook --harness claude")
        assert not is_own("echo skill-context hook --harness claude")
        assert not is_own("skill-context hook --harness claude\nrm -rf x")
        assert not is_own("uvx other-skill-context hook --harness claude")
        assert not is_launcher("skill-context\n")

    def test_registrations(self) -> None:
        claude = registrations(Target.CLAUDE, BASE)
        assert [(r.event, r.matcher) for r in claude] == [
            ("PostToolUse", "Skill"),
            ("UserPromptExpansion", None),
            ("SessionStart", "compact|clear"),
        ]
        assert claude[0].command == f"{BASE} hook --harness claude"
        codex = registrations(Target.CODEX, BASE)
        assert (codex[0].event, codex[0].matcher) == ("PostToolUse", "Bash")
        copilot = registrations(Target.COPILOT, BASE)
        assert (
            copilot[0].command == f"{BASE} hook --harness copilot --event postToolUse"
        )
        assert copilot[0].matcher == "skill"
        assert {r.event for r in copilot} == {
            "postToolUse",
            "userPromptSubmitted",
            "preCompact",
        }

    def test_config_paths(self, tmp_path: Path) -> None:
        home = tmp_path
        assert config_path(Target.CLAUDE, home, {}) == home / ".claude/settings.json"
        assert config_path(Target.CODEX, home, {"CODEX_HOME": "/cx"}) == Path(
            "/cx/hooks.json"
        )
        assert config_path(Target.COPILOT, home, {}) == (
            home / ".copilot/hooks/skill-context.json"
        )


class TestConfig:
    def test_load_missing_and_empty(self, tmp_path: Path) -> None:
        assert load(tmp_path / "none.json") == {}
        (tmp_path / "e.json").write_text("  ", encoding="utf-8")
        assert load(tmp_path / "e.json") == {}

    @pytest.mark.parametrize(
        ("text", "message"), [("{", "not valid JSON"), ("[]", "JSON object")]
    )
    def test_load_refuses_bad_files(
        self, tmp_path: Path, text: str, message: str
    ) -> None:
        path = tmp_path / "s.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(InstallError, match=message):
            load(path)

    def test_load_unreadable(self, tmp_path: Path) -> None:
        with pytest.raises(InstallError, match="cannot read"):
            load(tmp_path)

    def test_save_writes_through_a_symlink(self, tmp_path: Path) -> None:
        real = tmp_path / "dotfiles" / "settings.json"
        real.parent.mkdir()
        real.write_text("{}", encoding="utf-8")
        link = tmp_path / "settings.json"
        try:
            link.symlink_to(real)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        save(link, {"a": 1})
        assert link.is_symlink()
        assert json.loads(real.read_text(encoding="utf-8")) == {"a": 1}

    def test_save_failure_cleans_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(self: Path, target: Path) -> Path:
            raise OSError("denied")

        monkeypatch.setattr(Path, "replace", fail)
        with pytest.raises(InstallError, match="cannot write"):
            save(tmp_path / "s.json", {})
        assert list(tmp_path.iterdir()) == []

    def test_add_keeps_user_hooks_and_is_idempotent(self) -> None:
        data: dict[str, object] = {
            "model": "x",
            "hooks": {"PostToolUse": [{"matcher": "Skill", "hooks": [USER_HOOK]}]},
        }
        items = registrations(Target.CLAUDE, BASE)
        once: Any = add_grouped(data, Path("s"), items)
        twice = add_grouped(once, Path("s"), items)
        assert once == twice
        assert once["model"] == "x"
        groups = once["hooks"]["PostToolUse"]
        assert groups[0] == {"matcher": "Skill", "hooks": [USER_HOOK]}
        assert groups[1]["hooks"][0]["command"] == f"{BASE} hook --harness claude"
        assert "matcher" not in once["hooks"]["UserPromptExpansion"][0]
        assert data["hooks"]["PostToolUse"] == [
            {"matcher": "Skill", "hooks": [USER_HOOK]}
        ]

    def test_strip_removes_only_own_entries(self) -> None:
        own = {"type": "command", "command": f"{BASE} hook --harness claude"}
        data: dict[str, object] = {
            "hooks": {
                "A": [{"hooks": [own, USER_HOOK]}],
                "B": [{"hooks": [own]}],
                "C": "not a list",
                "D": ["odd entry"],
            }
        }
        stripped = strip_grouped(data, Path("s"))
        assert stripped == {
            "hooks": {
                "A": [{"hooks": [USER_HOOK]}],
                "C": "not a list",
                "D": ["odd entry"],
            }
        }
        assert strip_grouped({"hooks": {"B": [{"hooks": [own]}]}}, Path("s")) == {}

    def test_bad_hooks_shapes_are_refused(self) -> None:
        with pytest.raises(InstallError, match="must be an object"):
            strip_grouped({"hooks": []}, Path("s"))
        with pytest.raises(InstallError, match="must be a list"):
            add_grouped(
                {"hooks": {"PostToolUse": "x"}},
                Path("s"),
                registrations(Target.CLAUDE, BASE),
            )

    def test_copilot_file(self) -> None:
        data: Any = add_copilot({}, Path("c"), registrations(Target.COPILOT, BASE))
        assert data["version"] == 1
        (entry,) = data["hooks"]["postToolUse"]
        assert entry["bash"] == entry["powershell"]
        assert entry["matcher"] == "skill"
        assert entry["timeoutSec"] == 30
        assert "matcher" not in data["hooks"]["preCompact"][0]
        assert has_own(data, Target.COPILOT)

    def test_copilot_keeps_other_entries(self) -> None:
        mine = {"type": "command", "bash": "echo mine"}
        user: dict[str, object] = {"version": 1, "hooks": {"postToolUse": [mine]}}
        items = registrations(Target.COPILOT, BASE)
        once: Any = add_copilot(user, Path("c"), items)
        assert add_copilot(once, Path("c"), items) == once
        assert once["hooks"]["postToolUse"][0] == mine
        assert strip_copilot(once, Path("c")) == user
        with pytest.raises(InstallError, match="must be a list"):
            add_copilot({"hooks": {"postToolUse": "x"}}, Path("c"), items)
        assert strip_copilot({"hooks": {"a": "x"}}, Path("c")) == {"hooks": {"a": "x"}}

    def test_copilot_keeps_a_users_other_platform_command(self) -> None:
        own = f"{BASE} hook --harness copilot --event postToolUse"
        mixed = {"type": "command", "bash": own, "powershell": "Write-Host hi"}
        data: dict[str, object] = {"hooks": {"postToolUse": [mixed]}}
        stripped: Any = strip_copilot(data, Path("c"))
        assert stripped["hooks"]["postToolUse"] == [
            {"type": "command", "powershell": "Write-Host hi"}
        ]

    def test_copilot_quoted_launcher_uses_the_call_operator(self) -> None:
        base = '"C:/Program Files/sc/skill-context.exe"'
        items = registrations(Target.COPILOT, base)
        added: Any = add_copilot({}, Path("c"), items)
        entry = added["hooks"]["postToolUse"][0]
        assert entry["bash"].startswith(base)
        assert entry["powershell"] == f"& {entry['bash']}"
        assert is_own(entry["powershell"])
        assert strip_copilot(added, Path("c")).get("hooks") in ({}, None)

    def test_copilot_keeps_a_users_windows_override(self) -> None:
        own = f"{BASE} hook --harness copilot --event postToolUse"
        mixed = {"type": "command", "bash": own, "windows": "user.cmd"}
        data: dict[str, object] = {"hooks": {"postToolUse": [mixed]}}
        stripped: Any = strip_copilot(data, Path("c"))
        assert stripped["hooks"]["postToolUse"] == [
            {"type": "command", "windows": "user.cmd"}
        ]

    def test_has_own(self) -> None:
        assert not has_own({}, Target.CLAUDE)
        assert not has_own(
            {"hooks": {"A": "x", "B": ["y", {"hooks": "z"}]}}, Target.CLAUDE
        )
        added = add_grouped({}, Path("s"), registrations(Target.CODEX, BASE))
        assert has_own(added, Target.CODEX)
        assert not has_own({"hooks": {"a": [{"bash": "echo"}, "x"]}}, Target.COPILOT)


hook_entry = st.fixed_dictionaries(
    {"type": st.just("command"), "command": st.text(max_size=20)}
)
group = st.fixed_dictionaries(
    {"hooks": st.lists(hook_entry, min_size=1, max_size=3)},
    optional={"matcher": st.text(max_size=10)},
)
user_hooks = st.dictionaries(
    st.sampled_from(["PostToolUse", "SessionStart", "Stop", "UserPromptSubmit"]),
    st.lists(group, min_size=1, max_size=3),
    max_size=4,
)


@given(user_hooks)
def test_install_then_uninstall_restores_user_hooks(hooks: dict[str, Any]) -> None:
    user: dict[str, object] = {"hooks": hooks} if hooks else {}
    original = strip_grouped(user, Path("s"))
    installed = add_grouped(user, Path("s"), registrations(Target.CLAUDE, BASE))
    assert strip_grouped(installed, Path("s")) == original


class TestInstaller:
    def test_round_trip(self, tmp_path: Path) -> None:
        installer = Installer(tmp_path, {})
        settings = tmp_path / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
        for target in Target:
            assert not installer.installed(target)
            change = installer.install(target, BASE)
            assert change.action == "installed"
            assert installer.installed(target)
        for target in Target:
            assert installer.uninstall(target).action == "removed"
            assert not installer.installed(target)
        assert json.loads(settings.read_text(encoding="utf-8")) == {"theme": "dark"}
        assert not (tmp_path / ".copilot/hooks/skill-context.json").exists()

    def test_copilot_file_with_user_hooks_survives(self, tmp_path: Path) -> None:
        installer = Installer(tmp_path, {})
        path = installer.path(Target.COPILOT)
        path.parent.mkdir(parents=True)
        user = {"version": 1, "hooks": {"sessionStart": [{"bash": "echo hi"}]}}
        path.write_text(json.dumps(user), encoding="utf-8")
        installer.install(Target.COPILOT, BASE)
        assert installer.uninstall(Target.COPILOT).action == "removed"
        assert json.loads(path.read_text(encoding="utf-8")) == user
        assert installer.uninstall(Target.COPILOT).action == "not installed"

    def test_copilot_uninstall_keeps_a_symlinked_file(self, tmp_path: Path) -> None:
        installer = Installer(tmp_path, {})
        path = installer.path(Target.COPILOT)
        path.parent.mkdir(parents=True)
        real = tmp_path / "dotfiles.json"
        real.write_text("{}", encoding="utf-8")
        try:
            path.symlink_to(real)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        installer.install(Target.COPILOT, BASE)
        assert installer.uninstall(Target.COPILOT).action == "removed"
        assert path.is_symlink()
        assert json.loads(real.read_text(encoding="utf-8")) == {"version": 1}

    def test_uninstall_when_absent(self, tmp_path: Path) -> None:
        installer = Installer(tmp_path, {})
        assert installer.uninstall(Target.CLAUDE).action == "not installed"
        settings = tmp_path / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text("{}", encoding="utf-8")
        assert installer.uninstall(Target.CLAUDE).action == "not installed"

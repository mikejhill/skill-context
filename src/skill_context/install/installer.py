"""Install, remove, and report skill-context's hooks per harness."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from skill_context.install.config import (
    add_copilot,
    add_grouped,
    has_own,
    load,
    save,
    strip_copilot,
    strip_grouped,
)
from skill_context.install.plan import Target, config_path, registrations

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class Change:
    """What happened to one harness's configuration file."""

    target: Target
    path: Path
    action: str


@dataclass(frozen=True, slots=True)
class Installer:
    """Edit user-level harness configuration under `home`."""

    home: Path
    env: Mapping[str, str]

    def path(self, target: Target) -> Path:
        """The configuration file skill-context edits for the harness."""
        return config_path(target, self.home, self.env)

    def install(self, target: Target, base: str) -> Change:
        """Register the hooks, replacing any earlier skill-context entries."""
        path = self.path(target)
        items = registrations(target, base)
        add = add_copilot if target is Target.COPILOT else add_grouped
        save(path, add(load(path), path, items))
        return Change(target, path, "installed")

    def uninstall(self, target: Target) -> Change:
        """Remove skill-context's hooks and nothing else.

        A Copilot hooks file left with no hooks is deleted.
        """
        path = self.path(target)
        if not path.exists():
            return Change(target, path, "not installed")
        data = load(path)
        if not has_own(data, target):
            return Change(target, path, "not installed")
        strip = strip_copilot if target is Target.COPILOT else strip_grouped
        remaining = strip(data, path)
        standalone = not path.is_symlink()
        if target is Target.COPILOT and standalone and set(remaining) <= {"version"}:
            path.unlink()
        else:
            save(path, remaining)
        return Change(target, path, "removed")

    def installed(self, target: Target) -> bool:
        """Whether the harness's configuration holds a skill-context hook."""
        path = self.path(target)
        return path.exists() and has_own(load(path), target)

"""Install, remove, and report skill-context's hooks per harness."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from skill_context.install.config import (
    add_grouped,
    copilot_file,
    has_own,
    load,
    save,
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
        if target is Target.COPILOT:
            save(path, copilot_file(items))
        else:
            save(path, add_grouped(load(path), path, items))
        return Change(target, path, "installed")

    def uninstall(self, target: Target) -> Change:
        """Remove skill-context's hooks and nothing else."""
        path = self.path(target)
        if not path.exists():
            return Change(target, path, "not installed")
        if target is Target.COPILOT:
            path.unlink()
            return Change(target, path, "removed")
        data = load(path)
        if not has_own(data, target):
            return Change(target, path, "not installed")
        save(path, strip_grouped(data, path))
        return Change(target, path, "removed")

    def installed(self, target: Target) -> bool:
        """Whether the harness's configuration holds a skill-context hook."""
        path = self.path(target)
        return path.exists() and has_own(load(path), target)

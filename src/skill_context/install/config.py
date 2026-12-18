"""Merge skill-context's hooks into a harness's JSON configuration."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path

from skill_context.exceptions import InstallError
from skill_context.install.plan import (
    TIMEOUT_SECONDS,
    Registration,
    Target,
    is_own,
)

JsonObject = dict[str, object]


def load(path: Path) -> JsonObject:
    """Read a JSON object file; a missing file is an empty object.

    Raises:
        InstallError: The file exists but is not a JSON object, so writing it
            would lose the user's settings.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as err:
        raise InstallError(f"cannot read {path}: {err}") from err
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError as err:
        raise InstallError(f"{path} is not valid JSON ({err}); fix it first") from err
    if not isinstance(data, dict):
        raise InstallError(f"{path} must hold a JSON object; fix it first")
    return {str(key): value for key, value in data.items()}


def save(path: Path, data: Mapping[str, object]) -> None:
    """Write JSON atomically, so a crash never leaves a half-written file.

    A symlinked file (for example from a dotfiles repository) is written
    through, so the link keeps pointing at the managed file.
    """
    path = path.resolve() if path.is_symlink() else path
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        Path(temp).replace(path)
    except OSError as err:
        Path(temp).unlink(missing_ok=True)
        raise InstallError(f"cannot write {path}: {err}") from err


def _hooks(data: JsonObject, path: Path) -> dict[str, object]:
    raw = data.get("hooks", {})
    if not isinstance(raw, dict):
        raise InstallError(f"'hooks' in {path} must be an object; fix it first")
    hooks: JsonObject = {str(key): value for key, value in raw.items()}
    data["hooks"] = hooks
    return hooks


def strip_grouped(data: JsonObject, path: Path) -> JsonObject:
    """Remove skill-context entries from Claude/Codex style `hooks` groups."""
    result = copy.deepcopy(data)
    hooks = _hooks(result, path)
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept: list[object] = []
        for group in groups:
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                inner = [h for h in group["hooks"] if not _is_own_entry(h)]
                if not inner:
                    continue
                group = {**group, "hooks": inner}  # noqa: PLW2901
            kept.append(group)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del result["hooks"]
    return result


def _is_own_entry(entry: object) -> bool:
    return isinstance(entry, dict) and is_own(entry.get("command"))


def add_grouped(
    data: JsonObject, path: Path, items: tuple[Registration, ...]
) -> JsonObject:
    """Add Claude/Codex style hook groups after removing earlier ones."""
    result = strip_grouped(data, path)
    hooks = _hooks(result, path)
    for item in items:
        group: JsonObject = {}
        if item.matcher is not None:
            group["matcher"] = item.matcher
        group["hooks"] = [
            {"type": "command", "command": item.command, "timeout": TIMEOUT_SECONDS}
        ]
        groups = hooks.setdefault(item.event, [])
        if not isinstance(groups, list):
            raise InstallError(f"hooks.{item.event} in {path} must be a list")
        groups.append(group)
    return result


_COPILOT_COMMANDS = ("bash", "powershell", "command", "windows", "linux", "osx")


def _is_own_copilot(entry: object) -> bool:
    return isinstance(entry, dict) and any(
        is_own(entry.get(key)) for key in _COPILOT_COMMANDS
    )


def _strip_copilot_entry(entry: object) -> object | None:
    """The entry without skill-context's commands; None when nothing is left."""
    if not isinstance(entry, dict) or not _is_own_copilot(entry):
        return entry
    kept = {
        k: v for k, v in entry.items() if not (k in _COPILOT_COMMANDS and is_own(v))
    }
    return kept if any(k in kept for k in _COPILOT_COMMANDS) else None


def strip_copilot(data: JsonObject, path: Path) -> JsonObject:
    """Remove skill-context commands from a Copilot hooks file, keeping the rest.

    An entry that also runs a user's command on another platform keeps that
    command.
    """
    result = copy.deepcopy(data)
    hooks = _hooks(result, path)
    for event in list(hooks):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        kept = [e for e in map(_strip_copilot_entry, entries) if e is not None]
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        del result["hooks"]
    return result


def powershell_command(command: str) -> str:
    """`command` for PowerShell: a quoted program needs the `&` call operator."""
    return f"& {command}" if command.startswith(("'", '"')) else command


def add_copilot(
    data: JsonObject, path: Path, items: tuple[Registration, ...]
) -> JsonObject:
    """Add Copilot CLI (version 1) hook entries after removing earlier ones."""
    result = strip_copilot(data, path)
    result.setdefault("version", 1)
    hooks = _hooks(result, path)
    for item in items:
        entry: JsonObject = {
            "type": "command",
            "bash": item.command,
            "powershell": powershell_command(item.command),
            "timeoutSec": TIMEOUT_SECONDS,
        }
        if item.matcher is not None:
            entry["matcher"] = item.matcher
        entries = hooks.setdefault(item.event, [])
        if not isinstance(entries, list):
            raise InstallError(f"hooks.{item.event} in {path} must be a list")
        entries.append(entry)
    return result


def has_own(data: Mapping[str, object], target: Target) -> bool:
    """Whether the configuration already holds a skill-context hook."""
    hooks = data.get("hooks")
    if not isinstance(hooks, Mapping):
        return False
    for groups in hooks.values():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if target is Target.COPILOT:
                own = _is_own_copilot(group)
            else:
                inner = group.get("hooks") if isinstance(group, dict) else None
                own = isinstance(inner, list) and any(_is_own_entry(h) for h in inner)
            if own:
                return True
    return False

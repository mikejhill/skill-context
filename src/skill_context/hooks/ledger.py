"""Remember what a session was already given, so each context is injected once."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import env_folder

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

STALE_AFTER_SECONDS = 14 * 24 * 3600


def cache_dir(home: Path, env: Mapping[str, str], platform: str = sys.platform) -> Path:
    """The per-user cache folder for session records.

    `SKILL_CONTEXT_CACHE_DIR` overrides it.
    """
    if env.get("SKILL_CONTEXT_CACHE_DIR", "") != "":
        return env_folder(env, "SKILL_CONTEXT_CACHE_DIR", home)
    if platform == "win32":
        base = env_folder(env, "LOCALAPPDATA", home / "AppData" / "Local")
    elif platform == "darwin":
        base = home / "Library" / "Caches"
    else:
        base = env_folder(env, "XDG_CACHE_HOME", home / ".cache")
    return base / "agent-skills" / "skill-context" / "sessions"


class Ledger:
    """Per-session record of injected (skill, context, body hash) keys."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _file(self, session_id: str) -> Path:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
        return self._folder / f"{digest}.json"

    def seen(self, session_id: str) -> set[str]:
        """Keys already injected in the session; unreadable records count as empty."""
        try:
            data = json.loads(self._file(session_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        return (
            {item for item in data if isinstance(item, str)}
            if isinstance(data, list)
            else set()
        )

    def record(self, session_id: str, keys: Iterable[str]) -> None:
        """Add keys to the session's record."""
        merged = sorted(self.seen(session_id) | set(keys))
        self._folder.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self._folder, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(merged, stream)
            Path(temp).replace(self._file(session_id))
        except OSError:
            Path(temp).unlink(missing_ok=True)
            raise
        self._prune()

    def reset(self, session_id: str) -> None:
        """Forget the session's injections, after the conversation lost them."""
        self._file(session_id).unlink(missing_ok=True)

    def _prune(self) -> None:
        cutoff = time.time() - STALE_AFTER_SECONDS
        for path in self._folder.glob("*.json"):
            with contextlib.suppress(OSError):
                if path.stat().st_mtime < cutoff:
                    path.unlink()

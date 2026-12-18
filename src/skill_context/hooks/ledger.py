"""Remember what a session was already given, so each context is injected once."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import env_folder

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

STALE_AFTER_SECONDS = 14 * 24 * 3600
LOCK_WAIT_SECONDS = 2.0
LOCK_STALE_SECONDS = 10.0
_RECORD = re.compile(r"^sc-[0-9a-f]{32}\.json$")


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
    """Per-session record of the version of each context last injected.

    Keys name a skill and a context; values fingerprint what was injected.
    A context is injected again only when its fingerprint differs from the
    last one recorded, so switching back to an earlier version re-injects it.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _file(self, session_id: str) -> Path:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
        return self._folder / f"sc-{digest}.json"

    def recorded(self, session_id: str) -> dict[str, str]:
        """The last fingerprint per key; unreadable records count as empty."""
        try:
            data = json.loads(self._file(session_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(k): v for k, v in data.items() if isinstance(v, str)}

    def update(
        self, session_id: str, choose: Callable[[Mapping[str, str]], Mapping[str, str]]
    ) -> None:
        """Let `choose` see the record and return the entries it delivered.

        The read, the choice, and the write happen under a per-session lock,
        so hooks running at once for one session never inject a context twice.
        """
        self._folder.mkdir(parents=True, exist_ok=True)
        with self._lock(session_id):
            current = self.recorded(session_id)
            delivered = choose(current)
            if delivered:
                self._write(session_id, {**current, **delivered})
        if delivered:
            # Housekeeping must never cost an injection that is already recorded.
            with contextlib.suppress(OSError):
                self._prune()

    def reset(self, session_id: str) -> None:
        """Forget the session's injections, after the conversation lost them."""
        if not self._folder.is_dir():
            return
        with self._lock(session_id):
            self._file(session_id).unlink(missing_ok=True)

    def _write(self, session_id: str, data: Mapping[str, str]) -> None:
        handle, temp = tempfile.mkstemp(dir=self._folder, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(dict(sorted(data.items())), stream)
            Path(temp).replace(self._file(session_id))
        except OSError:
            Path(temp).unlink(missing_ok=True)
            raise

    @contextlib.contextmanager
    def _lock(self, session_id: str) -> Generator[None]:
        lock = self._file(session_id).with_suffix(".lock")
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                lock.mkdir()
                break
            except FileExistsError:
                with contextlib.suppress(OSError):
                    if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                        lock.rmdir()
                        continue
                if time.monotonic() > deadline:
                    raise TimeoutError(f"session record is locked: {lock}") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                lock.rmdir()

    def _prune(self) -> None:
        """Delete this tool's own stale records; nothing else in the folder."""
        cutoff = time.time() - STALE_AFTER_SECONDS
        for path in self._folder.iterdir():
            if not _RECORD.match(path.name):
                continue
            with contextlib.suppress(OSError):
                if path.stat().st_mtime < cutoff:
                    path.unlink()

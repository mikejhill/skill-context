"""Entry point: `skill-context` and `python -m skill_context`."""

from __future__ import annotations

import io
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, TextIO

from skill_context.cli import CommandLine, Commands
from skill_context.exceptions import AppError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

LOG = logging.getLogger("skill_context")


class Application:
    """Parse arguments, run the command, and map failures to exit codes."""

    @staticmethod
    def main() -> NoReturn:
        """Run with the process's arguments and streams, then exit.

        Hooks exchange UTF-8 JSON, whatever the console's code page is.
        """
        argv = sys.argv[1:]
        try:
            for stream in (sys.stdin, sys.stdout, sys.stderr):
                if isinstance(stream, io.TextIOWrapper):
                    stream.reconfigure(encoding="utf-8", errors="replace")
            home, cwd = Path.home(), Path.cwd()
        except (OSError, RuntimeError) as err:
            if not Application.is_hook(argv):
                raise
            sys.exit(Application.hook_failed(err))
        sys.exit(
            Application.run(
                argv,
                stdin=sys.stdin,
                stdout=sys.stdout,
                env=os.environ,
                home=home,
                cwd=cwd,
            )
        )

    @staticmethod
    def run(  # noqa: PLR0913 - every input is injected for tests
        argv: Sequence[str],
        *,
        stdin: TextIO,
        stdout: TextIO,
        env: Mapping[str, str],
        home: Path,
        cwd: Path,
    ) -> int:
        """Run one command; return its exit code."""
        try:
            invocation = CommandLine.parse(argv, cwd)
        except AppError as err:
            sys.stderr.write(f"{err}\n")
            # A stale or mistyped hook registration must not block the harness.
            return 0 if Application.is_hook(argv) else err.exit_code
        logging.basicConfig(
            level=logging.DEBUG if invocation.verbose else logging.WARNING,
            format="skill-context: %(levelname)s: %(message)s",
            stream=sys.stderr,
        )
        commands = Commands(home=home, env=env, stdin=stdin, stdout=stdout)
        if invocation.command == "hook":
            try:
                return commands.run(invocation)
            except (Exception, KeyboardInterrupt) as err:  # noqa: BLE001 - a hook never fails its harness
                return Application.hook_failed(err)
        try:
            return commands.run(invocation)
        except KeyboardInterrupt:
            return 130
        except AppError as err:
            LOG.error("%s", err)  # noqa: TRY400 - expected failures need no traceback
            return err.exit_code

    @staticmethod
    def is_hook(argv: Sequence[str]) -> bool:
        """Whether the first command word is `hook`."""
        words = [arg for arg in argv if not arg.startswith("-")]
        return bool(words) and words[0] == "hook"

    @staticmethod
    def hook_failed(err: BaseException) -> int:
        """A hook never blocks the harness: log the failure and inject nothing."""
        LOG.warning("hook skipped: %s", err)
        return 0


if __name__ == "__main__":
    Application.main()

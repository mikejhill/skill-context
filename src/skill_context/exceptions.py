"""Errors the command line reports to the user with an exit code."""

from __future__ import annotations

from typing import ClassVar


class AppError(Exception):
    """An expected failure, reported as one message without a traceback."""

    exit_code: ClassVar[int] = 1


class UsageError(AppError):
    """The command line was used incorrectly."""

    exit_code: ClassVar[int] = 2


class ContextFileError(AppError):
    """A context file cannot be read or has invalid frontmatter."""


class InstallError(AppError):
    """A harness configuration file cannot be read or written safely."""

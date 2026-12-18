"""The command line: parse arguments and run one command."""

from __future__ import annotations

import argparse
import json
import shutil
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, TextIO, override

from skill_context import VERSION
from skill_context.contexts.discovery import discover
from skill_context.contexts.model import Severity
from skill_context.contexts.render import render
from skill_context.contexts.resolve import Request, effective, resolve
from skill_context.exceptions import UsageError
from skill_context.hooks.ledger import Ledger, cache_dir
from skill_context.hooks.payload import Harness
from skill_context.hooks.runner import HookRunner
from skill_context.install.installer import Installer
from skill_context.install.plan import Target, is_launcher

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from skill_context.contexts.model import ContextFile

PROGRAM = "skill-context"
_DEV_VERSION = "0.0.0"


@dataclass(frozen=True, slots=True)
class Invocation:
    """Parsed arguments for one command."""

    command: str
    cwd: Path
    skill: str | None = None
    harness: str | None = None
    event: str | None = None
    targets: tuple[Target, ...] = ()
    base: str | None = None
    as_json: bool = False
    verbose: bool = False


class _Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        raise UsageError(f"{self.prog}: {message}")


def _targets(value: str) -> tuple[Target, ...]:
    try:
        return tuple(Target(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as err:
        choices = ", ".join(t.value for t in Target)
        raise argparse.ArgumentTypeError(f"choose from {choices}") from err


def _add_cwd(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cwd", type=Path, default=None, help="folder to resolve from")


class CommandLine:
    """Build the argument parser and turn arguments into an `Invocation`."""

    @staticmethod
    def parser() -> argparse.ArgumentParser:
        """The full parser, with one subcommand per action."""
        parser = _Parser(
            prog=PROGRAM,
            description="Inject user and organization context into agent skills.",
        )
        parser.add_argument("--version", action="version", version=VERSION)
        parser.add_argument("-v", "--verbose", action="store_true", help="log details")
        commands = parser.add_subparsers(dest="command", required=True)

        resolve_cmd = commands.add_parser("resolve", help="print context for a skill")
        resolve_cmd.add_argument("skill")
        resolve_cmd.add_argument("--harness", help="claude, codex, copilot, ...")
        _add_cwd(resolve_cmd)
        resolve_cmd.add_argument("--json", action="store_true", dest="as_json")

        hook = commands.add_parser("hook", help="answer a harness hook (stdin JSON)")
        hook.add_argument(
            "--harness", required=True, choices=[h.value for h in Harness]
        )
        hook.add_argument("--event", help="event name, when the payload lacks it")
        _add_cwd(hook)

        for name, text in (
            ("check", "validate every context file"),
            ("list", "list contexts and whether each is in effect"),
        ):
            sub = commands.add_parser(name, help=text)
            _add_cwd(sub)
            sub.add_argument("--json", action="store_true", dest="as_json")

        commands.add_parser("instruction", help="print the fallback instruction")

        every = ",".join(t.value for t in Target)
        for name, text in (
            ("install", "register hooks in each harness's user configuration"),
            ("uninstall", "remove skill-context's hooks"),
        ):
            sub = commands.add_parser(name, help=text)
            sub.add_argument("--harness", type=_targets, default=_targets(every))
            if name == "install":
                sub.add_argument(
                    "--command",
                    dest="base",
                    help="how hooks start skill-context "
                    "(default: uvx skill-context@VERSION)",
                )
        doctor = commands.add_parser("doctor", help="show roots and installed hooks")
        _add_cwd(doctor)
        return parser

    @staticmethod
    def parse(argv: Sequence[str], cwd: Path) -> Invocation:
        """Parse `argv`; relative `--cwd` values resolve against `cwd`."""
        args = CommandLine.parser().parse_args(list(argv))
        given = getattr(args, "cwd", None)
        folder = (cwd / given) if given is not None else cwd
        try:
            if "\0" in str(folder):
                raise ValueError("embedded null character")  # noqa: TRY301 - one message for every platform
            resolved = folder.resolve()
        except (OSError, ValueError, RuntimeError) as err:
            msg = f"cannot use folder {given!r}: {err}"
            raise UsageError(msg) from err
        harness = getattr(args, "harness", None)
        return Invocation(
            command=args.command,
            cwd=resolved,
            skill=getattr(args, "skill", None),
            harness=harness if isinstance(harness, str) else None,
            event=getattr(args, "event", None),
            targets=harness if isinstance(harness, tuple) else (),
            base=getattr(args, "base", None),
            as_json=getattr(args, "as_json", False),
            verbose=args.verbose,
        )


def instruction_text() -> str:
    """The fallback instruction shipped with the package."""
    return (
        resources.files("skill_context.resources")
        .joinpath("instruction.md")
        .read_text(encoding="utf-8")
    )


def default_base(version: str) -> str:
    """How installed hooks start skill-context: a pinned `uvx` run."""
    if version == _DEV_VERSION:
        raise UsageError(
            "this is an unreleased build; pass --command to say how hooks run it"
        )
    return f"uvx {PROGRAM}@{version}"


def _describe(context: ContextFile) -> dict[str, object]:
    return {
        "name": context.name,
        "skills": list(context.skills),
        "description": context.description,
        "path": str(context.path),
        "base_directory": str(context.base_directory),
        "bundled_files": list(context.bundled_files),
        "enabled": context.enabled,
        "harnesses": None if context.harnesses is None else list(context.harnesses),
        "workspaces": None if context.workspaces is None else list(context.workspaces),
        "metadata": dict(context.metadata),
    }


@dataclass(frozen=True, slots=True)
class Commands:
    """Run an `Invocation` against real files and streams."""

    home: Path
    env: Mapping[str, str]
    stdin: TextIO
    stdout: TextIO

    def run(self, invocation: Invocation) -> int:
        """Run the command; return the exit code."""
        handlers: dict[str, Callable[[Invocation], int]] = {
            "resolve": self._resolve,
            "hook": self._hook,
            "check": self._check,
            "list": self._list,
            "instruction": self._instruction,
            "install": self._install,
            "uninstall": self._uninstall,
            "doctor": self._doctor,
        }
        return handlers[invocation.command](invocation)

    def _write(self, text: str) -> None:
        if text:
            self.stdout.write(text if text.endswith("\n") else f"{text}\n")

    def _resolve(self, invocation: Invocation) -> int:
        catalog = discover(invocation.cwd, self.home)
        request = Request(
            skill=invocation.skill or "",
            cwd=invocation.cwd,
            home=self.home,
            harness=invocation.harness,
        )
        found = resolve(catalog, request)
        if invocation.as_json:
            self._write(
                json.dumps([_describe(c) for c in found], indent=2, default=str)
            )
        else:
            self._write(render(request.skill, found, harness=request.harness).text)
        return 0

    def _hook(self, invocation: Invocation) -> int:
        runner = HookRunner(
            home=self.home, env=self.env, ledger=Ledger(cache_dir(self.home, self.env))
        )
        harness = Harness(invocation.harness)
        self._write(
            runner.run(harness, self.stdin.read(), invocation.cwd, invocation.event)
        )
        return 0

    def _check(self, invocation: Invocation) -> int:
        catalog = discover(invocation.cwd, self.home)
        _, duplicates = effective(catalog.contexts)
        problems = [*catalog.problems, *duplicates]
        errors = sum(p.severity is Severity.ERROR for p in problems)
        if invocation.as_json:
            self._write(
                json.dumps(
                    [
                        {
                            "path": str(p.path),
                            "severity": str(p.severity),
                            "message": p.message,
                        }
                        for p in problems
                    ],
                    indent=2,
                )
            )
        else:
            for problem in problems:
                self._write(str(problem))
            self._write(
                f"{len(catalog.contexts)} contexts in {len(catalog.roots)} roots, "
                f"{errors} errors, {len(problems) - errors} warnings"
            )
        return 1 if errors else 0

    def _list(self, invocation: Invocation) -> int:
        catalog = discover(invocation.cwd, self.home)
        survivors, _ = effective(catalog.contexts)
        active = {id(c) for c in survivors}
        states = [
            "replaced"
            if id(c) not in active
            else ("active" if c.enabled else "disabled")
            for c in catalog.contexts
        ]
        if invocation.as_json:
            rows = [
                {**_describe(c), "state": s}
                for c, s in zip(catalog.contexts, states, strict=True)
            ]
            self._write(json.dumps(rows, indent=2, default=str))
            return 0
        for context, state in zip(catalog.contexts, states, strict=True):
            skills = ", ".join(context.skills)
            self._write(f"{context.name}  [{state}]  skills: {skills}  {context.path}")
        if not catalog.contexts:
            self._write("no contexts found")
        return 0

    def _instruction(self, _: Invocation) -> int:
        self._write(instruction_text())
        return 0

    def _install(self, invocation: Invocation) -> int:
        base = invocation.base or default_base(VERSION)
        if not is_launcher(base):
            raise UsageError(
                "--command must be a plain skill-context launcher: "
                "'uvx skill-context@1.0.0', 'uv tool run skill-context', "
                "'python -m skill_context', or a path to the skill-context "
                "executable, so its hooks can be found and removed later"
            )
        installer = Installer(self.home, self.env)
        for target in invocation.targets:
            change = installer.install(target, base)
            self._write(f"{change.target}: {change.action} in {change.path}")
        if Target.CODEX in invocation.targets:
            self._write(
                "codex: review and trust the new hooks with /hooks before they run"
            )
        return 0

    def _uninstall(self, invocation: Invocation) -> int:
        installer = Installer(self.home, self.env)
        for target in invocation.targets:
            change = installer.uninstall(target)
            self._write(f"{change.target}: {change.action} ({change.path})")
        return 0

    def _doctor(self, invocation: Invocation) -> int:
        catalog = discover(invocation.cwd, self.home)
        self._write(f"{PROGRAM} {VERSION}")
        self._write(f"uvx: {shutil.which('uvx') or 'not found on PATH'}")
        self._write("roots (farthest first):")
        for root in catalog.roots:
            self._write(f"  {root.path}")
        if not catalog.roots:
            self._write("  none")
        self._write(
            f"contexts: {len(catalog.contexts)}, problems: {len(catalog.problems)}"
        )
        installer = Installer(self.home, self.env)
        for target in Target:
            state = "installed" if installer.installed(target) else "not installed"
            self._write(f"{target}: hooks {state} ({installer.path(target)})")
        self._write(f"session cache: {cache_dir(self.home, self.env)}")
        return 0

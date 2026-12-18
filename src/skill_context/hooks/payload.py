"""Read a harness hook payload: which skills loaded, and in which session."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


class Harness(StrEnum):
    """A harness whose hooks this tool understands."""

    CLAUDE = "claude"
    CODEX = "codex"
    COPILOT = "copilot"


@dataclass(frozen=True, slots=True)
class HookEvent:
    """What one hook invocation means for skill context.

    Attributes:
        event: The hook event name as the harness spells it.
        skills: Skills this event loaded (direct tool use) or mentioned.
        mentioned: Names that came from the user's prompt; they count only
            when an installed skill has that name.
        session_id: The harness session, when the payload names one.
        cwd: The session's working directory.
        reset: The conversation was compacted or cleared, so earlier
            injections are gone.
        agent_id: The subagent the event came from, when the payload names
            one; each subagent has its own conversation.
    """

    event: str
    cwd: Path
    session_id: str | None = None
    skills: tuple[str, ...] = ()
    mentioned: tuple[str, ...] = ()
    reset: bool = False
    agent_id: str | None = None


_RESET_SOURCES = frozenset({"compact", "clear"})
_SKILL_OPERAND = re.compile(
    r"(?:^|[/\\])skills[/\\]([^/\\]+)[/\\]SKILL\.md$", re.IGNORECASE
)
_REDIRECT = re.compile(r"(?P<op>\d*>>?|<<-?|<)(?P<target>.*)", re.DOTALL)
_PROGRAM_READERS = frozenset({"sed", "awk"})
_PROGRAM_OPTIONS = frozenset({"-e", "-f", "--expression", "--file"})
_READERS = frozenset(
    {
        "cat",
        "type",
        "get-content",
        "gc",
        "sed",
        "head",
        "tail",
        "less",
        "more",
        "bat",
        "nl",
        "awk",
    }
)
_SHELL = re.compile(
    r"""^(?:\S*[/\\])?(?:bash|sh|zsh|pwsh|powershell|cmd)(?:\.exe)?"""
    r"""(?:\s+[-/]\w+)*\s+""",
    re.IGNORECASE,
)
_SHELLS = frozenset({"bash", "sh", "zsh", "pwsh", "powershell", "cmd"})
_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
_DOLLAR_MENTION = re.compile(rf"(?<![\w$])\$({_NAME})")
_SLASH_COMMAND = re.compile(rf"^\s*/((?:{_NAME}:)?{_NAME})(?=\s|$)")


def _text(payload: Mapping[str, object], key: str) -> str | None:
    value = payload.get(key)
    return value if isinstance(value, str) and value else None


def _mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    if not isinstance(value, Mapping):
        return {}
    return {str(key): item for key, item in value.items()}


def _cwd(payload: Mapping[str, object], fallback: Path) -> Path:
    value = _text(payload, "cwd")
    if value is None:
        return fallback
    # A relative cwd resolves against the hook's own folder; an absolute one,
    # in either platform's form, stands as given.
    if PureWindowsPath(value).is_absolute() and not Path(value).is_absolute():
        return Path(value)  # another platform's path, as recorded; keep it
    path = Path(value) if Path(value).is_absolute() else fallback / value
    try:
        return path.resolve()
    except (OSError, ValueError, RuntimeError):
        return path


def _unique(items: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for item in items if item))


def skills_in_command(command: str) -> tuple[str, ...]:
    """Skill names whose `skills/<name>/SKILL.md` a shell command prints.

    Only paths in a command segment that starts with a file reader count, so
    listing, staging, or diffing a skill file does not.
    """
    found: list[str] = []
    inner = _SHELL.sub("", command.strip(), count=1)
    whole = _words(inner)
    # A script quoted whole (`bash -lc 'cat x'`) is one word; unwrap it.
    if len(whole) == 1 and inner[:1] in {'"', "'"}:
        inner = whole[0]
    for segment in _segments(inner):
        words = _words(segment.strip().lstrip("&"))
        if words and _reader(words[0]):
            for operand in _file_operands(words):
                match = _SKILL_OPERAND.search(operand)
                if match is not None:
                    found.append(match.group(1))
    return _unique(found)


def _words(segment: str) -> list[str]:
    """Split on whitespace outside quotes and drop the quotes; keep backslashes."""
    words: list[str] = []
    current: list[str] = []
    quote = ""
    started = False
    for char in segment:
        if quote:
            if char == quote:
                quote = ""
            else:
                current.append(char)
        elif char in "\"'":
            quote, started = char, True
        elif char.isspace():
            if started:
                words.append("".join(current))
            current.clear()
            started = False
        else:
            current.append(char)
            started = True
    if started:
        words.append("".join(current))
    return words


def _file_operands(words: list[str]) -> list[str]:
    """The reader's file arguments: no options, and no sed or awk program."""
    program = _base(words[0]) in _PROGRAM_READERS
    operands: list[str] = []
    skip = False
    for word in words[1:]:
        redirect = _REDIRECT.fullmatch(word)
        if skip:
            skip = False
        elif redirect is not None:
            # `< file` is read; `> file`, `2>> log`, and `<< EOF` are not.
            target = redirect.group("target")
            if redirect.group("op") == "<":
                if target:
                    operands.append(target)
            else:
                skip = not target
        elif word in _PROGRAM_OPTIONS and program:
            skip, program = True, False
        elif not word.startswith("-"):
            operands.append(word)
    # Without -e or -f, sed's and awk's first operand is the program itself.
    return operands[1:] if program else operands


def _segments(command: str) -> list[str]:
    """Split on `;`, `|`, `&&`, `||`, and newlines outside quotes."""
    segments: list[str] = []
    current: list[str] = []
    quote = ""
    for char in command:
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char in ";|\n" or (char == "&" and current[-1:] == ["&"]):
            if char == "&":
                current.pop()
            segments.append("".join(current))
            current = []
            continue
        current.append(char)
    segments.append("".join(current))
    return segments


def _from_argv(argv: list[str]) -> str:
    """One command line from an argument array, keeping each argument whole.

    A shell invocation (`pwsh -Command <script>`, `bash -lc <script>`) yields
    its script, so a shell path with spaces cannot hide the read.
    """
    if len(argv) > 1 and _is_shell(argv[0]):
        return argv[-1]
    return " ".join(f'"{part}"' if " " in part else part for part in argv)


def _is_shell(word: str) -> bool:
    name = word.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return name.removesuffix(".exe") in _SHELLS


def _base(word: str) -> str:
    name = word.strip("\"'").replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return name.removesuffix(".exe")


def _reader(word: str) -> bool:
    return _base(word) in _READERS


def _claude(payload: Mapping[str, object], event: str, cwd: Path) -> HookEvent:
    session = _text(payload, "session_id")
    if event in {"PreToolUse", "PostToolUse"} and payload.get("tool_name") == "Skill":
        tool_input = _mapping(payload.get("tool_input"))
        skill = _text(tool_input, "skill") or _text(tool_input, "command")
        return HookEvent(event, cwd, session, skills=_unique([skill or ""]))
    if event == "UserPromptExpansion":
        name = (_text(payload, "command_name") or "").lstrip("/")
        return HookEvent(event, cwd, session, skills=_unique([name]))
    return _reset_event(payload, event, cwd, session)


def _codex(payload: Mapping[str, object], event: str, cwd: Path) -> HookEvent:
    session = _text(payload, "session_id")
    if event in {"PreToolUse", "PostToolUse"}:
        command = _mapping(payload.get("tool_input")).get("command")
        if isinstance(command, list):
            command = _from_argv([str(part) for part in command])
        found = skills_in_command(command) if isinstance(command, str) else ()
        return HookEvent(event, cwd, session, skills=found)
    if event == "UserPromptSubmit":
        prompt = _text(payload, "prompt") or ""
        mentioned = _unique(_DOLLAR_MENTION.findall(prompt))
        return HookEvent(event, cwd, session, mentioned=mentioned)
    return _reset_event(payload, event, cwd, session)


def _copilot(payload: Mapping[str, object], event: str, cwd: Path) -> HookEvent:
    session = _text(payload, "sessionId") or _text(payload, "session_id")
    kind = event.casefold()
    if kind in {"posttooluse", "pretooluse"}:
        tool = _text(payload, "toolName") or _text(payload, "tool_name")
        if tool != "skill":
            return HookEvent(event, cwd, session)
        args = _mapping(payload.get("toolArgs", payload.get("tool_input")))
        skill = _text(args, "skill") or ""
        return HookEvent(event, cwd, session, skills=_unique([skill]))
    if kind == "userpromptsubmitted":
        match = _SLASH_COMMAND.match(_text(payload, "prompt") or "")
        mentioned = (match.group(1),) if match else ()
        return HookEvent(event, cwd, session, mentioned=mentioned)
    return _reset_event(payload, event, cwd, session)


def _reset_event(
    payload: Mapping[str, object], event: str, cwd: Path, session: str | None
) -> HookEvent:
    compacting = event.casefold() in {"precompact", "postcompact"}
    restarted = event.casefold() == "sessionstart" and (
        _text(payload, "source") in _RESET_SOURCES
    )
    return HookEvent(event, cwd, session, reset=compacting or restarted)


_PARSERS: dict[Harness, Callable[[Mapping[str, object], str, Path], HookEvent]] = {
    Harness.CLAUDE: _claude,
    Harness.CODEX: _codex,
    Harness.COPILOT: _copilot,
}


def parse(
    harness: Harness, payload: Mapping[str, object], cwd: Path, event: str | None = None
) -> HookEvent:
    """Interpret a payload. `event` overrides the payload's own event name.

    Copilot's payloads do not name their event, so its hooks pass it.
    """
    name = (
        event
        or _text(payload, "hook_event_name")
        or _text(payload, "hookEventName")
        or ""
    )
    hook = _PARSERS[harness](payload, name, _cwd(payload, cwd))
    agent = _text(payload, "agentId") or _text(payload, "agent_id")
    return hook if agent is None else replace(hook, agent_id=agent)

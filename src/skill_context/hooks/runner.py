"""Answer one hook invocation."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import discover
from skill_context.contexts.render import fingerprint, render
from skill_context.contexts.resolve import Request, resolve
from skill_context.hooks.installed import is_installed, skill_folders
from skill_context.hooks.output import hook_output
from skill_context.hooks.payload import parse

LOG = logging.getLogger("skill_context")

if TYPE_CHECKING:
    from pathlib import Path

    from skill_context.contexts.model import ContextFile
    from skill_context.hooks.ledger import Ledger
    from skill_context.hooks.payload import Harness, HookEvent


@dataclass(frozen=True, slots=True)
class HookRunner:
    """Resolve and render context for the skills a hook payload names."""

    home: Path
    env: Mapping[str, str]
    ledger: Ledger

    def run(
        self, harness: Harness, raw: str, cwd: Path, event: str | None = None
    ) -> str:
        """The hook's stdout: harness JSON, or empty when nothing applies."""
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, Mapping):
            return ""
        hook = parse(harness, payload, cwd, event)
        if hook.reset:
            if hook.session_id is not None:
                self.ledger.reset(hook.session_id)
            return ""
        skills = self._skills(harness, hook)
        if not skills:
            return ""
        text = self._inject(harness, hook, skills)
        return hook_output(harness, hook.event, text) if text else ""

    def _skills(self, harness: Harness, hook: HookEvent) -> tuple[str, ...]:
        if not hook.mentioned:
            return hook.skills
        folders = skill_folders(harness, hook.cwd, self.home, self.env)
        mentioned = tuple(n for n in hook.mentioned if is_installed(n, folders))
        return tuple(dict.fromkeys((*hook.skills, *mentioned)))

    def _inject(
        self, harness: Harness, hook: HookEvent, skills: tuple[str, ...]
    ) -> str:
        catalog = discover(hook.cwd, self.home)
        for problem in catalog.problems:
            # stderr only: the harness reads stdout, and a hook never fails.
            LOG.warning("%s: %s", problem.path, problem.message)
        found = [
            (
                skill,
                resolve(
                    catalog,
                    Request(
                        skill=skill, cwd=hook.cwd, home=self.home, harness=harness.value
                    ),
                ),
            )
            for skill in skills
        ]
        blocks: list[str] = []
        agent = hook.agent_id or ""

        def choose(recorded: Mapping[str, str]) -> dict[str, str]:
            """Render what the conversation lacks; record the order it now has."""
            seen = dict(recorded)
            counter = _Counter(seen, agent)
            for skill, contexts in found:
                stack = _stack(contexts)
                start = _first_stale(seen, agent, contexts, stack)
                if start is None:
                    continue
                # Nearer contexts refine farther ones, so everything nearer than
                # the first stale context is sent again after it.
                tail = contexts[start:]
                rendered = render(skill, tail, harness=harness.value)
                blocks.append(rendered.text)
                # A context shown only as a header, a name, or a count is current
                # only for the stack that shortened it.
                complete = {id(c) for c in rendered.complete}
                for c in tail:
                    shortened = "" if id(c) in complete else stack
                    seen[_key(agent, c)] = _Entry(
                        counter.next(), fingerprint(c), shortened
                    ).dump()
            counter.save()
            return {k: v for k, v in seen.items() if recorded.get(k) != v}

        if hook.session_id is None:
            choose({})
        else:
            self.ledger.update(hook.session_id, choose)
        return "\n\n".join(blocks)


@dataclass(frozen=True, slots=True)
class _Entry:
    """When a context last entered the conversation, and in which version.

    `shortened` names the stack whose size limit cut the body short, or is
    empty when the full body was sent.
    """

    order: int
    fingerprint: str
    shortened: str

    def dump(self) -> str:
        return f"{self.order}:{self.fingerprint}:{self.shortened}"

    @staticmethod
    def load(value: str | None) -> _Entry | None:
        order, _, rest = (value or "").partition(":")
        mark, sep, shortened = rest.partition(":")
        if not order.isdigit() or not mark or not sep:
            return None
        return _Entry(int(order), mark, shortened)


class _Counter:
    """The agent's injection order, kept in the session record."""

    def __init__(self, seen: dict[str, str], agent: str) -> None:
        self._seen = seen
        self._key = f"{agent}\0order"
        value = seen.get(self._key, "0")
        self._value = int(value) if value.isdigit() else 0

    def next(self) -> int:
        self._value += 1
        return self._value

    def save(self) -> None:
        if self._value:
            self._seen[self._key] = str(self._value)


def _first_stale(
    seen: Mapping[str, str],
    agent: str,
    contexts: Sequence[ContextFile],
    stack: str,
) -> int | None:
    """The first context the conversation lacks, or holds before a farther one.

    A context is current when its last injection under its name was this
    version, in full or shortened by this same stack, and came after every
    farther context in the stack.
    """
    latest = 0
    for index, context in enumerate(contexts):
        entry = _Entry.load(seen.get(_key(agent, context)))
        if (
            entry is None
            or entry.fingerprint != fingerprint(context)
            or entry.shortened not in {"", stack}
            or entry.order <= latest
        ):
            return index
        latest = entry.order
    return None


def _key(agent: str, context: ContextFile) -> str:
    # By name: a same-name context from another folder replaces this one in
    # the conversation, so switching back must send this one again.
    return f"{agent}\0context\0{context.name}"


def _stack(contexts: Sequence[ContextFile]) -> str:
    joined = "\0".join(f"{c.path}\0{fingerprint(c)}" for c in contexts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]

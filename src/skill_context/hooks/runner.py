"""Answer one hook invocation."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from skill_context.contexts.discovery import discover
from skill_context.contexts.render import fingerprint, render
from skill_context.contexts.resolve import Request, resolve
from skill_context.hooks.installed import is_installed, skill_folders
from skill_context.hooks.output import hook_output
from skill_context.hooks.payload import parse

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
            """Render what this agent has not seen; record what each block held."""
            seen = dict(recorded)
            for skill, contexts in found:
                stack_key, stack = _stack_key(agent, skill), _stack(contexts)
                same_stack = seen.get(stack_key) == stack
                fresh = [
                    i
                    for i, c in enumerate(contexts)
                    if not _delivered(
                        seen.get(_key(agent, c)), c, same_stack=same_stack
                    )
                ]
                if contexts:
                    seen[stack_key] = stack
                if not fresh:
                    continue
                # Contexts are farthest first and nearer ones refine farther
                # ones, so resend everything nearer than the first change.
                rendered = render(skill, contexts[fresh[0] :], harness=harness.value)
                blocks.append(rendered.text)
                included = {id(c) for c in rendered.included}
                for c in contexts[fresh[0] :]:
                    mark = "" if id(c) in included else _OMITTED
                    seen[_key(agent, c)] = mark + fingerprint(c)
            return {k: v for k, v in seen.items() if recorded.get(k) != v}

        if hook.session_id is None:
            choose({})
        else:
            self.ledger.update(hook.session_id, choose)
        return "\n\n".join(blocks)


_OMITTED = "omitted:"


def _key(agent: str, context: ContextFile) -> str:
    return f"{agent}\0{context.path}"


def _stack_key(agent: str, skill: str) -> str:
    return f"{agent}\0skill\0{skill}"


def _stack(contexts: Sequence[ContextFile]) -> str:
    joined = "\0".join(f"{c.path}\0{fingerprint(c)}" for c in contexts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def _delivered(value: str | None, context: ContextFile, *, same_stack: bool) -> bool:
    """Seen as is, or left out for size from a stack that has not changed since."""
    current = fingerprint(context)
    return value == current or (same_stack and value == _OMITTED + current)

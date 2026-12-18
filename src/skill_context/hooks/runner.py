"""Answer one hook invocation."""

from __future__ import annotations

import json
from collections.abc import Mapping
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
            """Render what changed; record only what the blocks name."""
            delivered: dict[str, str] = {}
            for skill, contexts in found:
                # Contexts layer: when any changed, resend the whole stack so a
                # nearer context is never read without the one it refines.
                if all(
                    recorded.get(_key(agent, skill, c)) == fingerprint(c)
                    for c in contexts
                ):
                    continue
                rendered = render(skill, contexts, harness=harness.value)
                blocks.append(rendered.text)
                delivered.update(
                    {_key(agent, skill, c): fingerprint(c) for c in rendered.included}
                )
            return delivered

        if hook.session_id is None:
            choose({})
        else:
            self.ledger.update(hook.session_id, choose)
        return "\n\n".join(blocks)


def _key(agent: str, skill: str, context: ContextFile) -> str:
    return f"{agent}\0{skill}\0{context.name}"

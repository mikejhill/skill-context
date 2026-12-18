# 0001: Hooks Inject Context; an Instruction Is the Fallback

## Status

Accepted, 2026-12-17.

## Context

Context must reach the agent when a skill loads, without editing skills and
without loading every context on every prompt. Claude Code, Codex CLI, and
Copilot CLI all run hooks around tool use and prompts, and a probe on
2026-12-17 confirmed that each passes `additionalContext` to the model:

- Claude Code: `PostToolUse` on `Skill` and `UserPromptExpansion`.
- Codex CLI: `PostToolUse` on `Bash` (it reads `SKILL.md` with a shell
  command) and `UserPromptSubmit`.
- Copilot CLI: `postToolUse` on `skill` and `userPromptSubmitted`. Its
  `preToolUse` output did not reach the model.

## Decision

Hooks inject context deterministically. A short always-on instruction tells
agents in other harnesses (or with hooks off) to read the context files
themselves, and to skip that when a "Skill context for" block is present.

## Consequences

- Detection is per harness and can break when a harness changes its payloads;
  recorded payloads in the tests catch that early.
- Codex detection depends on the agent reading `SKILL.md` through a shell
  command, so it can miss a skill the model already knows.

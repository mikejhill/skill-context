# skill-context

Inject user and organization context into agent skills at load time, without
editing the skills.

A skill states what it needs from its consumer ("the project's root package",
"the issue tracker's project key") and a default. `skill-context` supplies the
answers: when a harness loads a skill, a hook finds the context files that
apply to it and adds them to the conversation. Skills never name context files,
keys, or paths, so any skill works with any context.

| Harness | How a skill load is detected | How context arrives |
| --- | --- | --- |
| Claude Code | `PostToolUse` on the `Skill` tool; `UserPromptExpansion` for `/name` | `additionalContext` |
| Codex CLI | `PostToolUse` on `Bash` commands that read `skills/<name>/SKILL.md`; `UserPromptSubmit` for `$name` | `additionalContext` (developer message) |
| GitHub Copilot CLI | `postToolUse` on the `skill` tool; `userPromptSubmitted` for `/name` | `additionalContext` |
| Anything else | The fallback instruction (`skill-context instruction`) tells the agent to read the files itself | The agent reads the files |

## Install

Register the hooks in your user configuration for every harness:

```shell
uvx skill-context@<version> install
```

Hooks run `uvx skill-context@<version> hook ...`, so the version is pinned and
nothing is installed globally. `--harness claude,codex` limits the harnesses;
`--command` changes how hooks start the tool (it must name `skill-context` or
`skill_context`, so the hooks can be found again). `uninstall` removes only
skill-context's entries. Codex asks you to review new hooks with `/hooks`
before they run.

Add the fallback instruction to harnesses without hooks (or as a safety net):

```shell
uvx skill-context@<version> instruction > ~/.agents/instructions/skill-context.md
```

## Context Files

Context lives in `.agents/context/` folders:

| Location | Scope |
| --- | --- |
| `~/.agents/context/` | You, everywhere |
| `<repo>/.agents/context/` and folders between the repository root and the working folder | That repository or folder |

Nearer folders win: contexts are injected farthest first, and a nearer context
with the same `name` replaces a farther one (including turning it off with
`enabled: false`).

Links in a repository's context folders must stay inside that folder; links
that lead elsewhere are ignored with a warning, so a repository cannot pull in
files from another one. Links in `~/.agents/context/` may point anywhere.

The search goes at most 8 folders deep below each context folder; deeper
folders are skipped with a warning.

A context is either:

- **A single file**: any `.md` file whose frontmatter has `name` and `skills`.
  Other Markdown files are ignored, so notes and READMEs can sit beside them;
  frontmatter that fails to parse is reported only when it has top-level
  `name:` and `skills:` lines.
- **A bundle**: a folder with a `CONTEXT.md`, spelled in exactly that case.
  Other files in the folder are listed as bundled files for progressive
  disclosure; the agent reads them only when the body links to them. The walk
  does not enter a bundle.

```markdown
---
name: acme-java
description: Acme Java conventions
skills: [java-*]
workspaces: [~/work/acme/*]
---
The root package is `com.acme`. Group features under it, for example
`com.acme.billing`. See [module layout](references/modules.md).
```

### Frontmatter

Frontmatter only says where a context applies. Values for the skill belong in
the body.

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | Yes | Identity for overrides; unique within a folder |
| `skills` | Yes | Skill names or globs (`java-*`, `*`); `plugin:name` also matches `name` |
| `description` | No | Shown in the injected header |
| `harnesses` | No | Only these harnesses (`claude`, `codex`, `copilot`, ...) |
| `workspaces` | No | Only when the working folder, or a folder above it, matches a pattern (`~`, `*`, `**`; relative patterns start at the folder holding `.agents`) |
| `enabled` | No | `false` turns the context off |
| `metadata` | No | Free-form mapping for tools; never injected |

### What the Agent Sees

```text
Skill context for java-development (later sections win on conflict):

--- acme-java: Acme Java conventions
File: /home/me/.agents/context/acme-java/CONTEXT.md
Base directory: /home/me/.agents/context/acme-java/  (relative links resolve here)
Bundled files: references/modules.md

The root package is `com.acme`. ...
```

Each context is injected once per session and agent, even when several
skills share it. A changed context, or one that a same-name context from
another folder replaced, is injected again with every nearer context after
it, so nearer contexts always come last. Compaction or `/clear` resets the
record.

A block is capped at 8 KB: past that, the farthest contexts shrink first, to
a header, then to their name and file, then to a count of omitted contexts.
A context shortened or omitted for size counts as delivered only for that
same set of contexts; any other set sends it again.

## Commands

| Command | Does |
| --- | --- |
| `resolve <skill> [--harness H] [--cwd D] [--json]` | Print what a skill load would receive |
| `list [--json]` | Every context found, and whether it is active, replaced, or disabled |
| `check [--json]` | Validate every context file; exits 1 on errors |
| `hook --harness H [--event E]` | Answer a hook (JSON on stdin); logs file problems to stderr and never fails the harness |
| `install` / `uninstall [--harness ...]` | Register or remove the hooks |
| `instruction` | Print the fallback instruction |
| `doctor` | Show roots, installed hooks, and the session cache |

## Sharing Context Across a Team

Context files are plain files, so a team shares them like any other files: a
Git repository cloned or synced into `~/.agents/context/<team>/`, or a
repository's own `.agents/context/`. A sync tool can deliver an
organization's hooks, fallback instruction, and context folders from one
shared repository. To change one shared context locally, add a nearer file
with the same `name`.

## Writing Skills for Context

A skill should state what it needs as consumer directives with defaults, for
example: "Use the consumer's root package; when none is given, ask." It should
not mention skill-context, context files, or their paths. Then the same skill
works with hooks, with the fallback instruction, or with a user who simply
says the answer.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/testing.md](docs/testing.md).

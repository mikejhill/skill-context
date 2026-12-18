# Agent Instructions

Python CLI that injects user and organization context into agent skills
through harness hooks. Read [docs/philosophy.md](docs/philosophy.md) before
changing behavior and [CONTRIBUTING.md](CONTRIBUTING.md) before a pull
request.

## Commands

- `uv run poe check`: format check, lint, import boundaries, ty, tests with
  coverage. Run before every commit.
- `uv run poe fix`: format and auto-fix lint.
- `uv run poe lint-workflows`: actionlint and zizmor.

## Rules

- `skill_context.contexts` stays harness-neutral; harness payloads live in
  `skill_context.hooks`, configuration edits in `skill_context.install`.
- `hook` must never fail its harness: exit 0, print nothing, log to stderr.
- The README is the context file format spec; change it with the code.
- PR titles are Conventional Commits; never edit `CHANGELOG.md` or tag by hand.

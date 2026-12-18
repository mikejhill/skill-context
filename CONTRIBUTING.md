# Contributing to skill-context

Read [docs/philosophy.md](docs/philosophy.md) first: it explains what
skill-context is for and the principles every change must respect.

## Setup

```shell
uv sync
uv run poe check   # Must pass before you open a pull request
```

## Making a Change

1. **Keep features apart.** `skill_context.contexts` finds, filters, and
   renders context and knows nothing about harnesses. `skill_context.hooks`
   reads hook payloads; `skill_context.install` edits harness configuration.
   `uv run poe boundaries` fails if those depend on each other or on the CLI.
2. **Never break the harness.** `hook` exits 0 and prints nothing on any
   failure; it logs to stderr instead.
3. **Test against real payloads.** A new harness event needs a payload in
   `tests/fixtures/payloads/` that matches what the harness actually sent,
   not one written from its docs.
4. **Keep the gate green.** Do not weaken ruff, ty, or coverage settings to
   pass. See [docs/testing.md](docs/testing.md).

## Pull Requests

Titles follow Conventional Commits (`feat:`, `fix:`, `docs:`, ...), because
the squash-merge title becomes the commit that drives versioning. Before
merging, resolve every review thread and code-scanning finding on the final
head.

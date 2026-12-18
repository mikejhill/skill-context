# 0003: Frontmatter Is Parsed With PyYAML

## Status

Accepted, 2026-12-18.

## Context

Frontmatter holds lists, globs, booleans, and a free-form `metadata` mapping.
The standard library has no YAML parser, and a partial one would accept or
reject files differently from the tools people edit them with.

## Decision

Use PyYAML's `safe_load`. It is the only runtime dependency.

## Consequences

- Files parse the same way as in other YAML tools.
- `safe_load` never builds arbitrary objects, so a context file cannot run code.

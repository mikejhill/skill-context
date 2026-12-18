# 0002: Hooks Run Through `uvx skill-context@<version>`

## Status

Accepted, 2026-12-17.

## Context

Hooks are shared through configuration files, including ones an organization
distributes. They need a runtime that every machine can start without a global
install, and a version the distributor controls.

## Decision

Installed hooks run `uvx skill-context@<version> hook --harness <name>`.
`uv tool install` is not used. `install --command` overrides the launcher.

## Consequences

- Machines need `uv`. A warm `uvx` start measured 120 to 170 ms on Windows.
- An organization upgrades everyone by changing the pinned version.

# Security Policy

skill-context runs as a hook inside coding agents and adds text to their
conversations. Report anything that injects files from outside the context
folders, lets a repository's context reach another repository, corrupts a
harness's configuration, or makes a hook block or crash its harness.

Context files are instructions to an agent. Treat a context folder you sync
from elsewhere like code you run: review it, because it can steer the agent.

## Reporting

Use [GitHub private vulnerability reporting](https://github.com/mikejhill/skill-context/security/advisories/new).
Do not open a public issue for a vulnerability.

## Supported Versions

Only the latest release receives fixes.

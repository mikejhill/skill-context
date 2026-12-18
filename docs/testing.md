# Testing

`uv run poe check` runs formatting, lint, import boundaries, strict type
checking (ty, every rule at error), and every test with at least 90% branch
coverage. CI runs the same commands on Linux, Windows, and macOS.

## Suites

| Suite | Folder | Proves |
| --- | --- | --- |
| Unit | `tests/unit` | Frontmatter, discovery, precedence, rendering, payload parsing for each harness, the session record, the runner, config merging, and the CLI |
| Property | `tests/unit/test_install.py` | Installing then uninstalling leaves any user hook configuration unchanged ([Hypothesis](https://hypothesis.readthedocs.io/)) |
| End to end | `tests/e2e` | The `hook` command in a separate process |
| Mutation | `tests/unit` under mutmut | That the unit tests notice small changes to `contexts` and `hooks` |

Payloads in `tests/fixtures/payloads/` follow what Claude Code 2.1.337, Codex
CLI 0.177.4, and Copilot CLI 1.0.101 sent in a probe on 2026-12-17.

Tests run in random order ([pytest-randomly](https://github.com/pytest-dev/pytest-randomly)).
Rerun a failure with the printed `-p randomly --randomly-seed=N`.

## Mutation Testing

mutmut forks, so it runs on Linux or WSL:

```bash
uv run --group mutation poe mutate
```

The **Mutation testing** workflow runs weekly and on demand on `main`, never on
pull requests. Below the floor (`MUTATION_FLOOR` in
`.github/workflows/mutation.yml`) it opens or updates one issue labelled
`mutation-score`; a crashed run opens one labelled `mutation-run-failure`.

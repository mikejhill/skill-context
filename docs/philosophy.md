# Philosophy

skill-context exists so that skills stay general and people stay specific.
A skill says how to do something well; context says how this person, team, or
repository wants it done.

## Principles

1. **Skills stay decoupled.** A skill never names skill-context, a context
   file, or a key. It states consumer directives with defaults. Context is one
   way to answer them; the user saying the answer is another.
2. **Frontmatter filters; bodies speak.** Frontmatter decides where a context
   applies. Everything the agent should know is in the body, in prose.
3. **Nearer wins.** The working folder beats the repository, which beats the
   home folder. A same-named nearer context replaces a farther one.
4. **Deterministic first, instruction second.** Hooks inject context on every
   harness that has them. The fallback instruction covers the rest.
5. **Never in the way.** A hook that fails injects nothing and exits 0. A
   context is injected once per session and never past the size limit.
6. **Plain files.** Context is Markdown in folders. Sharing is copying.

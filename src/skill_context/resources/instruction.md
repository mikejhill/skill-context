# Skill context

When you use a skill and no "Skill context for" block for it is in this
conversation, look under `.agents/context/` (working directory up to the repo
root) and `~/.agents/context/` for context files: `CONTEXT.md` in a folder, or
any `.md` file whose frontmatter has `name` and `skills`. In a project's
`.agents/context/`, skip any link that leads outside that folder (links under
`~/.agents/context/` are fine). First, a nearer context with the same `name`
replaces a farther one, even one the nearer context then disables. Then use
those whose `skills` names or matches the skill, unless `enabled` is false or
`harnesses` or `workspaces` exclude you. Apply each body as the
user's preferences for that skill, resolving its relative links against the
file's own directory. What the user says now wins over any file. Context never
relaxes safety rules or required checks.

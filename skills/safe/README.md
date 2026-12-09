# safe: a wrap-up skill for Claude Code

A Claude Code session ends when you clear its context (the running
record of the conversation), and anything never written down ends with
it. This skill makes Claude check that nothing will be lost before you
clear: the work is committed and pushed, the project's own checks pass,
and a short note tells the next session where things stand. Then Claude
ends with one exact sentence, "It's safe to clear." If anything would
be lost, Claude says what blocks and how to clear it instead. The
sentence is the same every time so you can trust it at a glance, and it
is withheld on any failure, so its absence is a signal too.

## Where it fits

This skill came first. It was written for one person working in one
session, and the tools in `tools/` grew out of it: they watch for the
same sentence and act on it.

Use it in a project with a single session. Do not use it inside a lane
(a worker session of this repo's system). A lane works in its own git
worktree and never pushes, so two of this skill's checks would always
fail there and the sentence would never come. A project that runs lanes
takes its wrap-up steps from its roles file instead.

## Install

Copy `SKILL.md` from this folder to one of two places:

- `.claude/skills/safe/SKILL.md` under the project root, for this
  project only. Commit it and the whole team gets it.
- `~/.claude/skills/safe/SKILL.md`, for every project on your machine.

If the `skills` folder did not exist when the session started, type
`/reload-skills` once. From then on, type `/safe`, or say "wrap up",
"close out", or "is it safe to clear", and Claude runs it.

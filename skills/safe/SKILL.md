---
name: safe
description: Wrap up a coding session before its context is cleared. Verify the work is saved and pushed, write a handoff note for the next session, then certify with the exact words "It's safe to clear." Use when the user asks to wrap up, close out, or make the session safe to clear.
---

# Safe-to-clear wrap-up

The context is about to be destroyed. Anything this session decided,
finished, or left open survives only in the repository or in a written
note. Verify first, write second, certify last.

## Verify: every check must pass

Run from the project root. The first three do not depend on each
other, so run them at the same time.

- `git status`: the tree is clean, nothing staged, nothing stray.
- `git worktree list`: nothing beyond the main checkout.
- The project's own checks (its tests, linters, or any gate its README
  names): all pass.
- `git fetch --all --prune`, then `git log @{upstream}..HEAD`: empty,
  so nothing is unpushed. A branch with no upstream is reported as such.
- If the project is on GitHub: `gh pr list` and `gh issue list`. The
  open counts go in the note.

Commits that are yours, finished, and on a branch you may push to are
pushed now. Anything else that fails is reported, never fixed at
wrap-up.

## Write the handoff note

1. Record the verified state where the next session will read it: in
   Claude Code's memory for this project if it keeps one, otherwise in
   a handoff file the project names. One dated section, "State at
   session clear <date>": the commit at HEAD, what was committed this session
   (commit ids), the decisions the user made, what stays open and whose
   call it is.
2. Refresh any index or summary line that points at that note, so it
   is not stale.
3. Anything the user said that should outlast this session (a rule, a
   correction, a standing preference) gets its own memory entry.

## Certify

Every check green and the note written: end the report with the exact
words **"It's safe to clear."**

Any check failing: withhold the phrase. Lead with what blocks (unpushed
commits, a dirty tree, a failing check) and what would clear it.

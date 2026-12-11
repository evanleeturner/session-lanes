# Job: <one line saying what to build>

For lane <letter>, written by the integrator on <date>. Build from
commit <sha> on main. Model: <model>.

## Build

- <what, in which files>
- <the next piece>

## Read first

- <the files and notes that matter, and nothing else>

## Rules

- The checks to run from the worktree: <commands>.
- Token estimate: <low> to <high>, counted as the context of every
  request added up. Stop and hand off at <cap>, finished or not.
- Stop and hand off at 300,000 tokens of context, finished or not.
- Decisions already made that apply here: <numbers from DECISIONS.md>.

## Hand-off wanted

`HANDOFF.md` beside this file: commits, checks run, choices made
without a decision, open questions, what comes next.

---
session-lanes © 2026 Evan Lee Turner · Licensed CC BY 4.0 · https://github.com/evanleeturner/session-lanes

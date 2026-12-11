# LANES.md — how the sessions on this project work together

Several Claude Code sessions run on this project at once. Each opens
with its role in the first message and reads this file before anything
else. Replace `<project>` with the project's name.

## Roles

| Session | Does | Does not |
| --- | --- | --- |
| Integrator | merges each lane's branch onto main, runs every check, pushes once, tells the lanes, writes the next job files, keeps the cards and the decision log | write a lane's code; run subagents inside its own session |
| Lane A, B, ... | builds its job in its own worktree and branch, runs the local checks, writes a hand-off file | push; change a shared file without asking in its hand-off |
| Companion | waits for what the operator types and does that: issues, questions, small tasks on files no lane owns; commits and pushes its own work | take a job from a job file or a message; change the integrator's files without telling it first |
| The operator | starts every session, answers questions, decides | type a lane's code |

## Files

- Job files: `records/<date>-lane-<letter>/<job>/JOB.md`, written by
  the integrator. The hand-off: `HANDOFF.md` beside the job, written by
  the lane.
- The integrator's hand-off for the next integrator:
  `records/<date>-integrator/HANDOFF-NEXT.md`.
- The companion's note for the next companion:
  `records/<date>-companion/HANDOFF.md`.
- The cards: `PLAN.md` (what is being built, in phases), `QUEUE.md`
  (the jobs in order, each with a token estimate) and `DECISIONS.md`
  (the operator's decisions, numbered). The integrator keeps all 3.
- Shared files (the build, shared libraries, the docs, the cards)
  belong to the integrator. A lane that needs a change there asks for
  it in its hand-off and builds around it.
- A lane owns the files its job names and any file it adds. It lists
  each new file in its hand-off.

## A lane's turn

1. Read the newest `JOB.md` for your letter that has no `HANDOFF.md`
   beside it. With no such job, say so in one line and stop. Do not say
   the sentence.
2. Work in your own worktree and branch. For the first job:
   `git worktree add ../<project>-lane-<letter> -b lane-<letter> origin/main`.
   For a later job, once the integrator has merged your last branch, in
   that worktree: `git fetch origin`, then
   `git checkout -B lane-<letter> origin/main`.
3. Build in small commits. Run the project's own checks from the
   worktree. Commit nothing outside your worktree.
4. Write `HANDOFF.md`: the commits, the checks run, the choices you
   made without a decision, questions for the operator, what comes
   next.
5. Message the integrator only when a message is owed: a question, a
   blocker, the job's end, a request for the next job. A hand-off in
   the middle of a job is the file alone.
6. Wrap up: worktree clean, hand-off written, then end your turn with
   the exact words "It's safe to clear." alone on the last line.

## The integrator's turn

1. `git status` and `git worktree list`. Read every hand-off not yet
   merged, oldest first.
2. For each: rebase the lane's branch on origin/main in a merge
   worktree, make the shared-file changes it asked for, run every
   check, push, then tell the lane (a message, or its next `JOB.md`).
   Check a job's claims once, at its end. A progress message needs no
   reply.
3. Keep the lanes fed: write the next job files before asking the
   operator anything. A question to the operator comes after every lane
   has a job.
4. Write `HANDOFF-NEXT.md`, the queue card's rows and any new numbered
   decisions. Run no subagents here: they hold this session open and
   keep it from clearing.
5. With nothing to merge and a lane still building, say so in one line
   and stop without the sentence. Otherwise wrap up as a lane does,
   ending with the exact words.

## The companion's turn

1. Read this file and the last companion note. Say where things stand
   in a few lines and stop. Do not say the sentence.
2. Do what the operator types. After each task, stop and wait. A job
   sent by message is declined in one line: jobs go to a lane.
3. Wrap up only when the operator types `wrap` or `stop`, or when the
   hook says the context is past the line: write the note for the next
   companion, then end with the exact words. Never end with them on a
   turn that printed an answer the operator asked for; say a refresh is
   due and give the words on a later turn.

The integrator messages the companion only with what the operator must
act on: a question for the operator, a token estimate awaiting a
go-ahead, a push to approve, a job's end.

## The sentence

"It's safe to clear." is read by a program. It counts only when it is
the whole last line, spelled exactly, and only when every check passed.
If something blocks, say what blocks and leave the sentence out. Never
quote it or paraphrase it anywhere else in a closing message.

---
session-lanes © 2026 Evan Lee Turner · Licensed CC BY 4.0 · https://github.com/evanleeturner/session-lanes

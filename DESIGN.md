# How session-lanes works, and why

This page describes the design: the roles, the files that carry work
between sessions, each session's loop, the point where a session is
cleared, and the traps met so far. To install it, read
[LANES_SETUP.md](LANES_SETUP.md). The notes marked "observed" come
from the author's own projects between October and December 2026. They
are single observations, and the raw logs are not published.

## The idea

Throughput comes from real sessions working in parallel. Safety comes
from only one of them pushing.

Any number of lanes build. A lane is a Claude Code session with one
job, in its own git worktree, on files it owns, running local checks
only. One integrator merges: it rebases each lane's branch, changes
the shared files, runs every check, pushes once and records what it
did. The operator (the person running it all) feeds the lanes through
a few short files called cards, and answers the questions those cards
raise before the work reaches them, so a lane does not sit idle on a
question that was already settled. A companion session sits beside the
lanes and does only what the operator types into it.

Every session is cleared at a clear point. The session runs its own
wrap-up there, and a driver outside the session types the clear.

## The roles

| Session | Does | Never |
| --- | --- | --- |
| The operator | starts every session; decides, ahead of the work where possible; watches and answers from the Claude app | types a lane's code; types `/clear` (the driver does) |
| The integrator | merges lane work in a merge worktree: rebase, shared files, every check once, 1 push per merge; numbers the decisions; writes the merge record and the queue card's rows; keeps every lane fed | writes a lane's code; rebases a lane's own branch; runs a subagent inside its own session; sends the companion a job |
| A lane (A, B, ...) | builds its job in its own worktree on its own files, 2 or 3 work items per batch; local checks; a hand-off file; asks for its next job in the hand-off | pushes; runs the full, expensive test suite; edits a shared file |
| The companion | waits for the operator's typed message and does that work: issues filed, decisions looked into, questions about the code, small tasks on files no lane owns | takes a job, by file or by message; says the completion sentence on its own |

A session cannot rename itself, and its name changes at every restart.
So a message between sessions is signed with the role ("lane A"), and
no written record is trusted for a live session name.

## The files that carry the work

- **The plan card** says what is being built and where each kind of
  content lives. It stays one screen long; detail goes in the pages it
  names, so a session reads only what its job needs.
- **The queue card** holds the jobs in order, each with a token
  estimate and the files it owns. The operator sets the order; the
  integrator starts the next row when a lane is free.
- **The decision log** is a numbered table of the operator's
  decisions. While jobs run, the integrator walks the queue and puts
  every decision the next jobs will need to the operator, up to 4 at a
  time, with a recommended answer first. Observed once: 12 questions
  asked in 3 rounds of 4, and the recommendation was taken on 11.
- **The job file** (`JOB.md`) is one piece of work cut for one lane:
  the model, what to build, what to read, the checks, the token
  estimate with a cap, and the hand-off wanted. The integrator writes
  it in the lane's own folder, and the lane reads it first.
- **The hand-off file** (`HANDOFF.md`, beside the job) is the lane's
  report: the commits, the checks run, shared-file changes asked for,
  choices made without a decision, questions, and what is next.
- **The integrator's hand-off** (`HANDOFF-NEXT.md`) is its note to the
  next integrator session: the state of main, what waits to be merged,
  each lane's job, and notes for the operator.
- **The merge record** lists, for each merge, the commits, the checks,
  and the tokens used against the estimate.

Templates for all of these are in [`templates/`](templates/).

## Who owns which files

- Shared files (the build, shared modules, the docs, the cards, the
  decision log) belong to the integrator.
- A lane owns the files its job names and any file it adds. It lists
  new files in its hand-off.
- A lane that needs a shared file changed writes the request in its
  hand-off (the file, the change, why) and builds around it. The
  integrator makes the change when it merges that batch.
- In a checkout that more than one session uses, commit by name
  (`git commit -- <paths>`), never `git add -A`. Before a push,
  `git log origin/main..HEAD` shows whose commits ride along.

## A lane's loop

1. **Start up.** Read the job file and the lane's last hand-off. Make
   a worktree and branch from `origin/main`. A lane started without a
   letter asks the integrator for one and waits.
2. **Build a batch.** 2 or 3 work items, one commit each.
3. **Check.** Run the project's format, lint and test commands from
   the worktree. Show that each new test fails when the code is broken
   on purpose.
4. **Hand off.** Write the hand-off file, then wrap up at the clear
   point. Message the integrator only when a message is owed: a
   question, a blocker, the job's end, a request for the next job. A
   hand-off in the middle of a job is the file alone. Observed on one
   day: an integrator was woken 112 times by lane reports.

A lane with no job says so in one line and stops, without the
completion sentence. A lane that says the sentence with nothing done
gets cleared and pays a fresh start-up, only to wait again.

## The integrator's loop

1. **Start up.** `git status`, `git worktree list`, the hand-offs
   waiting. Write this session's name to an untracked file so lanes
   can find it.
2. **Merge one batch at a time.** A merge worktree; the lane's branch
   rebased on `origin/main`; the shared-file changes it asked for; the
   lane's own checks rerun.
3. **Run every check once**, then push and tell the lanes at once.
4. **Keep the lanes fed, then ask.** A lane that has handed off gets
   its next job in the reply. A question to the operator comes after
   every lane has a job. A question dialog holds the integrator's
   whole turn until it is answered, and every lane's message waits
   behind it. Observed once: a question asked late in the evening was
   answered the next morning, and 2 lanes sat idle for 7 h 46 min with
   a job waiting that needed no answer.
5. **Clear between merges.** An integrator that starts up to nothing
   to merge, with a lane still building, says so in one line and rests
   without the sentence. The next lane message wakes it.

**No subagents inside the integrator.** A subagent holds the
integrator's session open for its whole run and grows its context past
the line, so the clear point never comes. Observed once: an integrator
managing 1 subagent could not stop for an hour while 2 lanes cleared
around it. Work that needs building is cut as a lane's job.

**Check a job's claims once**, at its end. A progress message is read
and needs no reply. Every reply wakes a session at its full context.

## The companion

The integrator is busy and its text scrolls. A person wants to type
without being interrupted. The companion is the session the operator
types into instead.

- **It takes no job.** No job file is written for it. A job sent to it
  by message is declined in one line and reported to the operator.
- **It is told only what the operator must act on:** a question for
  the operator, a token estimate awaiting a go-ahead, a push to
  approve, a job's end. Routine state stays in the hand-off files.
  Observed over one stretch: relaying routine state to companions
  added tens of millions of summed context tokens a day.
- **Idle is its resting state.** It starts, says where things stand in
  a few lines, and ends its turn. After each task it waits again.
- **It clears at the operator's word** (`wrap` or `stop`) or at the
  hook's line. Its clear line is 450,000 tokens, half again a lane's,
  because it reads and answers and does no main work.
- **It stands outside away mode.** It acts only on the operator's
  typed message, so the operator is present whenever it runs.

## The clear point

A fresh context works better than a stuffed one, and every request
past a stopping point re-reads a context that no longer earns its
size. There are 2 kinds of clear point and 1 rule.

- **The task boundary**: a lane's hand-off written, an integrator's
  merge pushed and recorded, or the operator's word to the companion.
  The session judges this itself.
- **The token threshold**: the context at the last request is past a
  line (300,000 tokens by default), or the session's cumulative token
  count is past the job's cap. A session judges this poorly from
  inside. The Stop hook judges it.

**The rule:** at either one, the session runs the wrap-up itself,
unasked: the tree clean, the hand-off written where the next session
will read it, then the exact words "It's safe to clear." If something
blocks, it says what blocks and leaves the sentence out. Nothing
inside a session can clear it. The sentence is the signal.

**The sentence is read by a program**, exact to the apostrophe and the
full stop. It counts only as the whole last line of the message. A
quote or a mention anywhere else does not count. Observed: a session
under a plain-words output style rewrote it to "this lane is ready to
clear" and nothing moved; another quoted it mid-message and an early
version cleared on the quote. The hook now asks once for the exact
words when it sees a paraphrase, and reads only the last line.

**The operator-quiet hold.** A turn that prints what the operator
asked for should not end on the sentence, or the clear takes the
answer off the screen. Observed twice: a clear came within 30 seconds
of a companion's answer. So the driver holds a clear until the
operator has typed nothing into that session for 5 minutes, and the
companion gives the sentence on a later turn. When the operator's own
message asks for the clear, nothing is held.

## The tools

| Tool | Does |
| --- | --- |
| `safe_boundary_hook.py` | the Stop hook: past the token line, refuses the stop once and asks for the wrap-up; asks once for the exact words on a paraphrase; signals the sentence to the driver; writes 1 audit line for every session that ends without the sentence |
| `session_driver.py` | runs one interactive session and, at the sentence, empties the input box and types `/clear` and the first prompt again; holds the clear while the operator is typing |
| `control_words_hook.py` | the operator's whole-message commands: pause, resume, wrap, stop, kill kill, away, back |

Each is standard-library Python with a `--self-test` that spends no
tokens. Each file opens with a long description of its flow and the
faults it was tested against.

## Away mode

The operator types `away 10h` into the integrator before leaving.

- **Before leaving.** The integrator lists every question it expects
  to need, each with a recommendation, and how many jobs it can send
  out with no answer. The operator answers what they want and leaves.
- **While away.** The hook refuses the question dialog in every
  session. A session writes the question to `HELD.md` with its
  recommendation and the job it holds up, sends out every job that
  needs no answer, and goes on. A job that needs an answer waits; no
  session answers for the operator.
- **When work runs out.** The integrator says "work is out" with the
  counts and ends its turn. The driver keeps it open at no cost.
- **On return.** `back`, or the first message after the period ends,
  tells each session once to ask its held questions, 4 at a time.

Away mode is built and self-tested. It has not yet been used live.

## Token estimates

- **A job's estimate covers start-up plus the work.** The count used
  throughout is the context of every request added up, since every
  request re-reads the whole context. Observed: one lane's start-up
  took 29 requests summing to about 2,450,000 before it wrote a line.
  A job much smaller than its start-up is not worth a fresh lane.
- **Start up in few responses.** Read the hand-off's first line, then
  the file it names, then everything that file names in one response,
  side by side. Each extra response re-reads the context once more.
- **Read a background task's output by its tail**, never whole.
- **Jobs with no cap overrun.** Observed: 2 lanes on jobs estimated at
  3,000,000 to 5,000,000 ran to 9,900,000 and 8,210,000. After a
  "stop and hand off at the cap" line went into every job file, the
  next job ran 4,400,000 on an estimate of 3,000,000 to 6,000,000.

## Traps met so far

- **Idle wakes cost a context each.** A long unattended run with a
  monitor that reported often, and chatty replies between sessions,
  took 389 requests at a mean context of 180,000 tokens. Run long jobs
  in the background, read the result when the completion notice
  arrives, and tell other sessions "no reply needed".
- **Polling re-reads the context.** A session that checks on its own
  background run pays its whole context per check. Wait for the end.
- **A job file in the wrong folder is invisible.** A lane looks only
  in its own folder under `records/`.
- **Session names are not records.** The integrator writes its current
  name to an untracked file at start-up; a lane checks that the name
  is live before it messages.
- **Text in the input box breaks a typed clear.** The `/clear` goes in
  as a message. The driver presses Ctrl-C once first (twice would
  exit), and clears again if the same session says the sentence again.
- **Issue-closing words.** "Fixes" or "closes" before an issue number
  in a commit message closes the issue at the push, before the checks
  have run.

## What this does not cover

- How a project lists its own files, checks and decisions. Those go in
  the project's cards.
- Subagents inside one session. They are a different instrument and
  belong inside a lane.
- Whether a fresh context produces better work. Nothing observed here
  measures quality. The observations are about cost and idle time.

---
session-lanes © 2026 Evan Lee Turner · Licensed CC BY 4.0 · https://github.com/evanleeturner/session-lanes

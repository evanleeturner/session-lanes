# Setting up session-lanes on your project

This page sets up a small system that runs several Claude Code
sessions at once on one project, has each one wrap itself up at the
right moment, and clears and restarts it for you, while you watch and
steer from the Claude app on your phone or laptop. The
[README](README.md) says what the pieces are; [DESIGN.md](DESIGN.md)
says why they are shaped this way.

Paste this page into Claude Code in your project and say "set this
up", or do the 5 steps yourself. On the first project it ran on, in
October 2026, 3 sessions worked for about 3 hours and the driver typed
11 clears: 10 took, 1 went in as a message (fixed since), and 0 were
typed by hand.

## What you get

- **1 integrator and any number of lanes.** A lane is a session that
  builds one job in its own copy of the repository (a git worktree, a
  second checkout of the same repository in a folder beside it). The
  integrator is the single session that merges the lanes' branches,
  runs the full checks and pushes. Only the integrator pushes, so the
  lanes never push over each other; the integrator settles any merge
  conflict.
- **A companion, for you.** One more session that takes no jobs. It
  waits for what you type: file an issue, ask about the code, look into
  a decision, do a small task beside the lanes. It keeps you out of the
  integrator, whose screen is busy while you type.
- **Jobs as small files.** Work reaches a lane as a short job file. The
  lane answers with a hand-off file that says what it did, what it
  could not decide, and what comes next.
- **The clearing done for you.** Each session checks its work in,
  writes its hand-off, and ends with one exact sentence: "It's safe to
  clear." A small program outside the session, the driver, sees the
  sentence, types `/clear`, and types the session's first prompt again.
- **7 words to steer with.** From the Claude app you can pause a
  session, resume it, make it wrap up, stop it for good, kill it, or
  tell every session you are away and back.

## How this differs from what Claude Code already has

Claude Code has its own ways to run work in parallel: subagents, agent
teams, background sessions and projects. This setup uses Claude Code's
own features wherever it can. It adds 3 things that we did not find in
Claude Code's documentation at version 2.1.307, read in October 2026.
Newer versions may have changed this.

- **A clear at a size you choose.** When a session fills up, Claude
  Code summarizes it and keeps going. We found no setting that clears a
  session at a chosen token count.
- **A session that starts itself again.** After `/clear`, nothing
  types the next prompt. The driver does.
- **One session that merges while others build, each in its own
  checkout.**

## What you need

- **Linux.** That is where this was measured. macOS is untested.
  Windows needs WSL, because the driver uses a pseudo-terminal.
- **Python 3.9 or newer**, with no extra packages, and **git**.
- **Claude Code, signed in with a subscription login.** The tools were
  first run on version 2.1.303. The driver removes `ANTHROPIC_API_KEY`
  from the sessions it starts, so they run on the subscription. If you
  pay through an API key, pass `--keep-api-key`.
- **Remote Control**, the feature that shows a running terminal
  session in the Claude app. Try it once with
  `claude --remote-control test`. Without it, pass
  `--no-remote-control` and watch the driver's own terminal.
- **A model with a context window above 300,000 tokens**, since the
  default clear line is 300,000. With a 200,000-token window Claude
  Code summarizes first and the line is never reached: set a lower one
  with the driver's `--context`, for example `--context 140000`.
- **Usage to spare.** 4 sessions at once use your plan's allowance 4
  times as fast.

## Set it up

### 1. Get the tools and test them

Clone this repository anywhere on the machine. The tools stay in the
clone; your project only points at them.

```bash
git clone https://github.com/evanleeturner/session-lanes.git
cd session-lanes
python3 tools/safe_boundary_hook.py --self-test
python3 tools/control_words_hook.py --self-test
python3 tools/session_driver.py --self-test
```

Each self-test prints how many of its checks held: 42 of 42, 34 of 34
and 27 of 27. They spend no tokens. Run them from a plain terminal,
outside any driven session. Every check must hold before you go on.

### 2. Wire the hooks

A hook is a small command Claude Code runs at a fixed moment. 2 of the
3 tools are hooks. Merge the block in
[`templates/settings.json`](templates/settings.json) into
`.claude/settings.json` in your project (create the file if it does
not exist; if it already has a `hooks` block, add these entries to it).
Replace `/path/to/session-lanes` with the absolute path of your clone.

- `safe_boundary_hook.py` runs each time Claude finishes a turn. Once
  the context passes the line (300,000 tokens by default) it refuses to
  let the turn end, once, and tells the session to wrap up and say the
  sentence. It asks again only after each further 100,000 tokens, and
  it never refuses because of its own error. It also tells the driver
  the moment the sentence is said. When a session ends without ever
  saying the sentence, it writes 1 line to
  `~/.local/state/session_driver/uncertified_ends.log`, so you can see
  which sessions were cleared too early.
- `control_words_hook.py` runs when you send a message and before each
  tool call. It carries the 7 steering words.

Restart any session that was already running, so it reads the new
settings.

### 3. Add the roles file and the first prompts

Copy [`templates/LANES.md`](templates/LANES.md) to your project's root
and replace `<project>` with your project's name. It tells each
session its role, its loop and the rule for the sentence.

Then add the lines in
[`templates/CLAUDE-snippet.md`](templates/CLAUDE-snippet.md) to the
project's `CLAUDE.md`, the file Claude Code reads at the start of
every session. They send each first prompt ("start myproject lane A")
to the roles file.

### 4. Add the cards and the first job

Copy `PLAN.md`, `QUEUE.md` and `DECISIONS.md` from `templates/` to the
project's root and fill them in. These are the cards: the plan card
says what is being built, the queue card lists the jobs in order with
a token estimate each, and the decision log holds your answers, so a
lane never waits on a question you already settled. For a small trial
you can skip them and write job files by hand.

Create `records/` in the project root, and inside it one folder per
lane for today, such as `records/2026-10-20-lane-a/`. A job is a
folder in there holding a `JOB.md`, copied from
[`templates/JOB.md`](templates/JOB.md). Write the first 2 yourself to
get the lanes moving; the integrator writes them from then on. The
lane answers with a `HANDOFF.md` beside the job
([`templates/HANDOFF.md`](templates/HANDOFF.md)), and the integrator
keeps its own note in `records/<date>-integrator/HANDOFF-NEXT.md`
([`templates/HANDOFF-NEXT.md`](templates/HANDOFF-NEXT.md)). The
companion needs no job file; it keeps its note in
`records/<date>-companion/`.

### 5. Let the lanes write beside the project

A lane works in `../<project>-lane-<letter>`, a folder outside the one
the session starts in, and Claude Code asks before writing there. To
allow it ahead of time, list each lane's folder under
`permissions.additionalDirectories` in `.claude/settings.json`. A
permission prompt nobody answers stalls a lane.

## Launch

Open 1 terminal per session, in the project folder, and run 1 line in
each (change `myproject` to your project's name, and the path to your
clone):

```bash
T=/path/to/session-lanes/tools
python3 $T/session_driver.py --name myproject-integrator --words "start myproject integrator" --handoff records --model opus
python3 $T/session_driver.py --name myproject-lane-a --words "start myproject lane A" --handoff records --model opus
python3 $T/session_driver.py --name myproject-lane-b --words "start myproject lane B" --handoff records --model opus
python3 $T/session_driver.py --name myproject-companion --words "start myproject companion work" --companion --model opus
```

Start with the integrator and 1 lane if you want to watch it work
before adding more.

Each line starts one session under a Remote Control name and keeps
watch over it. In the terminal you see the session as usual and can
type into it. To run a driver with no terminal at all, put `setsid` in
front of the line and `> /dev/null 2>&1 &` at the end; the Claude app
is then your only window on it. Open the app: the 4 names appear as
sessions you can read and type into.

`--handoff records` names the folder the hand-off files live in. The
driver then restarts a session only after it wrote a file there, and
leaves one that found nothing to do open and reachable. `--companion`
tells the companion, at every start, to take no job and wait for you,
and sets its clear line to 450,000 tokens.

Start drivers from an ordinary terminal, never from inside a Claude
Code session.

## What happens next

1. A lane reads the roles file and its job, makes its worktree, and
   builds. The integrator reads the hand-offs waiting and merges them.
2. When a lane hands off, it says the sentence. The driver presses
   Ctrl-C once to empty the input box, types `/clear`, and types the
   first prompt again. The fresh session reads the next job. The
   driver's log shows every clear:
   `~/.local/state/session_driver/<name>/driver.log`.
3. If you typed into that session in the last 5 minutes, the driver
   holds the clear until you have been quiet that long, so a clear
   never takes an answer off your screen while you read it. If your
   last message asked for the clear (it held the word clear, wrap, safe
   or stop), the driver does not wait.
4. A session that says the sentence within 120 seconds of starting, or
   with no file changed under the `--handoff` folder, found nothing to
   do. The driver leaves it alone, idle and reachable, so a lane with
   no job does not spend a start-up over and over.
5. If a session's context passes its line before it reaches a stopping
   point, the Stop hook makes it wrap up anyway.
6. The companion reads the roles file and its last note, says where
   things stand, and waits. It clears only when you type `wrap` or
   `stop`, or when the hook says its context is past the line.

## Steer from the app

Type one of these as the whole message, nothing else. Case and spaces
around it do not matter.

| You type | What happens | Tokens spent |
| --- | --- | --- |
| `pause` | the session stops using tools until you resume; it says it is paused and goes quiet | none |
| `resume` | it continues where it stopped | 1 turn |
| `wrap` | it writes its hand-off as things stand, says the sentence, and the driver clears and restarts it | 1 or 2 turns |
| `stop` | the same wrap-up, then the driver ends the session for good | 1 or 2 turns |
| `kill kill` | the driver ends the session at once; the word is doubled so a slip cannot do it | none |
| `away 10h` | for the next 10 hours no session may ask you a question; it writes each one down with its own suggestion, sends out every job that needs no answer from you, and says "work is out" when nothing is left. `away 90m` works too. The companion may still ask: it only runs when you type | 1 turn |
| `back` | the away period ends; the session you typed into asks you the questions it wrote down, 4 at a time, and every other session hears at your next message to it | 1 turn |

A word typed while Claude is in the middle of a turn waits until that
turn ends. `pause` and `resume` work on any session with the hooks
wired, even one you started by hand; `stop` and `kill kill` need the
driver, and without one the session tells you to type `/exit`.

Type `away` into the integrator before you leave: it answers with the
questions it expects to need and how many jobs it can send out without
you, so you can settle them first. A job that needs an answer waits
for you; the session never picks for you. An away period that runs out
ends by itself. `away` reaches every session on the machine that
shares the state folder, in other projects too.

## Settings

The driver's flags you are most likely to need:

| Flag | Default | Does |
| --- | --- | --- |
| `--name`, `--words` | none | the session's name and its first prompt |
| `--cwd` | the current folder | where the session runs |
| `--model` | Claude Code's own | passed to `claude --model` |
| `--context` | 300,000; 450,000 with `--companion` | the clear line for this session, in tokens of context |
| `--handoff` | off | a folder; a sentence with no file changed under it is left alone |
| `--min-run` | 120 | a sentence sooner than this many seconds after a start is left alone |
| `--owner-quiet` | 300 | seconds you must be quiet before a clear; 0 turns the hold off |
| `--max-cycles` | 0, no cap | end the driver after this many clears |
| `--stop-grace` | 900 | seconds a stop waits for the sentence before ending the session anyway |
| `--state-dir` | `~/.local/state/session_driver` | where the lock, the signal, the levers and the log live |
| `--companion` | off | the companion's instruction and clear line |
| `--no-remote-control` | off | launch without Remote Control |
| `--keep-api-key` | off | leave `ANTHROPIC_API_KEY` in the session's environment |

`python3 tools/session_driver.py --help` lists the rest. The Stop hook
reads its settings from the environment of the session:

| Variable | Does |
| --- | --- |
| `SAFE_BOUNDARY_CONTEXT` | the clear line in tokens; the driver sets it from `--context` |
| `SAFE_BOUNDARY_SUM` | a cap on the session's cumulative token count; off unless set |
| `SAFE_BOUNDARY_RENAG` | how much more context before the hook asks again; 100,000 |
| `SAFE_BOUNDARY_OFF` | set to 1 to switch the hook off |
| `SAFE_BOUNDARY_LOG` | a file for the hook's debug trail |
| `SAFE_BOUNDARY_AUDIT` | another place for `uncertified_ends.log` |

## The numbers to expect

- A new lane reads the roles file, its job and the code before it
  writes a line. On the first project, one lane's start-up took 29
  requests whose contexts added up to about 2,500,000 tokens. That
  count is the context of every request added up, and most of it is
  cached reads, which are billed at a lower rate than new input. It is
  1 measurement. A job should be worth more than its start-up, so give
  a lane a real piece of work.
- Every request re-reads the whole context, so a session left open
  past its stopping point pays its full size again on each message.
  The clearing is where the saving is.

## Limits worth knowing

- **The hooks reach every session in the folder.** An ordinary session
  started there is also held once at the line. Start it with
  `SAFE_BOUNDARY_OFF=1` to leave it out.
- **A driver restarts its session until told to stop.** Every restart
  spends tokens. Pass `--max-cycles`, or end a driver with
  `touch ~/.local/state/session_driver/<name>/STOP`.
- **`pause` refuses every tool until `resume`.** If a session is stuck
  paused, delete the `PAUSE` file in
  `~/.local/state/session_driver/<name>/` (for a session started by
  hand, under `by-session/<session id>/`).
- **The driver types into the terminal.** Do not type into a driver's
  own terminal at the moment it clears; half-typed text can turn the
  `/clear` into a message. The driver empties the input box first and
  clears again if the same session says the sentence twice.
- **The sentence must be exact**, down to the apostrophe and the full
  stop, on a line of its own. The hook asks once for the exact words
  if a session paraphrases it, and a quoted mention does not count.
- **The tools lean on Claude Code's inner workings**: the transcript
  file's token counts, the Stop hook's `last_assistant_message` field,
  the keys that empty the input box. A Claude Code update can break
  them without an error. If clears stop coming, read `driver.log` and
  run the self-tests again.
- **Messages between sessions are optional.** The roles file lets the
  integrator message a lane. A job file works without it.
- **Not yet used live:** `away` and `back`. Running a driver in a
  mirrored terminal has had less use than running it detached.
- **A session with no terminal at all** (`claude -p`) is outside this
  page.

---
session-lanes © 2026 Evan Lee Turner · Licensed CC BY 4.0 · https://github.com/evanleeturner/session-lanes

# session-lanes

Tools and templates for running several Claude Code sessions on one
project at once, with each session cleared and restarted for you.

A single Claude Code session on a long job fills its context, the
running record of the conversation. Every new message re-reads all of
it, so the session gets slower and costs more as it grows. The cure is
to clear the session at a good stopping point and start fresh from a
short written note. Doing that by hand means watching for the moment
and typing `/clear` yourself, for every session, all day.

This repository does it for you. Each session writes its note, ends
with one exact sentence, "It's safe to clear.", and a small program
outside the session types `/clear` and the session's first prompt
again. On top of that it gives the sessions roles, so several can work
on one repository without pushing over each other.

**Status: experimental.** It was built and measured by 1 person on a
few projects, starting in October 2026, on Linux. Read
[the limits](LANES_SETUP.md#limits-worth-knowing) before you rely on it.

## The pieces

| Piece | What it is |
| --- | --- |
| Integrator | the 1 session that merges the lanes' branches, runs every check and pushes |
| Lane | a worker session that builds one job in its own git worktree (a second checkout of the same repository in a folder beside it) and never pushes |
| Companion | a session that takes no jobs and waits for what you type, so you never have to type into the busy integrator |
| Job file, hand-off file | the short files that carry work to a lane and its report back |
| Session driver | the program outside a session that types `/clear` and the first prompt when the session says the sentence |

## What is in this repository

| Path | Holds |
| --- | --- |
| [`LANES_SETUP.md`](LANES_SETUP.md) | the setup guide: install, wire, launch and steer, step by step |
| [`DESIGN.md`](DESIGN.md) | how the system works and why: the roles, the files, each session's loop, the clear point, and the traps met so far |
| [`templates/`](templates/) | the files you copy into your project: the roles file, a job file, the hand-off files, the plan card, the queue card, the decision log, the hook settings |
| [`tools/`](tools/) | 3 Python programs, standard library only: `session_driver.py`, `safe_boundary_hook.py`, `control_words_hook.py` |
| [`skills/safe/`](skills/safe/) | the wrap-up skill that came first, for a project with a single session; it is not for use inside a lane |

## Quick start

You need Linux, Python 3.9 or newer, git, and Claude Code signed in
with a subscription login.

```bash
git clone https://github.com/evanleeturner/session-lanes.git
cd session-lanes
python3 tools/safe_boundary_hook.py --self-test
python3 tools/control_words_hook.py --self-test
python3 tools/session_driver.py --self-test
```

The 3 self-tests spend no tokens. They should print 42 of 42, 34 of 34
and 27 of 27. Run them from a plain terminal: inside a session that a
driver started, the driver's own settings are present and 1 check
fails.

Then follow [`LANES_SETUP.md`](LANES_SETUP.md). You can also paste that
page into Claude Code in your project and say "set this up".

## Safety, in short

- The hooks act on every Claude Code session started in the folder
  whose settings name them, including ones you start by hand.
- A driver restarts its session with no limit unless you pass
  `--max-cycles`. Every restart spends tokens.
- To end a driver: `touch ~/.local/state/session_driver/<name>/STOP`.
- To switch the Stop hook off for one session: start it with
  `SAFE_BOUNDARY_OFF=1` in its environment.

The guide has the full list.

## License

The code is under the MIT License. Every markdown file is under
Creative Commons Attribution 4.0 International (CC BY 4.0). See
[`LICENSE`](LICENSE) and [`LICENSE-CC-BY-4.0.txt`](LICENSE-CC-BY-4.0.txt).

To report a bug or a security problem, open an issue on this
repository. For a security problem, leave out the details and ask for
a private channel.

This project is not affiliated with or endorsed by Anthropic. Claude
and Claude Code are trademarks of Anthropic.

---
session-lanes © 2026 Evan Lee Turner · Licensed CC BY 4.0 · https://github.com/evanleeturner/session-lanes

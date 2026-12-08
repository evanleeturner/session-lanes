#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One interactive Claude Code session, driven: the clear typed for the operator.

Purpose: in the lane protocol (see the README) a session wraps itself up at
the clear point and ends with the exact completion sentence, and the
operator's only act is `/clear`. This driver automates that act as well,
while the session stays interactive and visible (in Remote Control, by
default), so the operator's replies still reach it. Nothing inside a
session can type into it, so this driver stands outside: it owns the
pseudo-terminal the session runs in, mirrors it to the operator's screen
when there is one, and when the Stop hook (`safe_boundary_hook.py`) reports
the completion sentence, it types `/clear` and the opening words. One
driver per session name. Here the typed `/clear` is the clear; the
session's exit is only a crash to recover from.

Flow:
  1. take the lock for the name (one name, one driver); launch
     `claude --remote-control <name> [--model M] "<words>"` in a pty this
     process owns (`claude --name <name> ...` under --no-remote-control),
     the words carrying the completion instruction (end at once with the
     exact completion sentence after the hand-off; sessions paraphrase it
     otherwise, measured 2026-10-19, and the hook reads only the exact
     words; --no-note drops it). The environment: without
     ANTHROPIC_API_KEY, so the sessions run on the subscription login
     (--keep-api-key keeps it); without an inherited SESSION_DRIVER_ROLE
     or SAFE_BOUNDARY_CONTEXT, so a driver started from a driven session's
     shell does not pass that session's role or line on; with
     SAFE_BOUNDARY_CERTIFIED_FILE naming this driver's signal file, which
     the Stop hook writes when the turn's last message carries the
     sentence, SESSION_DRIVER_STATE naming the state folder, where the
     control-words hook writes the levers, and SAFE_BOUNDARY_CONTEXT, the
     Stop hook's clear line, under --context or --companion (450000 for
     the companion)
  2. copy the session's screen to stdout when stdout is a terminal, the
     operator's keystrokes to the session when stdin is one, the window
     size always; with neither (nohup, setsid) the screen is drained and
     Remote Control is the operator's view
  3. the signal appears after at least --min-run seconds of the current
     open: wait a beat for the prompt, press Ctrl-C once (it empties
     whatever sits in the input box; a second press would exit, so never
     two), type `/clear`, Enter, wait for the fresh screen, type the
     words, Enter; one cycle counted
  3b. a signal carrying the id of the session just cleared means the clear
     did not take: text sat in the input box and `/clear` went in as a
     message (measured 2026-10-19 on the integrator: "now /clear", and the
     old session answered the opening words at full context). The driver
     clears again at once, --min-run or not, and the cycle is not counted
     twice
  4. the signal appears sooner than --min-run: the session started up and
     found nothing to do; it is left as it is, idle and reachable, so a
     lane never spins through start-up after start-up; the signal is
     dropped and logged
  4b. --handoff <folder>: a signal with no file under that folder changed
     since the current open is dropped and logged the same way, whatever
     the clock says: nothing was handed off. Measured 2026-10-19 to 10-24
     from three driver logs: opens that finished real work gave the
     sentence at a median of 65 min on the integrator and 20-23 min on a
     lane, empty start-ups at 2-10 min, and 49 completion sentences fell
     between 120 s and 600 s, where no --min-run tells a short job from a
     start-up that found nothing; the file does (lane B gave the sentence
     five times in half an hour on 2026-10-22, 3-10 min each, a fresh
     start-up paid every time)
  4c. --owner-quiet <seconds> (300) is the operator-quiet hold. A signal
     that comes while the operator typed into the session less than that
     long ago is held, not dropped: the driver reads the time of the
     operator's last typed word from the transcript the signal names (a
     user turn of human origin whose text is not the driver's own typed
     words, or a message the operator queued mid-turn), logs the hold, and
     clears when the quiet has run; a word the operator types meanwhile
     drops the hold, and the session gives the sentence again when it is
     ready. On 2026-10-27, twice, a companion answered the operator and the
     clear took the answer off the screen within 30 s, the second time
     24 s after the question. A word that asks for the clear (clear, wrap,
     safe or stop anywhere in the operator's last typed message) holds
     nothing; the clear comes at once. A message the session queued for
     itself is never the operator's word: a task notification, a
     subagent's hand-back, a peer's relay or idle notice (measured
     2026-11-01 over one machine's transcripts: 3,467 task notifications,
     452 hand-backs, 3,749 relays and 22 idle notices queued beside the
     operator's own lines). Before that rule, a companion's own 15-minute
     timer fired as a task notification seconds before its completion
     sentence, and the driver held the clear a second 15 minutes on it
     (on 2026-10-31 and again on 2026-11-01). A signal from a hook older
     than the path (two fields) clears as before; 0 turns the hold off
  5. the session exits on its own: relaunch after --relaunch-wait seconds,
     unless --no-relaunch
  6. the levers in the state dir, written by the operator's control words
     (`control_words_hook.py`) or by hand: STOP ends gracefully (the
     current turn interrupted, the wrap-up request typed, the session
     ended at its completion sentence or after --stop-grace seconds, never
     re-opened); KILL ends the session now; TYPE holds text the driver
     types and removes. --max-cycles reached, SIGTERM or SIGINT to the
     driver end it like STOP would after the grace. At the end the
     terminal is restored and the lock removed
  7. --companion: the session is the operator's companion, the session
     they type into beside the lanes, so the integrator's busy screen
     never interrupts them. The opening words carry the companion
     instruction instead of the completion instruction: take no job by
     file or by message, end each turn and wait for the operator, wrap up
     and give the sentence only at the operator's word or at the Stop
     hook's line, with no wait of its own: the driver waits (4c).
     SESSION_DRIVER_ROLE=companion reaches the hooks, so the away window
     never holds it. The clear and the re-open are the same as a lane's

Invariants:
  - Python 3.9 or newer, stdlib only; writes only under its state dir (lock, signal, STOP,
    driver.log); never writes into the project
  - INFO narrates each launch, completion sentence, cycle and end; DEBUG
    records the command, the kept environment names, the window size and
    every wait
  - `--self-test` runs a fake claude in a real pty under a temp folder; no
    tokens

Call: python3 tools/session_driver.py --name demo-lane-b \\
          --words "start demo lane B" --cwd ~/projects/demo \\
          [--model opus] [--state-dir DIR] [--min-run 120] [--owner-quiet 300] [--max-cycles N]
      python3 tools/session_driver.py --name demo-companion \\
          --words "start demo companion work" --companion --model opus
      python3 tools/session_driver.py --self-test
      touch ~/.local/state/session_driver/<name>/STOP    # ends a driver
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import logging
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty
from pathlib import Path

logger = logging.getLogger(__name__)

PHRASE = "It's safe to clear."
CERTIFY_NOTE = (
    "When this open has written or changed a hand-off and sent any message it owes, end your turn at once "
    f'with the exact words "{PHRASE}" alone on your last line, so the driver can clear you; do not wait '
    "for a reply, the fresh session receives it. With nothing to hand off, say so in a line and rest "
    "open without the phrase: it would only restart you fresh to find the same nothing."
)
# The companion's instruction: the session the operator types into beside the
# lanes. It takes no job and waits for the operator; the clear rule is the
# same, but the clear point is the operator's word or the hook's line, never a
# hand-off sent.
COMPANION_NOTE = (
    "You are the operator's companion session: take no job, by file or by message; "
    "report where things stand in a few lines, end your turn and wait for the operator's "
    "next message, and do the same after each task. Wrap up and end with the exact words "
    f'"{PHRASE}" alone on your last line only at the operator\'s word (clear, wrap, safe or stop) '
    "or when the Stop hook says the context is past the line, after the note for the next "
    "companion is written. At the operator's word: the note, then the phrase at once, no wait "
    "of your own. At the hook's line: never on a turn that printed something the operator asked "
    "for; say in a line that a session refresh is coming due, and give the phrase on a later "
    "turn that holds nothing new for the operator, after 5 quiet minutes. The driver alone holds "
    "a clear, until the operator has typed nothing for 5 minutes, and not at all after their "
    "clear word."
)
# The operator's word that asks for the clear: any of these anywhere in their
# last typed message, as people type sentences, not control words ("do a safe
# on this session and do a clear", "Run the clear process now"). A mention that
# is not an order costs nothing: the hold only ever guards a completion
# sentence, and the companion gives one only when the operator asked or the
# hook's line is past.
CLEAR_WORDS = re.compile(r"\b(?:clear|wrap|safe|stop)\b", re.IGNORECASE)
# Messages the session queues for itself, never the operator's typing (measured 2026-11-01).
MACHINE_QUEUED = re.compile(r"^\s*(?:<(?:task-notification|agent-message|cross-session-message)\b|\[Cross-session )")
# The companion's clear line: half again the builders' 300K, the hook's own
# default. The companion chats and reads for the operator and does no main
# work; at 300K it was cleared too soon (302K after 2.6 hours).
COMPANION_CONTEXT = 450_000
DEFAULT_STATE = (
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    / "session_driver"
)
# The typing beats, in seconds, each scaled by --tempo: let the prompt settle
# after the hook fired; let the slash menu catch up; let the fresh screen
# come up after the clear; let the words arrive before Enter.
BEATS = {"settle": 2.0, "cancel": 0.6, "slash": 0.6, "cleared": 3.0, "words": 0.4, "escape": 1.0}
ESCAPE = "\x1b"  # the interrupt key: cuts the running turn, harmless at an idle prompt
# One Ctrl-C at an idle prompt empties the input box (Claude Code's documented
# first press); a second press within its window exits the session, so the
# driver presses it once and never twice in a row.
CLEAR_INPUT = "\x03"
WRAP_REQUEST = (
    "Operator's control word: stop here. Write the hand-off as the work stands, "
    "nothing more; send its message if an integrator is live; then end your turn "
    f'with the exact words "{PHRASE}" alone on your last line.'
)
DETACHED_SIZE = (50, 200)  # rows, cols when no terminal is attached
# Names a running Claude Code session sets for its children. A session launched
# with them believes it is a child: transcript saving off, the Stop hook quiet
# (measured 2026-10-19). The operator's own CLAUDE_* settings are not among them.
NESTING_MARKERS = frozenset({
    "ANTHROPIC_API_KEY", "CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT",
    "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_BRIDGE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_SESSION_ID",
})
# Settings the driver sets for its own session and never passes on from the
# shell it was started in: a driver started from a driven companion's shell
# would otherwise give a lane the companion role and the companion's line.
DRIVER_SET = frozenset({"SESSION_DRIVER_ROLE", "SAFE_BOUNDARY_CONTEXT"})
ESCAPES = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[()][@-~]|\x1b[@-_]|[\r\x07]")


def plain(screen: bytes) -> str:
    """Return the screen bytes as text with the terminal control codes removed."""
    return ESCAPES.sub(b"", screen).decode("utf-8", "replace")


def child_env(signal_file: Path, state: Path, companion: bool = False, context: int = 0, keep_api_key: bool = False) -> dict[str, str]:
    """Return the session's environment: the operator's, less the API key (kept
    under keep_api_key), the nesting markers of any session this driver was
    started from, and any inherited DRIVER_SET name; plus the signal path for
    the Stop hook, the state folder for the control-words hook, the role when
    the session is the companion (the hooks read it), and the Stop hook's
    clear line when one is set (0 leaves the hook its own default)."""
    dropped = DRIVER_SET | (NESTING_MARKERS - {"ANTHROPIC_API_KEY"} if keep_api_key else NESTING_MARKERS)
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    env["SAFE_BOUNDARY_CERTIFIED_FILE"] = str(signal_file)
    env["SESSION_DRIVER_STATE"] = str(state)
    if companion:
        env["SESSION_DRIVER_ROLE"] = "companion"
    if context:
        env["SAFE_BOUNDARY_CONTEXT"] = str(context)
    return env


def opening_words(args: argparse.Namespace) -> str:
    """Return the words a session opens with: the operator's, plus an instruction
    unless --no-note: the completion instruction, or the companion's under --companion."""
    if args.no_note:
        return args.words
    return f"{args.words} {COMPANION_NOTE if args.companion else CERTIFY_NOTE}"


def command(args: argparse.Namespace) -> list[str]:
    """Return the claude command line: the session's name (its Remote Control
    name, or under --no-remote-control its display name), the model, and the
    opening words as the first message."""
    cmd = [args.claude, "--name" if args.no_remote_control else "--remote-control", args.name]
    if args.model:
        cmd += ["--model", args.model]
    cmd.append(opening_words(args))
    return cmd


def changed_since(folder: Path, since: float) -> bool:
    """Return True when any file under folder (git's own folder skipped) was
    modified at or after `since`, epoch seconds with a second of slack for
    filesystems that round: the mark that this open handed something off."""
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            try:
                if os.stat(os.path.join(root, name)).st_mtime >= since - 1.0:
                    return True
            except OSError:
                continue
    return False


def owner_turn(raw: bytes, ignore: frozenset[str]) -> tuple[float, str] | None:
    """Return the epoch time and the text of one transcript line when it is the
    operator's typed word, None otherwise: a user turn of human origin
    (`turnOrigin`, else `origin.kind`), not meta, or a message they queued while
    the session worked (`queue-operation` `enqueue`, measured 2026-10-27: a
    mid-turn message is written as that, never as a user turn); a peer's relayed
    message, the driver's own typed texts and the messages the session queues
    for itself (MACHINE_QUEUED) are not the operator's word."""
    if b'"user"' not in raw and b'"queue-operation"' not in raw:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(record, dict) or record.get("isMeta"):
        return None
    if record.get("type") == "queue-operation":
        if record.get("operation") != "enqueue":
            return None
        content = record.get("content")
    elif record.get("type") == "user":
        origin = record.get("turnOrigin") or (record.get("origin") or {}).get("kind")
        if origin != "human":
            return None
        content = (record.get("message") or {}).get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    else:
        return None
    if not isinstance(content, str) or content.strip() in ignore or "<cross-session-message" in content:
        return None
    if MACHINE_QUEUED.match(content):
        return None
    try:
        return dt.datetime.fromisoformat(str(record.get("timestamp")).replace("Z", "+00:00")).timestamp(), content
    except ValueError:
        return None


def owner_last_typed(transcript: Path, ignore: frozenset[str]) -> tuple[float, str] | None:
    """Return the epoch time and the text of the operator's last typed word in the
    transcript, or None when it has none or cannot be read. Read from the end
    in 64 KiB blocks: a long transcript costs one block, not a pass."""
    try:
        with transcript.open("rb") as fh:
            pos = transcript.stat().st_size
            rest = b""
            while pos > 0:
                step = min(65536, pos)
                pos -= step
                fh.seek(pos)
                lines = (fh.read(step) + rest).split(b"\n")
                if pos > 0:
                    rest, lines = lines[0], lines[1:]
                for raw in reversed(lines):
                    word = owner_turn(raw, ignore)
                    if word is not None:
                        return word
    except OSError:
        return None
    return None


def hook_wired(cwd: Path) -> bool:
    """Return True when a settings file the session will read names the Stop hook."""
    candidates = (
        cwd / ".claude" / "settings.json",
        cwd / ".claude" / "settings.local.json",
        Path.home() / ".claude" / "settings.json",
    )
    for path in candidates:
        try:
            if "safe_boundary_hook" in path.read_text(encoding="utf-8"):
                return True
        except OSError:
            continue
    return False


def pid_alive(pid: int) -> bool:
    """Return True when a process with this pid exists."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def take_lock(path: Path) -> bool:
    """Write this pid to the lock unless a live driver holds it; True when taken."""
    try:
        holder = int(path.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        holder = 0
    if holder and holder != os.getpid() and pid_alive(holder):
        return False
    path.write_text(f"{os.getpid()}\n", encoding="utf-8")
    return True


def set_winsize(fd: int, rows: int, cols: int) -> None:
    """Tell the pty its window size, so the session lays its screen out."""
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


class Driver:
    """The loop around one session: launch, mirror, watch the signal, type, relaunch."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.state = Path(args.state_dir).expanduser() / args.name
        self.state.mkdir(parents=True, exist_ok=True)
        self.lock = self.state / "lock"
        self.signal_file = self.state / "signal"
        self.stop_file = self.state / "STOP"
        self.kill_file = self.state / "KILL"
        self.type_file = self.state / "TYPE"
        self.stop_asked_at: float | None = None
        self.mirror_out = sys.stdout.isatty()
        self.mirror_in = sys.stdin.isatty()
        self.stopping = False
        self.resized = True
        self.cycles = 0
        self.launches = 0
        self.cleared_id: str | None = None  # the session id whose certify was answered by a typed /clear
        self.held: dict | None = None  # a certify waiting on the operator's quiet: id, transcript, their last word, due
        self.reclears = 0
        self.saved_tty: list | None = None
        self.tail = b""
        self.screen_log = open(args.screen_log, "ab") if args.screen_log else None

    # -- the terminal the operator sits at -------------------------------------

    def enter_raw(self) -> None:
        """Pass the operator's keystrokes straight through while the mirror is up."""
        if self.mirror_in:
            self.saved_tty = termios.tcgetattr(0)
            tty.setraw(0)

    def leave_raw(self) -> None:
        """Give the operator's terminal back as it was."""
        if self.saved_tty is not None:
            termios.tcsetattr(0, termios.TCSADRAIN, self.saved_tty)
            self.saved_tty = None

    def window(self) -> tuple[int, int]:
        """Return (rows, cols): the operator's terminal, or the detached default."""
        if self.mirror_out:
            size = shutil.get_terminal_size(fallback=(DETACHED_SIZE[1], DETACHED_SIZE[0]))
            return size.lines, size.columns
        return DETACHED_SIZE

    # -- one session ---------------------------------------------------------

    def spawn(self) -> tuple[int, int]:
        """Fork the session into its own pty; return (pid, master fd)."""
        cmd = command(self.args)
        env = child_env(self.signal_file, self.state, self.args.companion, self.args.context, self.args.keep_api_key)
        pid, fd = pty.fork()
        if pid == 0:  # the child: become the session
            try:
                os.chdir(self.args.cwd)
                os.execvpe(cmd[0], cmd, env)
            except OSError as exc:
                os.write(2, f"session_driver: cannot start {cmd[0]}: {exc}\n".encode())
                os._exit(127)
        rows, cols = self.window()
        set_winsize(fd, rows, cols)
        self.launches += 1
        logger.info("launch %d: %s as %s '%s'", self.launches, cmd[0], "session" if self.args.no_remote_control else "Remote Control", self.args.name)
        logger.debug("command %s", cmd)
        removed = sorted(k for k in os.environ if k not in env)
        logger.debug("environment kept %d names; removed %s", len(env), removed)
        logger.debug("CLAUDE_* names kept: %s", sorted(k for k in env if k.startswith("CLAUDE")))
        logger.debug("window %dx%d, mirror out=%s in=%s", rows, cols, self.mirror_out, self.mirror_in)
        logger.debug("role %s", env.get("SESSION_DRIVER_ROLE", "lane or integrator (unset)"))
        return pid, fd

    def drain(self, fd: int, timeout: float) -> bool:
        """Move bytes for up to `timeout` seconds; False once the session's side is gone."""
        readers = [fd] + ([0] if self.mirror_in else [])
        try:
            ready, _, _ = select.select(readers, [], [], timeout)
        except InterruptedError:
            return True
        for source in ready:
            try:
                data = os.read(source, 65536)
            except OSError:
                return source != fd
            if not data:
                return source != fd
            if source == fd:
                self.tail = (self.tail + data)[-4096:]
                if self.screen_log:
                    self.screen_log.write(data)
                    self.screen_log.flush()
                if self.mirror_out:
                    os.write(1, data)
            else:
                os.write(fd, data)
        return True

    def pause(self, fd: int, seconds: float) -> bool:
        """Wait `seconds` while still moving bytes; False once the session is gone."""
        end = time.monotonic() + seconds * self.args.tempo
        while time.monotonic() < end:
            if not self.drain(fd, min(0.1, max(0.0, end - time.monotonic()))):
                return False
        return True

    def type_into(self, fd: int, text: str) -> None:
        """Send text to the session as if typed."""
        os.write(fd, text.encode("utf-8"))

    def reopen(self, fd: int) -> bool:
        """Empty the input box, type /clear and the opening words; False once the session is gone midway."""
        logger.info("certified: emptying the input box, typing /clear and the opening words")
        steps = (("settle", None), (CLEAR_INPUT, "cancel"), ("/clear", "slash"), ("\r", "cleared"), (opening_words(self.args), "words"), ("\r", None))
        for step, beat in steps:
            if step == "settle":
                ok = self.pause(fd, BEATS["settle"])
            else:
                self.type_into(fd, step)
                logger.debug("typed %r, wait %s", step, beat)
                ok = self.pause(fd, BEATS[beat]) if beat else True
            if not ok:
                return False
        return True

    def type_from_file(self, fd: int) -> None:
        """Type the text the TYPE file holds, then remove it: the operator's lever from a terminal."""
        try:
            text = self.type_file.read_text(encoding="utf-8").strip()
        except OSError:
            return
        self.type_file.unlink(missing_ok=True)
        if not text:
            return
        logger.info("TYPE: typing %d characters from the file", len(text))
        logger.debug("typed from file %r", text[:80])
        self.type_into(fd, text)
        if self.pause(fd, BEATS["words"]):
            self.type_into(fd, "\r")

    def typed_by_driver(self) -> frozenset[str]:
        """Return the texts this driver types into the session itself: never the operator's word."""
        return frozenset({opening_words(self.args).strip(), WRAP_REQUEST.strip()})

    def hold_for_owner(self, stamp: str, session_id: str) -> float:
        """Return the seconds the clear must still wait for the operator's quiet, and
        set the hold when it is more than 0. 0 at once when the hold is off, the
        signal names no transcript (an older hook), the transcript holds no word
        of the operator's, their last word asks for the clear (CLEAR_WORDS), or
        they have been quiet --owner-quiet seconds already."""
        self.held = None
        quiet = self.args.owner_quiet
        parts = stamp.split()
        if quiet <= 0 or len(parts) < 3:
            return 0.0
        transcript = Path(parts[2])
        word = owner_last_typed(transcript, self.typed_by_driver())
        if word is None:
            logger.debug("no operator word in %s: no hold", transcript)
            return 0.0
        last, text = word
        asked = CLEAR_WORDS.search(text)
        if asked:
            logger.info("the operator's last typed word asks for the clear (%r, %.0f s ago): no hold, clearing now", asked.group(0), time.time() - last)
            return 0.0
        wait = last + quiet - time.time()
        if wait <= 0:
            return 0.0
        self.held = {"id": session_id, "transcript": transcript, "last": last, "due": time.monotonic() + wait}
        logger.info(
            "held: the operator typed %.0f s ago; the clear waits %.0f s more, until they have been quiet %d s; a word they type meanwhile drops it",
            time.time() - last, wait, quiet,
        )
        logger.debug("hold: session %s, transcript %s, the operator's last word at %s", session_id, transcript, time.strftime("%H:%M:%S", time.localtime(last)))
        return wait

    def release_hold(self) -> str | None:
        """The hold is due: return the session id to clear when the operator typed
        nothing since, else None, the clear dropped and the hold forgotten."""
        held, self.held = self.held, None
        if held is None:
            return None
        word = owner_last_typed(held["transcript"], self.typed_by_driver())
        if word is not None and word[0] > held["last"] + 0.5:
            logger.info("the operator typed at %s during the hold: the clear is dropped; the session certifies again when it is ready", time.strftime("%H:%M:%S", time.localtime(word[0])))
            return None
        logger.info("the operator quiet %d s since their last word: clearing now", self.args.owner_quiet)
        return str(held["id"])

    def take_signal(self) -> str | None:
        """Return and remove the hook's signal, or None when there is none."""
        try:
            text = self.signal_file.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        self.signal_file.unlink(missing_ok=True)
        return text

    def end_session(self, pid: int) -> int:
        """Ask the session to end, then make it; return its exit status."""
        for sig, grace in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 2.0)):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                break
            end = time.monotonic() + grace
            while time.monotonic() < end:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    return status
                time.sleep(0.05)
        try:
            return os.waitpid(pid, 0)[1]
        except ChildProcessError:
            return 0

    def serve(self, pid: int, fd: int) -> int:
        """Run one session until it exits or the driver must stop; return its exit status."""
        opened = time.monotonic()
        opened_wall = time.time()
        self.cleared_id = None  # a new process is a new session; only a /clear typed into this one can fail to take
        alive = True
        while True:
            if self.resized:
                self.resized = False
                rows, cols = self.window()
                try:
                    set_winsize(fd, rows, cols)
                except OSError:
                    pass
            if not self.drain(fd, self.args.poll):
                alive = False
            done, status = os.waitpid(pid, os.WNOHANG)
            if done or not alive:
                if not done:
                    status = os.waitpid(pid, 0)[1]
                logger.info("the session exited, status %d", status)
                logger.debug("screen tail: %s", plain(self.tail[-800:]).strip()[-400:])
                return status
            if self.kill_file.exists():
                logger.info("KILL: ending the session now, and the driver")
                logger.debug("screen tail: %s", plain(self.tail[-800:]).strip()[-400:])
                self.stopping = True
                return self.end_session(pid)
            if self.stop_file.exists() and self.stop_asked_at is None:
                self.stopping = True
                self.stop_asked_at = time.monotonic()
                try:
                    by_word = "word" in self.stop_file.read_text(encoding="utf-8")
                except OSError:
                    by_word = False
                if by_word:
                    logger.info("STOP by the operator's word: the hook gave the session its wrap-up; the session ends at its certify or after %.0f s", self.args.stop_grace)
                else:
                    logger.info("STOP: interrupting the turn, typing the wrap-up request; the session ends at its certify or after %.0f s", self.args.stop_grace)
                    self.type_into(fd, ESCAPE)
                    if self.pause(fd, BEATS["escape"]):
                        self.type_into(fd, WRAP_REQUEST)
                        if self.pause(fd, BEATS["words"]):
                            self.type_into(fd, "\r")
            if self.stop_asked_at is not None and time.monotonic() - self.stop_asked_at > self.args.stop_grace:
                logger.info("STOP: no certify within the grace; ending the session")
                logger.debug("screen tail: %s", plain(self.tail[-800:]).strip()[-400:])
                return self.end_session(pid)
            self.type_from_file(fd)
            stamp = self.take_signal()
            if stamp is None:
                if self.held is None or time.monotonic() < self.held["due"]:
                    continue
                session_id = self.release_hold()
                if session_id is None:
                    continue
                if self.stop_asked_at is not None:
                    logger.info("STOP: the held certify is due; ending the session, no re-open")
                    return self.end_session(pid)
            else:
                ran = time.monotonic() - opened
                logger.info("signal from the hook (%s) after %.0f s of this open", stamp, ran)
                if self.stop_asked_at is not None:
                    logger.info("STOP: certified; ending the session, no re-open")
                    return self.end_session(pid)
                session_id = stamp.split()[0] if stamp else ""
                if self.cleared_id and session_id == self.cleared_id:
                    self.reclears += 1
                    self.cycles -= 1
                    logger.warning("the clear did not take: the session just cleared (%s) certified again, so the typed /clear went in as text; clearing again now", session_id)
                elif ran < self.args.min_run:
                    logger.info("certified after %.0f s, under --min-run %d: left alone, idle and reachable", ran, self.args.min_run)
                    continue
                elif self.args.handoff and not changed_since(Path(self.args.handoff), opened_wall):
                    logger.info("certified after %.0f s with no file under %s changed since the open: nothing handed off, left alone, idle and reachable", ran, self.args.handoff)
                    continue
                elif self.hold_for_owner(stamp, session_id) > 0:
                    continue
            if not self.reopen(fd):
                continue
            self.cleared_id = session_id
            self.cycles += 1
            opened = time.monotonic()
            opened_wall = time.time()
            logger.info("cycle %d: the session is fresh and has its words", self.cycles)
            if self.args.max_cycles and self.cycles >= self.args.max_cycles:
                logger.info("--max-cycles %d reached: ending the session and the driver", self.args.max_cycles)
                self.stopping = True
                self.pause(fd, BEATS["settle"])  # let the words just typed arrive before the end
                return self.end_session(pid)

    # -- the loop ------------------------------------------------------------

    def on_stop_signal(self, signum: int, _frame: object) -> None:
        """SIGTERM or SIGINT to the driver: stop after the session is ended."""
        logger.info("signal %d to the driver: stopping", signum)
        self.stopping = True
        self.stop_file.touch()
        if self.stop_asked_at is None:
            self.stop_asked_at = time.monotonic() - self.args.stop_grace + 5.0  # a signal gives the session 5 s

    def on_winch(self, _signum: int, _frame: object) -> None:
        """The operator's terminal changed size: pass it on at the next loop."""
        self.resized = True

    def run(self) -> int:
        """Drive sessions until STOP, the cycle cap or a signal; 0 on a clean end, 2 when the lock is held."""
        if not take_lock(self.lock):
            logger.error("lock held by a live driver for '%s' (%s): one name, one driver", self.args.name, self.lock)
            return 2
        for stale in (self.stop_file, self.kill_file, self.type_file, self.signal_file):
            stale.unlink(missing_ok=True)
        inherited = sorted(k for k in os.environ if k in DRIVER_SET)
        if inherited:
            logger.warning("not passed on to the session from this shell: %s; --companion and --context set them", ", ".join(inherited))
        if not hook_wired(Path(self.args.cwd)):
            logger.warning("no settings file under %s or ~/.claude names safe_boundary_hook: without the Stop hook no certify signal ever comes", self.args.cwd)
        signal.signal(signal.SIGTERM, self.on_stop_signal)
        signal.signal(signal.SIGINT, self.on_stop_signal)
        if self.mirror_out:
            signal.signal(signal.SIGWINCH, self.on_winch)
        self.enter_raw()
        try:
            while not self.stopping:
                pid, fd = self.spawn()
                try:
                    self.serve(pid, fd)
                finally:
                    os.close(fd)
                if self.stopping or self.args.no_relaunch:
                    break
                logger.info("relaunch in %.1f s", self.args.relaunch_wait)
                end = time.monotonic() + self.args.relaunch_wait
                while time.monotonic() < end and not self.stop_file.exists():
                    time.sleep(0.05)
                if self.stop_file.exists():
                    break
        finally:
            self.leave_raw()
            self.lock.unlink(missing_ok=True)
            logger.info("driver ended: %d launches, %d cycles, %d clear(s) that did not take and were typed again", self.launches, self.cycles, self.reclears)
        return 0


# -- the self-test -----------------------------------------------------------

FAKE_CLAUDE = r'''#!/usr/bin/env python3
"""A fake claude for the driver's self-test: notes what it is given and typed,
and plays the Stop hook by writing the signal file when a turn would end
with the certify phrase."""
import os, signal, sys, time
log = open(os.environ["FAKE_LOG"], "a", encoding="utf-8")
def note(line):
    log.write(line + "\n"); log.flush()
session = 1
stale = os.environ.get("FAKE_STALE_INPUT", "")   # text sitting in the input box
ignore_clear = bool(os.environ.get("FAKE_IGNORE_CLEAR_ONCE"))
def on_interrupt(*_):
    global stale
    stale = ""
    note("ctrl-c: the input box emptied")
signal.signal(signal.SIGINT, on_interrupt)
signal_file = os.environ.get("SAFE_BOUNDARY_CERTIFIED_FILE")
note("env " + ("signal-set" if signal_file else "signal-missing")
     + (" key-leaked" if os.environ.get("ANTHROPIC_API_KEY") else " key-clean"))
note("argv " + " ".join(sys.argv[1:]))
note("state " + os.environ.get("SESSION_DRIVER_STATE", "unset"))
note("role " + os.environ.get("SESSION_DRIVER_ROLE", "unset"))
note("context " + os.environ.get("SAFE_BOUNDARY_CONTEXT", "unset"))
words = sys.argv[-1]
def certify():
    time.sleep(0.2)
    open(signal_file, "w", encoding="utf-8").write(f"fake-{os.getpid()}-{session} now\n")
print("fake claude up", flush=True)
if not os.environ.get("FAKE_NO_CERTIFY"):
    time.sleep(float(os.environ.get("FAKE_FIRST_DELAY", "0")))
    certify()
exit_after = int(os.environ.get("FAKE_EXIT_AFTER", "0")); seen = 0
while True:
    line = sys.stdin.readline()
    if not line:
        break
    line = stale + line.rstrip("\r\n").lstrip("\x1b"); stale = ""
    if not line:
        continue
    note("typed " + line); seen += 1
    if os.environ.get("FAKE_CERTIFY_ANY"):
        certify(); continue
    if line == "/clear":
        if ignore_clear:
            ignore_clear = False; note("ignored /clear once")
        else:
            session += 1; print("cleared", flush=True)
    elif line == words and not os.environ.get("FAKE_NO_CERTIFY"):
        certify()
    if exit_after and seen >= exit_after:
        note("exit"); sys.exit(0)
'''


def self_test() -> int:
    """Run the planted faults against a fake claude in a real pty; print the receipts; 0 when all hold."""
    rows: list[tuple[str, bool, str]] = []
    words = "start fake lane A"
    opening = f"{words} {CERTIFY_NOTE}"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        fake = folder / "claude"
        fake.write_text(FAKE_CLAUDE, encoding="utf-8")
        fake.chmod(0o755)
        (folder / ".claude").mkdir()
        (folder / ".claude" / "settings.json").write_text('{"hooks": {"Stop": [{"hooks": [{"command": "python3 safe_boundary_hook.py"}]}]}}', encoding="utf-8")

        def driver(name: str, *extra: str, env: dict | None = None, wait: bool = True) -> subprocess.Popen | subprocess.CompletedProcess:
            log = folder / f"{name}.fake.log"
            base = dict(os.environ, FAKE_LOG=str(log), ANTHROPIC_API_KEY="sk-test-must-not-leak")
            base.update(env or {})
            cmd = [sys.executable, __file__, "--name", name, "--words", words, "--cwd", str(folder), "--claude", str(fake), "--state-dir", str(folder / "state"), "--tempo", "0.05", "--poll", "0.05", "--relaunch-wait", "0.2", "--stop-grace", "0.6", "--verbose", *extra]
            if wait:
                return subprocess.run(cmd, capture_output=True, text=True, env=base, stdin=subprocess.DEVNULL, timeout=30, check=False)
            return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=base)

        def fake_log(name: str) -> list[str]:
            path = folder / f"{name}.fake.log"
            return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

        def driver_log(name: str) -> str:
            path = folder / "state" / name / "driver.log"
            return path.read_text(encoding="utf-8") if path.exists() else ""

        def check(name: str, held: bool, detail: str) -> None:
            rows.append((name, held, detail))

        # 1. two cycles, typed in order, the key kept out, then the driver ends
        proc = driver("t1", "--min-run", "0", "--max-cycles", "2")
        typed = [line for line in fake_log("t1") if line.startswith("typed")]
        check(
            "two cycles: /clear then the words with the certify sentence, twice, in order",
            proc.returncode == 0 and typed == ["typed /clear", f"typed {opening}"] * 2 and "cycle 2" in driver_log("t1"),
            f"exit {proc.returncode}, typed {[line[:40] for line in typed]}",
        )
        argv_line = next((line for line in fake_log("t1") if line.startswith("argv")), "")
        check("the first launch opens with the same words and sentence", argv_line.endswith(opening), argv_line[-60:] or "no argv line")
        env_line = next((line for line in fake_log("t1") if line.startswith("env")), "")
        check("the session sees the signal path and never the API key", env_line == "env signal-set key-clean", env_line or "no env line")
        state_line = next((line for line in fake_log("t1") if line.startswith("state")), "")
        check("the session sees its state folder for the control words", state_line.endswith(str(folder / "state" / "t1")), state_line[-40:] or "no state line")
        role_line = next((line for line in fake_log("t1") if line.startswith("role")), "")
        check("a lane: no role in the environment", role_line == "role unset", role_line or "no role line")
        context_line = next((line for line in fake_log("t1") if line.startswith("context")), "")
        check("a lane: no clear line in the environment, the hook keeps its 300K", context_line == "context unset", context_line or "no context line")
        check("the lock is removed at the end", not (folder / "state" / "t1" / "lock").exists(), "lock present" if (folder / "state" / "t1" / "lock").exists() else "no lock")

        # 1c. a driver started from a driven companion's shell: the inherited role and line never reach a lane (3.2a)
        proc = driver("t1c", "--min-run", "0", "--max-cycles", "1", env={"SESSION_DRIVER_ROLE": "companion", "SAFE_BOUNDARY_CONTEXT": "450000"})
        role_line = next((line for line in fake_log("t1c") if line.startswith("role")), "")
        context_line = next((line for line in fake_log("t1c") if line.startswith("context")), "")
        check(
            "started from a companion's shell: the inherited role and clear line never reach a lane",
            proc.returncode == 0 and role_line == "role unset" and context_line == "context unset" and "not passed on" in driver_log("t1c"),
            f"{role_line or 'no role line'}, {context_line or 'no context line'}",
        )

        # 1d. Remote Control by default; --no-remote-control names the session instead; --keep-api-key passes the key on
        default_argv = next((line for line in fake_log("t1") if line.startswith("argv")), "")
        proc = driver("t1d", "--min-run", "0", "--max-cycles", "1", "--no-remote-control", "--keep-api-key")
        argv_line = next((line for line in fake_log("t1d") if line.startswith("argv")), "")
        env_line = next((line for line in fake_log("t1d") if line.startswith("env")), "")
        check(
            "default --remote-control <name>; --no-remote-control: --name <name>; --keep-api-key: the key reaches the session",
            proc.returncode == 0 and default_argv.startswith("argv --remote-control t1 ") and argv_line.startswith("argv --name t1d ") and "--remote-control" not in argv_line and env_line == "env signal-set key-leaked",
            f"{default_argv[:28]} / {argv_line[:20]} / {env_line}",
        )

        # 1b. the companion: the companion sentence instead of the certify sentence, the role in the environment
        companion_opening = f"{words} {COMPANION_NOTE}"
        proc = driver("t1b", "--companion", "--min-run", "0", "--max-cycles", "1")
        typed = [line for line in fake_log("t1b") if line.startswith("typed")]
        argv_line = next((line for line in fake_log("t1b") if line.startswith("argv")), "")
        role_line = next((line for line in fake_log("t1b") if line.startswith("role")), "")
        check(
            "--companion: opens and re-opens with the companion sentence, never the certify one",
            proc.returncode == 0 and argv_line.endswith(companion_opening) and typed == ["typed /clear", f"typed {companion_opening}"] and CERTIFY_NOTE not in argv_line,
            f"exit {proc.returncode}, typed {[line[:30] for line in typed]}, argv ...{argv_line[-50:]}",
        )
        check("--companion: the role reaches the session's environment", role_line == "role companion", role_line or "no role line")
        context_line = next((line for line in fake_log("t1b") if line.startswith("context")), "")
        check("--companion: the clear line is 450000, half again the builders' 300K", context_line == "context 450000", context_line or "no context line")

        # 2. a quick certify leaves the session alone; STOP ends the driver
        popen = driver("t2", "--min-run", "1000", wait=False)
        time.sleep(1.5)
        (folder / "state" / "t2" / "STOP").touch()
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t2") if line.startswith("typed")]
        check(
            "certified under --min-run: left alone; STOP types the wrap-up request, ends after the grace",
            code == 0 and len(typed) == 1 and typed[0].startswith("typed Operator's control word: stop here") and "left alone" in driver_log("t2") and "no certify within the grace" in driver_log("t2"),
            f"exit {code}, typed {[line[:50] for line in typed]}",
        )

        # 2b. STOP with a session that certifies on the wrap-up: ended at the certify, never re-opened
        popen = driver("t2b", "--min-run", "1000", env={"FAKE_NO_CERTIFY": "1", "FAKE_CERTIFY_ANY": "1"}, wait=False)
        time.sleep(1.0)
        (folder / "state" / "t2b" / "STOP").touch()
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t2b") if line.startswith("typed")]
        check(
            "STOP, the session certifies on the request: ended at the certify, no /clear typed",
            code == 0 and len(typed) == 1 and "typed /clear" not in typed and "certified; ending" in driver_log("t2b"),
            f"exit {code}, typed {[line[:40] for line in typed]}",
        )

        # 2d. STOP written by the control word: nothing typed, the session ends at its certify
        popen = driver("t2d", "--min-run", "1000", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        (folder / "state" / "t2d" / "STOP").write_text("stop by the operator's word\n", encoding="utf-8")
        time.sleep(0.3)
        (folder / "state" / "t2d" / "signal").write_text("fake-session now\n", encoding="utf-8")
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t2d") if line.startswith("typed")]
        check(
            "STOP by the operator's word: nothing typed, ended at the certify",
            code == 0 and typed == [] and "by the operator's word" in driver_log("t2d") and "certified; ending" in driver_log("t2d"),
            f"exit {code}, typed {typed}",
        )

        # 2h. --handoff: a certify with no file changed under the folder since the open is left alone; one changed file, and the clear comes
        hdir = folder / "records"
        hdir.mkdir(exist_ok=True)
        (hdir / "OLD.md").write_text("before the open\n", encoding="utf-8")
        os.utime(hdir / "OLD.md", (time.time() - 10, time.time() - 10))
        popen = driver("t2h", "--min-run", "0", "--max-cycles", "1", "--handoff", str(hdir), env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.5)
        (folder / "state" / "t2h" / "signal").write_text("fake-session now\n", encoding="utf-8")
        time.sleep(0.8)
        alone = "nothing handed off" in driver_log("t2h")
        (hdir / "HANDOFF.md").write_text("after the open\n", encoding="utf-8")
        (folder / "state" / "t2h" / "signal").write_text("fake-session now\n", encoding="utf-8")
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t2h") if line.startswith("typed")]
        check(
            "--handoff: no file changed since the open, left alone; one file changed, the clear comes",
            code == 0 and alone and typed == ["typed /clear", f"typed {opening}"] and "cycle 1" in driver_log("t2h"),
            f"exit {code}, alone={alone}, typed {[line[:30] for line in typed]}",
        )

        # 2c. KILL ends the session at once; TYPE types text
        popen = driver("t2c", "--min-run", "1000", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        (folder / "state" / "t2c" / "TYPE").write_text("hello from the file\n", encoding="utf-8")
        time.sleep(0.8)
        (folder / "state" / "t2c" / "KILL").touch()
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t2c") if line.startswith("typed")]
        check(
            "TYPE types the file's text; KILL ends the session now",
            code == 0 and typed == ["typed hello from the file"] and "KILL" in driver_log("t2c"),
            f"exit {code}, typed {typed}",
        )

        # 2e. text sits in the input box: the Ctrl-C before /clear empties it, the clear takes
        proc = driver("t2e", "--min-run", "0", "--max-cycles", "2", env={"FAKE_STALE_INPUT": "now "})
        typed = [line for line in fake_log("t2e") if line.startswith("typed")]
        check(
            "text in the input box: Ctrl-C empties it first, /clear arrives whole, two cycles",
            proc.returncode == 0 and typed == ["typed /clear", f"typed {opening}"] * 2 and "ctrl-c: the input box emptied" in fake_log("t2e"),
            f"exit {proc.returncode}, typed {[line[:30] for line in typed]}",
        )

        # 2f. the clear does not take: the same session certifies again under --min-run; the driver clears again at once
        popen = driver("t2f", "--min-run", "1", env={"FAKE_IGNORE_CLEAR_ONCE": "1", "FAKE_FIRST_DELAY": "1.5"}, wait=False)
        time.sleep(5.0)
        (folder / "state" / "t2f" / "KILL").touch()
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t2f") if line.startswith("typed")]
        log_text = driver_log("t2f")
        warned, alone = log_text.find("did not take"), log_text.find("left alone")
        check(
            "a clear that did not take (same id certifies again, under --min-run): typed again at once, counted once",
            code == 0 and typed == ["typed /clear", f"typed {opening}"] * 2 and 0 <= warned < alone and "1 cycles, 1 clear(s)" in log_text,
            f"exit {code}, typed {len(typed)} lines, warned at {warned}, fresh session left alone at {alone}",
        )

        # 5. the operator-quiet hold: a transcript with the operator's word just typed holds the clear, then it comes
        def transcript(name: str, *turns: tuple[float, str]) -> Path:
            """A transcript with user turns of human origin at offsets in seconds from now."""
            path = folder / f"{name}.jsonl"
            lines = [json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}})]
            for offset, text in turns:
                when = dt.datetime.fromtimestamp(time.time() + offset, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
                lines.append(json.dumps({"type": "user", "turnOrigin": "human", "timestamp": when, "message": {"role": "user", "content": text}}))
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return path

        popen = driver("t5", "--min-run", "0", "--max-cycles", "1", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5 = transcript("t5", (-120.0, "an old question"), (-0.5, "1 yes, 2 yes"))
        (folder / "state" / "t5" / "signal").write_text(f"fake-session now {tr5}\n", encoding="utf-8")
        time.sleep(1.0)
        held_first = "held: the operator typed" in driver_log("t5") and not [line for line in fake_log("t5") if line.startswith("typed")]
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t5") if line.startswith("typed")]
        check(
            "--owner-quiet: the operator's word 0.5 s old holds the clear; quiet run, the clear comes",
            code == 0 and held_first and typed == ["typed /clear", f"typed {opening}"] and "quiet 3 s since their last word: clearing now" in driver_log("t5"),
            f"exit {code}, held first={held_first}, typed {[line[:30] for line in typed]}",
        )

        # 5b. the operator types during the hold: the clear is dropped, nothing typed
        popen = driver("t5b", "--min-run", "0", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5b = transcript("t5b", (-0.5, "a question"))
        (folder / "state" / "t5b" / "signal").write_text(f"fake-session now {tr5b}\n", encoding="utf-8")
        time.sleep(1.0)
        with tr5b.open("a", encoding="utf-8") as fh:
            when = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            fh.write(json.dumps({"type": "user", "turnOrigin": "human", "timestamp": when, "message": {"role": "user", "content": "wait, one more"}}) + "\n")
        time.sleep(3.0)
        dropped = "during the hold: the clear is dropped" in driver_log("t5b")
        (folder / "state" / "t5b" / "KILL").touch()
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t5b") if line.startswith("typed")]
        check(
            "--owner-quiet: the operator types during the hold, the clear is dropped and nothing is typed",
            code == 0 and dropped and typed == [],
            f"exit {code}, dropped={dropped}, typed {typed}",
        )

        # 5c. the driver's own words, just typed, and a peer's turn are not the operator's; the operator's old word is quiet enough
        popen = driver("t5c", "--min-run", "0", "--max-cycles", "1", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5c = transcript("t5c", (-60.0, "an old question"), (-0.3, opening))
        with tr5c.open("a", encoding="utf-8") as fh:
            when = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            fh.write(json.dumps({"type": "user", "turnOrigin": "peer", "isMeta": True, "timestamp": when, "message": {"role": "user", "content": "a peer's message"}}) + "\n")
        (folder / "state" / "t5c" / "signal").write_text(f"fake-session now {tr5c}\n", encoding="utf-8")
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t5c") if line.startswith("typed")]
        check(
            "--owner-quiet: the driver's own words and a peer's turn are not the operator's word; cleared at once",
            code == 0 and typed == ["typed /clear", f"typed {opening}"] and "held:" not in driver_log("t5c"),
            f"exit {code}, typed {[line[:30] for line in typed]}",
        )

        # 5d. a message the operator queued while the session worked is their word; a peer's queued relay is not
        popen = driver("t5d", "--min-run", "0", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5d = transcript("t5d", (-120.0, "an old question"))
        with tr5d.open("a", encoding="utf-8") as fh:
            when = dt.datetime.fromtimestamp(time.time() - 0.5, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            fh.write(json.dumps({"type": "queue-operation", "operation": "enqueue", "timestamp": when, "content": "But I do feel there needs to be a wait"}) + "\n")
        (folder / "state" / "t5d" / "signal").write_text(f"fake-session now {tr5d}\n", encoding="utf-8")
        time.sleep(1.0)
        held_queued = "held: the operator typed" in driver_log("t5d")
        (folder / "state" / "t5d" / "KILL").touch()
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        popen2 = driver("t5e", "--min-run", "0", "--max-cycles", "1", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5e = transcript("t5e", (-120.0, "an old question"))
        with tr5e.open("a", encoding="utf-8") as fh:
            when = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            fh.write(json.dumps({"type": "queue-operation", "operation": "enqueue", "timestamp": when, "content": 'Another Claude session sent a message:\n<cross-session-message from="x">hello</cross-session-message>'}) + "\n")
        (folder / "state" / "t5e" / "signal").write_text(f"fake-session now {tr5e}\n", encoding="utf-8")
        try:
            code2 = popen2.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen2.kill()
            code2 = -1
        typed = [line for line in fake_log("t5e") if line.startswith("typed")]
        check(
            "--owner-quiet: a message the operator queued mid-turn holds the clear; a peer's queued relay does not",
            code == 0 and held_queued and code2 == 0 and typed == ["typed /clear", f"typed {opening}"] and "held:" not in driver_log("t5e"),
            f"exit {code}/{code2}, held on the queued word={held_queued}, typed {[line[:30] for line in typed]}",
        )

        # 5f. a message the session queued for itself is not the operator's word: cleared at once on their old question
        popen = driver("t5f", "--min-run", "0", "--max-cycles", "1", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5f = transcript("t5f", (-120.0, "an old question"))
        with tr5f.open("a", encoding="utf-8") as fh:
            for text in ("<task-notification>\n<task-id>b1</task-id>\n<output>timer done</output>\n</task-notification>", '<agent-message from="a1"> [Subagent hand-back] done', '[Cross-session idle notice] "demo-71" is idle'):
                when = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
                fh.write(json.dumps({"type": "queue-operation", "operation": "enqueue", "timestamp": when, "content": text}) + "\n")
        (folder / "state" / "t5f" / "signal").write_text(f"fake-session now {tr5f}\n", encoding="utf-8")
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t5f") if line.startswith("typed")]
        check(
            "--owner-quiet: a task notification, a hand-back and an idle notice the session queued are not the operator's word; cleared at once",
            code == 0 and typed == ["typed /clear", f"typed {opening}"] and "held:" not in driver_log("t5f"),
            f"exit {code}, typed {[line[:30] for line in typed]}",
        )

        # 5g. the operator's word just typed asks for the clear: no hold, cleared at once
        popen = driver("t5g", "--min-run", "0", "--max-cycles", "1", "--owner-quiet", "3", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        tr5g = transcript("t5g", (-120.0, "an old question"), (-0.5, "Run the clear process now for this companion"))
        (folder / "state" / "t5g" / "signal").write_text(f"fake-session now {tr5g}\n", encoding="utf-8")
        try:
            code = popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
            code = -1
        typed = [line for line in fake_log("t5g") if line.startswith("typed")]
        check(
            "--owner-quiet: the operator's word 0.5 s old asks for the clear: no hold, cleared at once",
            code == 0 and typed == ["typed /clear", f"typed {opening}"] and "asks for the clear ('clear'" in driver_log("t5g") and "held:" not in driver_log("t5g"),
            f"exit {code}, typed {[line[:30] for line in typed]}",
        )

        # 3. the session's exit relaunches it (the fake quits after the clear and the words)
        proc = driver("t3", "--min-run", "0", "--max-cycles", "2", env={"FAKE_EXIT_AFTER": "2"})
        launches = sum(1 for line in fake_log("t3") if line.startswith("argv"))
        check(
            "the session exits: relaunched, the cycles go on",
            proc.returncode == 0 and launches >= 2 and "launch 2" in driver_log("t3"),
            f"exit {proc.returncode}, launches {launches}",
        )

        # 4. one name, one driver
        popen = driver("t4", env={"FAKE_NO_CERTIFY": "1"}, wait=False)
        time.sleep(1.0)
        second = driver("t4", env={"FAKE_NO_CERTIFY": "1"})
        (folder / "state" / "t4" / "STOP").touch()
        try:
            popen.wait(timeout=10)
        except subprocess.TimeoutExpired:
            popen.kill()
        check(
            "a second driver on the same name is refused",
            second.returncode == 2 and "lock held" in second.stderr,
            f"exit {second.returncode}: {second.stderr.strip().splitlines()[-1][:70] if second.stderr.strip() else 'no message'}",
        )

    held = sum(1 for _, ok, _ in rows if ok)
    for name, ok, detail in rows:
        print(f"{'HELD' if ok else 'FAIL'}  {name:<70} {detail}")
    print(f"session_driver self-test: {held} of {len(rows)} held")
    return 0 if held == len(rows) else 1


def parse(argv: list[str]) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", help="the session's name (its Remote Control name), and the driver's state folder")
    parser.add_argument("--words", help='the opening words, e.g. "start demo lane B"')
    parser.add_argument("--cwd", default=os.getcwd(), help="where the session runs (default: here)")
    parser.add_argument("--model", default=None, help="passed to claude --model")
    parser.add_argument("--claude", default="claude", help="the claude executable")
    parser.add_argument("--state-dir", default=str(DEFAULT_STATE), help=f"lock, signal, STOP and log live under <state-dir>/<name> (default {DEFAULT_STATE})")
    parser.add_argument("--min-run", type=int, default=120, help="a completion sentence sooner than this many seconds after an open is left alone (default 120)")
    parser.add_argument("--owner-quiet", type=int, default=300, help="a completion sentence while the operator typed into the session less than this many seconds ago is held until they have been quiet that long; a word they type meanwhile drops it, and their word that asks for the clear (clear, wrap, safe, stop) holds nothing (default 300; 0 turns the hold off)")
    parser.add_argument("--handoff", default=None, help="a folder: a completion sentence with no file under it changed since the open is left alone, nothing was handed off (default: no such check)")
    parser.add_argument("--max-cycles", type=int, default=0, help="end after this many clears (default 0, no cap)")
    parser.add_argument("--relaunch-wait", type=float, default=10.0, help="seconds before relaunching an exited session (default 10)")
    parser.add_argument("--no-relaunch", action="store_true", help="end the driver when the session exits")
    parser.add_argument("--stop-grace", type=float, default=900.0, help="seconds a STOP waits for the completion sentence before ending the session anyway (default 900)")
    parser.add_argument("--no-note", action="store_true", help="open with the bare words, without the completion instruction")
    parser.add_argument("--context", type=int, default=None, help="the Stop hook's clear line for this session, in tokens of context (SAFE_BOUNDARY_CONTEXT); unset, a lane keeps the hook's 300000 and --companion gets 450000, half again (the companion chats and reads, and does no main work); a value set in the shell is not passed on")
    parser.add_argument("--companion", action="store_true", help="the operator's companion: opens with the companion instruction (take no job, wait for the operator, give the completion sentence at the operator's word or the hook's line) and tells the hooks the role")
    parser.add_argument("--no-remote-control", action="store_true", help="launch claude --name <name> instead of claude --remote-control <name>: the session is not in the Claude app, so run the driver in a terminal (or tmux) to see it")
    parser.add_argument("--keep-api-key", action="store_true", help="pass ANTHROPIC_API_KEY on to the session, which then bills the API; by default it is removed, so the session runs on the subscription login")
    parser.add_argument("--poll", type=float, default=0.5, help="seconds between looks at the signal and STOP files (default 0.5)")
    parser.add_argument("--tempo", type=float, default=1.0, help="scale on the typing beats (default 1.0; the self-test runs at 0.05)")
    parser.add_argument("--screen-log", default=None, help="append the session's raw screen output to this file (for reading what the operator would have seen)")
    parser.add_argument("--verbose", action="store_true", help="DEBUG lines too")
    parser.add_argument("--self-test", action="store_true", help="run the planted faults against a fake claude; no tokens")
    args = parser.parse_args(argv)
    if args.context is None:
        args.context = COMPANION_CONTEXT if args.companion else 0
    if not args.self_test and not (args.name and args.words):
        parser.error("--name and --words are required (or --self-test)")
    return args


def main(argv: list[str]) -> int:
    """Entry point: the self-test, or one driver."""
    args = parse(argv)
    if args.self_test:
        return self_test()
    state = Path(args.state_dir).expanduser() / args.name
    state.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(state / "driver.log", encoding="utf-8")]
    if not sys.stdout.isatty():
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
    )
    return Driver(args).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Control words: pause, resume, wrap, stop, kill kill, away, back, typed alone into a session.

Purpose: the lane protocol (see the README) gives the operator levers over a
running session from where they already type into it: Remote Control, or
the driver's terminal. A control word is the whole message, nothing else,
case and surrounding space ignored; `kill kill` is doubled so it cannot be
typed by mistake. This hook reads two Claude Code events: when a prompt is
submitted it recognizes the word and acts on files, letting the prompt
through with a note or blocking it with a reason the operator sees; before
every tool call it refuses the call while the session is paused. Any other
prompt and any unpaused tool call pass untouched, at no cost.

The words:
  pause      -> PAUSE written; the prompt blocked (no tokens); every tool
                refused until resume, so the session says it is paused and
                goes idle
  resume     -> PAUSE removed; the word goes through with "continue where
                you stopped" attached
  wrap       -> goes through with the wrap-up instruction attached: the
                hand-off file as it stands, then the exact completion
                sentence; the driver re-opens the session as usual
  stop       -> STOP written for the driver (end at this completion
                sentence, no re-open); goes through with the wrap-up
                instruction
  kill kill  -> KILL written for the driver (end the session now); blocked
                (no tokens). Without a driver, stop and kill kill block with
                the reason that nothing outside can end the session: /exit
  away 10h   -> AWAY written in the shared state directory with the
                window's end, so every session on the machine sees it; the
                word goes through with the question round attached (the
                questions foreseen, the count of jobs ready to send). While
                the window runs, AskUserQuestion is refused with the
                reason: hold the question in HELD.md with a
                recommendation, send what the plan already decides, never
                guess an answer, say "work is out" when no ready job
                remains. Minutes work too: away 90m
  back       -> the window ends now: AWAY stays with its end set to this
                moment; the word goes through with "ask the held
                questions, four at a time". A window that ended, by back
                or by running out, puts the same note on the next prompt
                of every other session, once each (the file records who
                was told); a new away word starts the file afresh. The
                first version removed the file at the first prompt in any
                session, so a lane's prompt could take the integrator's
                note (2026-10-20: one AskUserQuestion then held the
                integrator's turn and both lanes idle for 7 h 46 min)

The companion: the session the operator types into beside the lanes, which
takes no job and waits for the operator. The driver marks it with
SESSION_DRIVER_ROLE=companion. It acts only on the operator's own message,
so the operator is present whenever it runs: the away window never refuses
its AskUserQuestion, and the ended note never goes to it. An away or back
word typed into it sets or ends the window for every session on the
machine, with the companion's own note attached (no question round here, no
held questions; the integrator's come when the word reaches it too).

The control folder: SESSION_DRIVER_STATE when the driver set it (its
<state>/<name> folder, where the driver reads STOP and KILL), else
<default state>/by-session/<session_id>, so pause and resume work on a
session the operator started by hand. The away window lives one level up,
in the shared state directory of every driver and hand-started session on
the machine (the parent of SESSION_DRIVER_STATE, else the default state),
so one word typed into the integrator holds every session.

Invariants:
  - never acts on a sentence: the whole prompt, trimmed and lowercased,
    must equal the word
  - any fault lets the prompt or the tool through
  - Python 3.9 or newer, stdlib only; writes only PAUSE, STOP and KILL in the control folder,
    and AWAY in the shared state directory
  - `--self-test` runs every word and both events under a temp folder

Call: python3 tools/control_words_hook.py          (UserPromptSubmit and PreToolUse hook)
      python3 tools/control_words_hook.py --self-test
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PHRASE = "It's safe to clear."
DEFAULT_STATE = (
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    / "session_driver"
)
WRAP = (
    "Operator's control word: stop here. Write the hand-off as the work stands, "
    "nothing more; send its message if an integrator is live; then end your turn "
    f'with the exact words "{PHRASE}" alone on your last line.'
)
PAUSED = (
    "Paused by the operator: every tool is refused until the word 'resume'. "
    "Say in one line that you are paused and end your turn."
)
AWAY_WORD = re.compile(r"^away\s+(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes)$")
AWAY_SET = (
    "Operator's control word: away until {until}. Before the operator leaves, in one "
    "message: every question you foresee for this window with your recommendation on "
    "each, and how many jobs the plan already decides (ready to send without the "
    "operator). The operator answers what they want, then leaves. Until {until} "
    "AskUserQuestion is refused: a new question goes to HELD.md beside the integrator's "
    "HANDOFF-NEXT.md (the question, your recommendation, the job it holds); jobs the plan "
    "already decides are written and sent; a job that needs the operator's answer waits, "
    'never guessed; when no ready job remains, say "work is out: N jobs held on M '
    "questions\" and end the turn. The word 'back' ends the window early."
)
HELD = (
    "Operator away until {until}: AskUserQuestion is refused. Write the question to "
    "HELD.md beside the integrator's HANDOFF-NEXT.md (the question, your "
    "recommendation, the job it holds). Write and send every job the plan already "
    "decides; a job that needs the operator's answer waits, never guessed. When no "
    'ready job remains, say "work is out: N jobs held on M questions" and end your turn.'
)
BACK = (
    "Operator's control word: back. The away window is over: ask the questions in "
    "HELD.md now, four at a time, recommended default first, before anything else; "
    "then continue."
)
ENDED = (
    "The away window ended at {until}. If HELD.md beside the integrator's "
    "HANDOFF-NEXT.md holds questions for the operator, ask them now, four at a time, "
    "recommended default first, before anything else."
)
AWAY_SET_COMPANION = (
    "Operator's control word: away until {until}, set for every session on this "
    "machine. This companion takes no jobs and holds no queue, so there is no question "
    "round here: say in one line that the window is set, and keep waiting for the "
    "operator. The integrator's question round (its questions foreseen, the jobs it can "
    "send) comes when the word is typed into the integrator too."
)
BACK_COMPANION = (
    "Operator's control word: back. The away window is over for every session on this "
    "machine; the integrator asks its held questions at its next message. This companion "
    "held none: say so in one line and keep waiting for the operator."
)
NO_WINDOW = "Operator's control word: back. No away window runs; nothing changes."



def companion() -> bool:
    """Return True when the driver marked this session as the operator's companion."""
    return os.environ.get("SESSION_DRIVER_ROLE") == "companion"


def control_folder(event: dict) -> Path:
    """Return the folder the levers live in: the driver's, or one per session."""
    named = os.environ.get("SESSION_DRIVER_STATE")
    if named:
        return Path(named)
    return DEFAULT_STATE / "by-session" / str(event.get("session_id") or "unknown")


def driven() -> bool:
    """Return True when a driver owns this session and reads STOP and KILL."""
    return bool(os.environ.get("SESSION_DRIVER_STATE"))


def away_root() -> Path:
    """Return the shared state directory of every session on the machine: the
    parent of the driver's folder, else the default state. AWAY lives here."""
    named = os.environ.get("SESSION_DRIVER_STATE")
    return Path(named).parent if named else DEFAULT_STATE


def clock(when: dt.datetime) -> str:
    """Return the operator's wall-clock form of a time: local date, hours and minutes."""
    return when.astimezone().strftime("%Y-%m-%d %H:%M")


def away_until(root: Path) -> dt.datetime | None:
    """Return the window's end while an away window runs; None with no window,
    a window that ran out, or an unreadable file (a fault never holds a session)."""
    try:
        until = dt.datetime.fromisoformat(json.loads((root / "AWAY").read_text(encoding="utf-8"))["until"])
    except Exception:  # noqa: BLE001 - no file, or not ours
        return None
    return until if until > dt.datetime.now().astimezone() else None


def away_ended(root: Path, session_id: str) -> str:
    """Return the end of a window that ended, the first time this session's prompt
    meets it; '' with no window, a running one, or a session already told. The
    file stays, marked per session, so every session gets its note once; a file
    that is not ours is removed."""
    path = root / "AWAY"
    if not path.exists() or away_until(root):
        return ""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        until = dt.datetime.fromisoformat(state["until"])
    except Exception:  # noqa: BLE001 - a file that is not ours is removed
        path.unlink(missing_ok=True)
        return ""
    told = list(state.get("told") or [])
    if session_id in told:
        return ""
    state["told"] = told + [session_id]
    path.write_text(json.dumps(state) + "\n", encoding="utf-8")
    return clock(until)


def end_window(root: Path, session_id: str) -> None:
    """End the running window now: its end becomes this moment and the file stays,
    so every other session's next prompt carries the ended note once; the session
    that typed the word is marked told."""
    path = root / "AWAY"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            state = {}
    except Exception:  # noqa: BLE001 - no file, or not ours
        state = {}
    now = dt.datetime.now().astimezone()
    state.update({"until": now.isoformat(), "ended_by": session_id, "told": [session_id]})
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state) + "\n", encoding="utf-8")


def away_hours(word: str) -> float:
    """Return the window's length in hours from an away word; 0 for any other."""
    hit = AWAY_WORD.match(word)
    if not hit:
        return 0.0
    number = float(hit.group(1))
    return number / 60 if hit.group(2).startswith("m") else number


def word_of(prompt: str) -> str:
    """Return the control word the whole prompt is, or '' for any other text."""
    text = " ".join(prompt.strip().lower().split())
    if text in ("pause", "resume", "wrap", "stop", "kill kill", "back") or away_hours(text) > 0:
        return text
    return ""


def note(text: str) -> dict:
    """Return the UserPromptSubmit answer that lets the prompt through with text attached."""
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}


def on_prompt(event: dict) -> dict:
    """Decide the UserPromptSubmit event: act on the word, say what happened."""
    word = word_of(str(event.get("prompt") or ""))
    root = away_root()
    session_id = str(event.get("session_id") or "unknown")
    if not word:
        if companion():
            return {}
        ended = away_ended(root, session_id)
        return note(ENDED.format(until=ended)) if ended else {}
    if away_hours(word) > 0:
        until = dt.datetime.now().astimezone() + dt.timedelta(hours=away_hours(word))
        root.mkdir(parents=True, exist_ok=True)
        (root / "AWAY").write_text(json.dumps({"until": until.isoformat(), "set": dt.datetime.now().astimezone().isoformat(), "by": session_id}) + "\n", encoding="utf-8")
        return note((AWAY_SET_COMPANION if companion() else AWAY_SET).format(until=clock(until)))
    if word == "back":
        if away_until(root) is None:
            return note(NO_WINDOW)
        end_window(root, session_id)
        return note(BACK_COMPANION if companion() else BACK)
    folder = control_folder(event)
    folder.mkdir(parents=True, exist_ok=True)
    if word == "pause":
        (folder / "PAUSE").write_text("paused by the operator\n", encoding="utf-8")
        return {"decision": "block", "reason": "Paused: every tool call is refused until you type 'resume' alone. The session sits idle at no cost."}
    if word == "resume":
        (folder / "PAUSE").unlink(missing_ok=True)
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "Operator's control word: resume. The pause is lifted; continue where you stopped."}}
    if word == "wrap":
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": WRAP}}
    if word == "stop":
        if not driven():
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": WRAP + " No driver owns this session, so after that line the operator ends it with /exit."}}
        (folder / "STOP").write_text("stop by the operator's word\n", encoding="utf-8")
        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": WRAP + " The driver ends the session at that line and does not re-open it."}}
    if not driven():
        return {"decision": "block", "reason": "kill kill: no driver owns this session, so nothing outside it can end it. Type /exit in its terminal."}
    (folder / "KILL").write_text("kill kill by the operator's word\n", encoding="utf-8")
    return {"decision": "block", "reason": "kill kill: the driver ends this session now."}


def on_tool(event: dict) -> dict:
    """Decide the PreToolUse event: refuse every tool while PAUSE exists, and
    AskUserQuestion while an away window runs, except in the companion (the
    operator is present whenever it runs)."""
    if (control_folder(event) / "PAUSE").exists():
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": PAUSED}}
    if event.get("tool_name") == "AskUserQuestion" and not companion():
        until = away_until(away_root())
        if until:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": HELD.format(until=clock(until))}}
    return {}


def run_hook() -> int:
    """Read one event from stdin and print the answer, if any; any fault is silence."""
    try:
        event = json.load(sys.stdin)
        if isinstance(event, dict):
            name = event.get("hook_event_name")
            out = on_prompt(event) if name == "UserPromptSubmit" else on_tool(event) if name == "PreToolUse" else {}
            if out:
                print(json.dumps(out), flush=True)
    except Exception:  # noqa: BLE001 - the hook never stands between the operator and the session
        pass
    return 0


def hook_env(folder: Path, state: Path | None, role: str) -> dict[str, str]:
    """Return a test run's environment: this machine's, less the marks a session's
    hook reads, with its state and home under the temp folder."""
    marks = ("SESSION_DRIVER_STATE", "XDG_STATE_HOME", "SESSION_DRIVER_ROLE")
    env = {k: v for k, v in os.environ.items() if k not in marks}
    env["XDG_STATE_HOME"] = str(folder / "xdg")
    env["HOME"] = str(folder / "home")
    if state:
        env["SESSION_DRIVER_STATE"] = str(state)
    if role:
        env["SESSION_DRIVER_ROLE"] = role
    return env


def self_test() -> int:
    """Run every word and both events against a temp control folder; 0 when all hold."""
    rows: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        def run(event: dict, driven_state: Path | None, role: str = "") -> dict:
            env = hook_env(folder, driven_state, role)
            proc = subprocess.run([sys.executable, "-I", __file__], input=json.dumps(event), capture_output=True, text=True, env=env, check=False)
            return json.loads(proc.stdout) if proc.stdout.strip() else {}

        def prompt(text: str, session: str = "s1") -> dict:
            return {"hook_event_name": "UserPromptSubmit", "session_id": session, "prompt": text}

        def tool(name: str = "Bash") -> dict:
            return {"hook_event_name": "PreToolUse", "session_id": "s1", "tool_name": name, "tool_input": {}}

        def window() -> dict:
            return json.loads(away.read_text(encoding="utf-8"))

        def ended_now() -> bool:
            return dt.datetime.fromisoformat(window()["until"]) <= dt.datetime.now().astimezone()

        def check(name: str, held: bool, detail: str) -> None:
            rows.append((name, held, detail))

        lane = folder / "lane-b"
        lane.mkdir()
        out = run(prompt("Please pause the build and read the job."), lane)
        check("a sentence holding a word: silent", out == {}, json.dumps(out))
        out = run(prompt("  Pause \n"), lane)
        check("pause: PAUSE written, the prompt blocked", out.get("decision") == "block" and (lane / "PAUSE").exists(), json.dumps(out)[:70])
        out = run(tool(), lane)
        check("paused: a tool is refused with the reason", out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny", json.dumps(out)[:70])
        out = run(prompt("resume"), lane)
        check("resume: PAUSE removed, the word goes through with a note", not (lane / "PAUSE").exists() and "continue" in out.get("hookSpecificOutput", {}).get("additionalContext", ""), json.dumps(out)[:70])
        out = run(tool(), lane)
        check("resumed: a tool passes", out == {}, json.dumps(out))
        out = run(prompt("wrap"), lane)
        check("wrap: the wrap-up instruction attached, nothing written", PHRASE in out.get("hookSpecificOutput", {}).get("additionalContext", "") and not (lane / "STOP").exists(), json.dumps(out)[:70])
        out = run(prompt("stop"), lane)
        check("stop with a driver: STOP written, the instruction attached", (lane / "STOP").exists() and PHRASE in out.get("hookSpecificOutput", {}).get("additionalContext", ""), json.dumps(out)[:70])
        out = run(prompt("kill"), lane)
        check("a single kill: silent", out == {} and not (lane / "KILL").exists(), json.dumps(out))
        out = run(prompt("kill kill"), lane)
        check("kill kill with a driver: KILL written, the prompt blocked", (lane / "KILL").exists() and out.get("decision") == "block", json.dumps(out)[:70])
        out = run(prompt("pause"), None)
        by_session = folder / "xdg" / "session_driver" / "by-session" / "s1" / "PAUSE"
        check("no driver: pause still works, per session", out.get("decision") == "block" and by_session.exists(), str(by_session.exists()))
        out = run(prompt("kill kill"), None)
        check("no driver: kill kill blocked with the /exit reason", out.get("decision") == "block" and "/exit" in out.get("reason", ""), out.get("reason", "")[:70])
        out = run({"hook_event_name": "Stop", "session_id": "s1"}, lane)
        check("another event: silent", out == {}, json.dumps(out))
        away = folder / "AWAY"
        out = run(prompt("away"), lane)
        check("a bare away: silent, nothing written", out == {} and not away.exists(), json.dumps(out))
        out = run(prompt("Away 10h"), lane)
        text = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("away 10h: AWAY written in the state root, the last call attached", away.exists() and "until" in text and "HELD.md" in text, text[:70])
        out = run(tool("AskUserQuestion"), lane)
        check("away: AskUserQuestion refused with the held reason", out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny" and "HELD.md" in out["hookSpecificOutput"].get("permissionDecisionReason", ""), json.dumps(out)[:70])
        out = run(tool(), lane)
        check("away: any other tool passes", out == {}, json.dumps(out))
        out = run(prompt("read the job"), lane)
        check("away: an ordinary prompt passes untouched", out == {}, json.dumps(out))
        out = run(prompt("back"), lane)
        check("back: the window ends now, the file stays with this session marked told, the held questions asked for", away.exists() and ended_now() and window().get("told") == ["s1"] and "HELD.md" in out.get("hookSpecificOutput", {}).get("additionalContext", ""), json.dumps(out)[:70])
        out = run(prompt("back"), lane)
        check("back with no window running: a note, nothing else", "No away window" in out.get("hookSpecificOutput", {}).get("additionalContext", ""), json.dumps(out)[:70])
        out = run(prompt("read the job"), lane)
        check("after its own back: this session's next prompt is silent", out == {}, json.dumps(out))
        out = run(prompt("start fake integrator", "s2"), lane)
        check("after back: another session's next prompt carries the ended note once", "ended" in out.get("hookSpecificOutput", {}).get("additionalContext", "") and window().get("told") == ["s1", "s2"], json.dumps(out)[:70])
        out = run(prompt("read the job", "s2"), lane)
        check("the same session again: silent", out == {}, json.dumps(out))
        out = run(prompt("away 90m"), lane)
        until = dt.datetime.fromisoformat(window()["until"])
        left = (until - dt.datetime.now().astimezone()).total_seconds()
        check("away 90m: the end is 90 minutes out, the file fresh", 5300 < left <= 5400 and "told" not in window(), f"{left:.0f} s")
        past = (dt.datetime.now().astimezone() - dt.timedelta(minutes=1)).isoformat()
        away.write_text(json.dumps({"until": past}) + "\n", encoding="utf-8")
        out = run(tool("AskUserQuestion"), lane)
        check("a window that ran out: AskUserQuestion passes", out == {}, json.dumps(out))
        out = run(prompt("how did the night go?"), lane)
        check("a window that ran out: the next prompt carries the ended note, the file stays", away.exists() and "ended" in out.get("hookSpecificOutput", {}).get("additionalContext", ""), json.dumps(out)[:70])
        away.write_text("not json\n", encoding="utf-8")
        out = run(tool("AskUserQuestion"), lane)
        check("a garbage AWAY file: never holds a session", out == {}, json.dumps(out))
        out = run(prompt("read the job"), lane)
        check("a garbage AWAY file: removed at the next prompt, silently", out == {} and not away.exists(), json.dumps(out))
        out = run(prompt("Away 10h"), lane, role="companion")
        text = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("the companion types away 10h: AWAY written for every session, the companion's note", away.exists() and "no question round here" in text, text[:70])
        out = run(tool("AskUserQuestion"), lane, role="companion")
        check("the companion: AskUserQuestion passes while the window runs", out == {}, json.dumps(out))
        out = run(tool("AskUserQuestion"), lane)
        check("a lane under the companion's window: AskUserQuestion refused", out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny", json.dumps(out)[:70])
        out = run(prompt("back"), lane, role="companion")
        text = out.get("hookSpecificOutput", {}).get("additionalContext", "")
        check("the companion types back: the window ends for every session, the companion's note", ended_now() and "held none" in text, text[:70])
        out = run(prompt("start fake lane A", "s3"), lane)
        check("a lane's prompt after the companion's back: the ended note", "ended" in out.get("hookSpecificOutput", {}).get("additionalContext", ""), json.dumps(out)[:70])
        out = run(prompt("file an issue", "s4"), lane, role="companion")
        check("the companion's prompt after an ended window: silent, the file untouched", out == {} and "s4" not in window().get("told", []), json.dumps(out))
        away.unlink()
        out = run(prompt("away 2h"), None)
        by_hand = folder / "xdg" / "session_driver" / "AWAY"
        check("no driver: away is written to the default state root", by_hand.exists(), str(by_hand.exists()))
        by_hand.unlink()
    held = sum(1 for _, ok, _ in rows if ok)
    for name, ok, detail in rows:
        print(f"{'HELD' if ok else 'FAIL'}  {name:<96} {detail}")
    print(f"control_words_hook self-test: {held} of {len(rows)} held")
    return 0 if held == len(rows) else 1


def main(argv: list[str]) -> int:
    """Entry point: the self-test, or one hook event from stdin."""
    if "--self-test" in argv:
        return self_test()
    return run_hook()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

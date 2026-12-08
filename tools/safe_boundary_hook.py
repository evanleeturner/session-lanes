#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The clear point as a Stop hook: a session past the line wraps itself up.

Purpose: in the lane protocol (see the README) a session runs its own
wrap-up at the clear point, unasked. A session judges the task boundary
itself (a hand-off sent, a merge pushed); this hook holds the token
threshold, which no session judges well from inside. When the context at
the last request is past the line, or the session sum (the cumulative
token count) is past the job's token cap, the stop is refused once and
Claude is told to run the wrap-up now and end with the exact completion
sentence, or with what blocks. The session sum is kept here and, when
SAFE_BOUNDARY_METER_STEP is set, shown to the operator at every whole step
of it as a systemMessage, which reaches the terminal and never the model.
Off by default: Remote Control paints every systemMessage red, and one 25M
session crossed the old 1M step 25 times.

Flow:
  1. read the Stop event from stdin; any other event, or any failure to
     read it, lets the stop through
  2. sum the transcript: one usage per unique response id; a response's
     context = input + cache read + cache creation tokens; the session
     sum is the sum of those contexts
  3. the meter: when the sum crosses a whole SAFE_BOUNDARY_METER_STEP,
     print a systemMessage for the operator; the default step 0 prints none
  4. the line: context at or past SAFE_BOUNDARY_CONTEXT, or the sum at or
     past SAFE_BOUNDARY_SUM when set; the completion sentence not alone on
     the last line of the turn's last message (a quote never counts); not
     already a continuation; and not refused within the last
     SAFE_BOUNDARY_RENAG tokens of context growth -> refuse the stop with
     the reason and the numbers
  5. the signal: when SAFE_BOUNDARY_CERTIFIED_FILE names a path and the
     turn's last message carries the sentence, write the session id, the
     time and the transcript path there; `session_driver.py` watches that
     file and types the clear, held until the operator has been quiet 5
     minutes by the transcript's last human turn (its --owner-quiet).
     Written before the transcript is read, so it works when transcript
     saving is off (measured 2026-10-19: a session with an inherited child
     marker saved none, and the hook had gone quiet)
  6. the paraphrased claim: a sentence anywhere in the message that claims
     the session is clear in other words ("this session can be cleared",
     "ready for clearing", "safe to clear" paraphrased) is refused once
     with the exact words asked; never a continuation. The driver reads
     only the exact words, and sessions paraphrase them under a
     plain-words output style (measured 2026-10-19, lane B). The whole
     message is read since 2026-10-24: the first version read the last 3
     lines, and lane A's claim sat in its first paragraph and its last
     bullet, "This session can be cleared", outside both the window and
     the old pattern (2026-10-20, idle 50 minutes with a job waiting). A
     negated line ("not ready to clear yet") is no such claim: the first
     version refused lane A twice on negations while it waited for a job,
     two turns wasted (2026-10-19 and 2026-10-20). Nor is a sentence that
     mentions the rule (rule, phrase, words, says, means, driver, hook,
     exact, a quote): sessions quote it back when they explain a wait
  7. the audit, as a SessionEnd hook: every session end whose session
     never gave the sentence is one line in the audit log, with the reason
     Claude Code gives (clear, resume, logout, prompt_input_exit, other),
     the driver's name when one owns the session, and the tree as it
     stands (tracked changes, commits not pushed; untracked files are a
     lane's records and do not count). The sentence is remembered in the
     session's state file at step 5, before the transcript is read, so the
     audit holds with transcript saving off. SessionEnd discards every
     hook message and allows 1.5 s by default, so the line goes to a file
     the operator reads (SAFE_BOUNDARY_AUDIT, else uncertified_ends.log in
     the shared state directory, beside the away window's file) and the
     wiring sets its own timeout

Invariants:
  - never refuses a stop on its own fault: every exception lets it through
  - the audit never blocks an end: SessionEnd has no decision, each git
    call is capped at 3 s, and "unknown" is written where a number could
    not be read
  - stdout carries the protocol alone; a DEBUG trail goes to the file
    SAFE_BOUNDARY_LOG names, or nowhere
  - Python 3.9 or newer, stdlib only; one small JSON state file per session under the temp
    folder (or SAFE_BOUNDARY_STATE_DIR) remembers the meter mark and the
    last refusal across stops
  - `--self-test` builds its own transcripts under a temp folder and
    touches nothing else

Call: python3 tools/safe_boundary_hook.py             (as a Stop hook)
      python3 tools/safe_boundary_hook.py             (as a SessionEnd hook)
      python3 tools/safe_boundary_hook.py --self-test
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PHRASE = "It's safe to clear."
AUDIT_NAME = "uncertified_ends.log"
DEFAULT_STATE = (
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    / "session_driver"
)
GIT_WAIT = 3  # seconds per git call in the audit; the end is never held longer


NEAR_MISS = re.compile(
    r"\b(safe|ready|ok|okay|fine|good|free|clear)\s+to\s+(be\s+)?clear(ed)?\b"
    r"|\b(can|may|could|should)\s+(now\s+|all\s+)?be\s+cleared\b"
    r"|\bthis\s+(session|lane|integrator|companion)\s+(clears|is\s+clear)\b"
    r"|\bready\s+for\s+(a\s+|the\s+)?clear(ing)?\b",
    re.IGNORECASE,
)
# A sentence that talks about the rule rather than claiming the session is clear.
MENTION = re.compile(
    r"\b(rule|phrase|words?|sentence|says?|said|saying|means?|meant|driver|hook"
    r"|exact(ly)?|quote[sd]?|asks?|asked)\b|[\"\u201c\u201d`]",
    re.IGNORECASE,
)
NEGATION = re.compile(r"\b(not|never|no|nor|cannot|isn'?t|aren'?t|wasn'?t|won'?t|can'?t|don'?t|doesn'?t|nowhere\s+near)\b", re.IGNORECASE)


def paraphrased(message: str) -> bool:
    """Return True when any sentence of the message claims the session is clear
    in other words. A hit with a negation earlier in its own sentence ("not
    ready to clear yet") does not count, since the session says the opposite;
    nor does a hit in a sentence that mentions the rule rather than claims it
    ("the hook asks for the exact words when a session says it is ready to
    clear"), since sessions quote the rule back when they explain a wait."""
    for hit in NEAR_MISS.finditer(message):
        before = re.split(r"[.!?\n]", message[: hit.start()])[-1]
        after = re.split(r"[.!?\n]", message[hit.end():])[0]
        if NEGATION.search(before) or MENTION.search(before + " " + after):
            continue
        return True
    return False


def near_miss(event: dict) -> str | None:
    """Return the refusal reason when the turn's last message paraphrases the
    certify phrase as a claim without saying it; None when certified, clean, or
    a continuation. The whole message is read: the first version read the last
    3 lines, and lane A's claim sat in its first paragraph and its last bullet
    (2026-10-20, idle 50 minutes with a job waiting)."""
    if certified(event) or event.get("stop_hook_active"):
        return None
    if not paraphrased(event.get("last_assistant_message") or ""):
        return None
    phrase = os.environ.get("SAFE_BOUNDARY_PHRASE") or PHRASE
    return (
        "Your closing line says the session is ready to clear, but the driver reads "
        f'only the exact words "{phrase}", alone on your last line. If the hand-off is '
        "written and sent, end with that line now; otherwise say what blocks and what would clear it."
    )


def certified(event: dict) -> bool:
    """Return True when the certify phrase is the whole last line of the turn's
    last message: a quote or a mention of it elsewhere never certifies
    (2026-10-19: one false clear on a quoted phrase)."""
    phrase = os.environ.get("SAFE_BOUNDARY_PHRASE") or PHRASE
    lines = [l for l in (event.get("last_assistant_message") or "").splitlines() if l.strip()]
    if not lines:
        return False
    return lines[-1].strip().strip("*_` ") == phrase


DEFAULTS = {
    "CONTEXT": 300_000,  # context at the last request; the builders' stop
    "SUM": 0,  # session sum, the job's hard stop; 0 = no line
    "METER_STEP": 0,  # a meter line at every whole step of the sum; 0 = none
    "RENAG": 100_000,  # refuse again only after this much more context
}


def knob(name: str) -> int:
    """Return SAFE_BOUNDARY_<name> from the environment as an int, else its default."""
    raw = os.environ.get(f"SAFE_BOUNDARY_{name}")
    if raw is None or not raw.strip():
        return DEFAULTS[name]
    return int(raw)


def debug(text: str) -> None:
    """Append one line to the file SAFE_BOUNDARY_LOG names; silent when unset."""
    target = os.environ.get("SAFE_BOUNDARY_LOG")
    if target:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


@dataclasses.dataclass(frozen=True)
class Meter:
    """What the transcript says: the last response's context, the sum, the count."""

    last_context: int
    session_sum: int
    responses: int


def read_meter(transcript: Path) -> Meter:
    """Sum the transcript's assistant usages, one per unique response id."""
    seen: set[str] = set()
    last = total = 0
    with transcript.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") != "assistant":
                continue
            message = entry.get("message") or {}
            usage = message.get("usage") or {}
            if not usage:
                continue
            key = message.get("id") or entry.get("requestId") or entry.get("uuid")
            key = str(key or n)
            if key in seen:
                continue
            seen.add(key)
            last = (
                (usage.get("input_tokens") or 0)
                + (usage.get("cache_read_input_tokens") or 0)
                + (usage.get("cache_creation_input_tokens") or 0)
            )
            total += last
    return Meter(last, total, len(seen))


def state_path(session_id: str) -> Path:
    """Return this session's state file, creating its folder."""
    folder = os.environ.get("SAFE_BOUNDARY_STATE_DIR")
    base = Path(folder) if folder else Path(tempfile.gettempdir()) / "safe_boundary"
    base.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in session_id)
    return base / f"{safe or 'unknown'}.json"


def load_state(path: Path) -> dict:
    """Return the saved state, or a fresh one when the file is absent or broken."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(state, dict):
            return state
    except (OSError, ValueError):
        pass
    return {"meter_mark": 0, "blocked_at": -1}


def remember_certified(session_id: str) -> None:
    """Record in the session's state file that this session certified, so the
    audit at its end stays silent; the time is kept for the record."""
    path = state_path(session_id)
    state = load_state(path)
    state["certified_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps(state), encoding="utf-8")


def state_root() -> Path:
    """Return the shared state directory of every session on the machine: the
    parent of the driver's folder, else the default state. The audit log lives here, as the
    control words' away file does."""
    named = os.environ.get("SESSION_DRIVER_STATE")
    return Path(named).parent if named else DEFAULT_STATE


def git_out(cwd: str, args: list[str]) -> str:
    """Return a git command's stdout in `cwd`; "no-git" when the folder is not
    a repository, "unknown" when git is absent, fails, or runs past GIT_WAIT.
    Never raises."""
    try:
        proc = subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True,
            text=True,
            timeout=GIT_WAIT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if proc.returncode != 0:
        err = proc.stderr.lower()
        return "no-git" if "not a git repository" in err else "unknown"
    return proc.stdout


def tree_report(cwd: str) -> tuple[str, str]:
    """Return (tracked changes, commits not pushed) for the tree at `cwd`, each
    a count as text or "no-git"/"unknown". Untracked files are not counted:
    a lane's records folder is untracked by rule. A branch with no upstream
    reports "unknown" for the push count."""
    status = git_out(cwd, ["status", "--porcelain", "--untracked-files=no"])
    if status in ("no-git", "unknown"):
        tracked = status
    else:
        tracked = str(len([line for line in status.splitlines() if line.strip()]))
    count = git_out(cwd, ["rev-list", "--count", "@{upstream}..HEAD"])
    unpushed = count if count in ("no-git", "unknown") else (count.strip() or "0")
    return tracked, unpushed


def audit_end(event: dict) -> str | None:
    """Append one line to the audit log when the ending session never
    certified; return the line, or None when the session certified. Writes
    nothing else. The reason is Claude Code's, "unknown" when absent."""
    session_id = str(event.get("session_id") or "unknown")
    state = load_state(state_path(session_id))
    if state.get("certified_at"):
        return None
    cwd = str(event.get("cwd") or os.getcwd())
    tracked, unpushed = tree_report(cwd)
    driver = os.environ.get("SESSION_DRIVER_STATE")
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    line = (
        f"{stamp} uncertified end: session={session_id} "
        f"reason={event.get('reason') or 'unknown'} "
        f"driver={Path(driver).name if driver else 'none'} "
        f"role={os.environ.get('SESSION_DRIVER_ROLE') or 'none'} "
        f"cwd={cwd} tracked_changes={tracked} unpushed={unpushed}"
    )
    target = os.environ.get("SAFE_BOUNDARY_AUDIT")
    audit = Path(target) if target else state_root() / AUDIT_NAME
    audit.parent.mkdir(parents=True, exist_ok=True)
    with audit.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return line


def decide(event: dict, meter: Meter, state: dict) -> dict:
    """Return the hook's JSON output ({} for nothing) and update the state."""
    out: dict = {}
    step = knob("METER_STEP")
    mark = meter.session_sum // step if step > 0 else 0
    if mark > int(state.get("meter_mark", 0)):
        state["meter_mark"] = mark
        out["systemMessage"] = (
            f"Meter: session sum {meter.session_sum / 1e6:.2f}M over "
            f"{meter.responses} requests, context {meter.last_context // 1000}K."
        )
    phrase = os.environ.get("SAFE_BOUNDARY_PHRASE") or PHRASE
    is_certified = certified(event)
    line_context, line_sum = knob("CONTEXT"), knob("SUM")
    why = ""
    if line_context > 0 and meter.last_context >= line_context:
        why = (
            f"the context is {meter.last_context // 1000}K, "
            f"past the {line_context // 1000}K line"
        )
    elif line_sum > 0 and meter.session_sum >= line_sum:
        why = (
            f"the session sum is {meter.session_sum / 1e6:.2f}M, "
            f"past the {line_sum / 1e6:.1f}M hard stop"
        )
    blocked_at = int(state.get("blocked_at", -1))
    due = blocked_at < 0 or meter.last_context >= blocked_at + knob("RENAG")
    if why and not is_certified and not event.get("stop_hook_active") and due:
        state["blocked_at"] = meter.last_context
        out["decision"] = "block"
        out["reason"] = (
            f"Clear boundary: {why} (session sum {meter.session_sum / 1e6:.2f}M over "
            f"{meter.responses} requests). Run the wrap-up now, unasked: the tree "
            "clean, nothing unpushed, the hand-off written where the next session "
            f'reads it; then end with the exact words "{phrase}" alone on your last '
            "line, or say what blocks and what would clear it. The operator clears; you give the words."
        )
    return out


def run_hook() -> int:
    """Read one Stop event from stdin and print the hook's answer, if any."""
    if os.environ.get("SAFE_BOUNDARY_OFF"):
        return 0
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            return 0
        if event.get("hook_event_name") == "SessionEnd":
            line = audit_end(event)
            debug(
                f"end session={event.get('session_id')} reason={event.get('reason')} "
                f"audited={'yes' if line else 'no, certified'}"
            )
            return 0
        if event.get("hook_event_name") != "Stop":
            return 0
        signal_file = os.environ.get("SAFE_BOUNDARY_CERTIFIED_FILE")
        if certified(event):
            remember_certified(str(event.get("session_id") or "unknown"))
            debug("certified: remembered in the session's state file")
        if signal_file and certified(event):
            stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
            Path(signal_file).write_text(
                f"{event.get('session_id')} {stamp} {event.get('transcript_path') or '-'}\n",
                encoding="utf-8",
            )
            debug(f"certified: signal written to {signal_file}")
        reason = near_miss(event)
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}))
            debug(f"near miss refused once: session={event.get('session_id')}")
            return 0
        transcript = Path(str(event.get("transcript_path") or ""))
        if not transcript.is_file():
            debug("no transcript file: the meter and the line are skipped")
            return 0
        meter = read_meter(transcript)
        path = state_path(str(event.get("session_id") or "unknown"))
        state = load_state(path)
        out = decide(event, meter, state)
        path.write_text(json.dumps(state), encoding="utf-8")
        debug(
            f"stop session={event.get('session_id')} context={meter.last_context} "
            f"sum={meter.session_sum} responses={meter.responses} "
            f"active={event.get('stop_hook_active')} out={json.dumps(out)}"
        )
        if out:
            print(json.dumps(out))
    except Exception as exc:  # the hook never refuses a stop on its own fault
        debug(f"error {exc!r}")
    return 0


# --- the planted faults ------------------------------------------------------


def _transcript(folder: Path, name: str, contexts: list[int], twice: bool) -> Path:
    """Write a transcript whose responses carry the given contexts; `twice` repeats
    each response as a second block with the same id, the real transcript's shape."""
    lines = []
    for i, ctx in enumerate(contexts):
        usage = {
            "input_tokens": 100,
            "cache_read_input_tokens": ctx - 100,
            "cache_creation_input_tokens": 0,
            "output_tokens": 50,
        }
        entry = {"type": "assistant", "message": {"id": f"msg_{i}", "usage": usage}}
        lines.append(json.dumps(entry))
        if twice:
            lines.append(json.dumps(entry))
    lines.append(json.dumps({"type": "user", "message": {"role": "user"}}))
    lines.append("not json at all")
    path = folder / f"{name}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def self_test() -> int:
    """Run every planted fault and clean case; print the receipts; 0 when all hold."""
    rows: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        base_env = {
            k: v for k, v in os.environ.items() if not k.startswith("SAFE_BOUNDARY_")
        }
        base_env["SAFE_BOUNDARY_STATE_DIR"] = str(folder / "state")
        under = _transcript(folder, "under", [50_000, 120_000, 200_000], twice=False)
        over = _transcript(folder, "over", [50_000, 200_000, 310_000], twice=True)
        grown = _transcript(
            folder, "grown", [50_000, 200_000, 310_000, 420_000], twice=True
        )

        def run(stdin: object, env_extra: dict | None = None) -> tuple[int, dict]:
            env = dict(base_env, **(env_extra or {}))
            text = stdin if isinstance(stdin, str) else json.dumps(stdin)
            proc = subprocess.run(
                [sys.executable, "-I", __file__],
                input=text,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            out = json.loads(proc.stdout) if proc.stdout.strip() else {}
            return proc.returncode, out

        def event(transcript: Path, session: str, **extra: object) -> dict:
            base = {
                "hook_event_name": "Stop",
                "session_id": session,
                "transcript_path": str(transcript),
                "stop_hook_active": False,
                "last_assistant_message": "The row is built.",
            }
            base.update(extra)
            return base

        def check(name: str, held: bool, detail: str) -> None:
            rows.append((name, held, detail))

        code, out = run(event(under, "s1"))
        check("under the line: silent", code == 0 and out == {}, json.dumps(out))
        code, out = run(event(over, "s2"))
        check(
            "past the line: refused with the numbers",
            out.get("decision") == "block"
            and "310K" in out.get("reason", "")
            and PHRASE in out.get("reason", "")
            and "over 3 requests" in out.get("reason", ""),
            out.get("reason", "")[:90],
        )
        code, out = run(event(over, "s2"))
        check("same context again: not nagged", "decision" not in out, json.dumps(out))
        code, out = run(event(grown, "s2"))
        check(
            "100K later: refused again",
            out.get("decision") == "block",
            json.dumps(out)[:80],
        )
        code, out = run(
            event(over, "s3", last_assistant_message=f"All green.\n\n{PHRASE}")
        )
        check("certified: let through", "decision" not in out, json.dumps(out))
        code, out = run(event(over, "s4", stop_hook_active=True))
        check("a continuation: never refused", "decision" not in out, json.dumps(out))
        for name, last, expect in (
            ("the phrase quoted mid-message: not certified", f'The rule says to end with "{PHRASE}" once the hand-off is in.\n\nNext I read the job.', False),
            ("the phrase alone on the last line: certified", f"Hand-off written and sent.\n\n{PHRASE}", True),
            ("the phrase in bold on the last line: certified", f"All green.\n\n**{PHRASE}**", True),
            ("the phrase with words after it on the line: not certified", f"Hand-off written. {PHRASE} Bye for now.", False),
            ("the phrase followed by a blank line: certified", f"Done.\n{PHRASE}\n\n", True),
        ):
            code, out = run(event(over, "s10", last_assistant_message=last))
            check(name, ("decision" not in out) == expect, json.dumps(out)[:60])
        signal_file = folder / "signal"
        code, out = run(
            event(under, "s6", last_assistant_message=f"Handed off.\n\n{PHRASE}"),
            {"SAFE_BOUNDARY_CERTIFIED_FILE": str(signal_file)},
        )
        check(
            "certified with a signal file named: written with the session id and the transcript path",
            signal_file.is_file() and signal_file.read_text().startswith("s6 ") and signal_file.read_text().split()[2] == str(under),
            signal_file.read_text()[:40] if signal_file.is_file() else "no file",
        )
        signal_file.unlink(missing_ok=True)
        code, out = run(
            event(under, "s7"), {"SAFE_BOUNDARY_CERTIFIED_FILE": str(signal_file)}
        )
        check(
            "not certified: no signal written",
            not signal_file.exists(),
            "file present" if signal_file.exists() else "no file",
        )
        for name, last, active, expect in (
            ("a closing 'This session clears.': refused once, the exact words asked", "The hand-off is written.\n\nThis session clears.", False, True),
            ("a closing 'ready to clear': refused once", "Write-up sent, and this lane is ready to clear.", False, True),
            ("the same as a continuation: never refused", "This session clears.", True, False),
            ("'safe to clear' mid-message, a clean closing line: silent", "The rule says safe to clear means the hand-off is in.\n\nNext I read the job.\nThen the job.\nThen the tests.", False, False),
            ("a negated closing 'not ready to clear yet': silent", "Lane A is checked in and waiting for its job.\n\nTo be plain: this session is not ready to clear yet.", False, False),
            ("a negated closing \"isn't ready to be cleared\": silent", "The hand-off isn't written, so this lane isn't ready to be cleared.", False, False),
            ("a negation in an earlier sentence, an affirmative closing: refused once", "The build is not done. Still, this lane is ready to clear.", False, True),
            ("lane A's 2026-10-20 close, 'This session can be cleared.' as the last bullet: refused once", "So what happened:\n- The integrator gave the fixes to lane B, so lane A goes straight to the next job.\n- The memory notes now say that, and the integrator has been told.\n- This session can be cleared.", False, True),
            ("'ready for clearing': refused once", "Hand-off sent. Ready for clearing.", False, True),
            ("'may now be cleared': refused once", "Hand-off written and sent. This lane may now be cleared.", False, True),
            ("the claim in the first paragraph, a clean recap below (the whole message is read): refused once", "This session is ready to clear.\n\nSo what happened:\n- The fixes went to lane B.\n- The notes say so.\n- Nothing else is open.", False, True),
            ("a mention of the rule mid-message, the hook's own words quoted back: silent", "The hook asks for the exact words when a session says it is ready to clear.\n\nNext I read the job.", False, False),
            ("a claim about another session ('lane B says it is safe to clear'): silent", "Lane B says it is safe to clear; I wait for its hand-off.\n\nNext I read the job.", False, False),
        ):
            code, out = run(event(under, "s9", last_assistant_message=last, stop_hook_active=active))
            refused = out.get("decision") == "block" and "exact words" in out.get("reason", "")
            check(name, refused == expect, out.get("reason", "silent")[:70])
        code, out = run(
            event(folder / "missing.jsonl", "s8", last_assistant_message=PHRASE),
            {"SAFE_BOUNDARY_CERTIFIED_FILE": str(signal_file)},
        )
        check(
            "certified with no transcript file: the signal is still written",
            code == 0 and signal_file.is_file() and signal_file.read_text().startswith("s8 "),
            signal_file.read_text()[:30] if signal_file.is_file() else "no file",
        )
        signal_file.unlink(missing_ok=True)
        code, out = run(event(over, "s5d"))
        check("default step: no meter line", "systemMessage" not in out, json.dumps(out))
        code, out = run(event(over, "s5"), {"SAFE_BOUNDARY_METER_STEP": "500000"})
        check(
            "meter at a whole step, one usage per response id",
            "0.56M over 3 requests" in out.get("systemMessage", ""),
            out.get("systemMessage", ""),
        )
        code, out = run(event(over, "s5"), {"SAFE_BOUNDARY_METER_STEP": "500000"})
        check(
            "same step again: no second meter line",
            "systemMessage" not in out,
            json.dumps(out),
        )
        code, out = run(
            event(over, "s6"),
            {"SAFE_BOUNDARY_CONTEXT": "0", "SAFE_BOUNDARY_SUM": "500000"},
        )
        check(
            "the sum line alone",
            out.get("decision") == "block" and "hard stop" in out.get("reason", ""),
            out.get("reason", "")[:80],
        )
        code, out = run(event(over, "s7"), {"SAFE_BOUNDARY_OFF": "1"})
        check("switched off: silent", code == 0 and out == {}, json.dumps(out))
        code, out = run("not json {{{")
        check("garbage stdin: let through", code == 0 and out == {}, json.dumps(out))
        code, out = run(event(over, "s8", hook_event_name="PreToolUse"))
        check("another event: silent", code == 0 and out == {}, json.dumps(out))
        code, out = run(event(folder / "missing.jsonl", "s9"))
        check("no transcript: let through", code == 0 and out == {}, json.dumps(out))

        # --- the audit at SessionEnd -------------------------------------
        repo = folder / "repo"
        repo.mkdir()
        git_ok = True
        for args in (
            ["init", "-q"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base"],
        ):
            try:
                if subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=10, check=False).returncode != 0:
                    git_ok = False
            except (OSError, subprocess.SubprocessError):
                git_ok = False
        (repo / "tracked.txt").write_text("one\n", encoding="utf-8")
        if git_ok:
            subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], capture_output=True, timeout=10, check=False)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "tracked"], capture_output=True, timeout=10, check=False)
        (repo / "tracked.txt").write_text("two\n", encoding="utf-8")
        (repo / "untracked.txt").write_text("records\n", encoding="utf-8")
        audit = folder / "audit.log"
        plain = folder / "plain"
        plain.mkdir()

        def end(session: str, reason: object = "clear", cwd: Path = repo, **extra: object) -> dict:
            base = {"hook_event_name": "SessionEnd", "session_id": session, "cwd": str(cwd)}
            if reason is not None:
                base["reason"] = reason
            base.update(extra)
            return base

        def lines() -> list[str]:
            return audit.read_text(encoding="utf-8").splitlines() if audit.is_file() else []

        code, out = run(end("e1"), {"SAFE_BOUNDARY_AUDIT": str(audit)})
        last = lines()[-1] if lines() else ""
        check(
            "an end with reason clear, never certified: one audit line with the tree",
            code == 0 and out == {} and len(lines()) == 1 and "session=e1" in last
            and "reason=clear" in last and "driver=none" in last
            and (("tracked_changes=1" in last and "unpushed=unknown" in last) if git_ok else "tracked_changes=unknown" in last),
            last[-80:] or "no line",
        )
        run(event(under, "e2", last_assistant_message=f"Handed off.\n\n{PHRASE}"))
        code, out = run(end("e2"), {"SAFE_BOUNDARY_AUDIT": str(audit)})
        check("an end after a certify: no line", code == 0 and len(lines()) == 1, f"{len(lines())} lines")
        code, out = run(end("e3", reason="other"), {"SAFE_BOUNDARY_AUDIT": str(audit)})
        check("an end with reason other, never certified: a line naming the reason", len(lines()) == 2 and "reason=other" in lines()[-1], lines()[-1][-60:] if lines() else "no line")
        code, out = run(end("e4", cwd=plain), {"SAFE_BOUNDARY_AUDIT": str(audit)})
        check(
            "an end outside any git tree: a line with no-git, exit 0",
            code == 0 and len(lines()) == 3 and ("tracked_changes=no-git" in lines()[-1] if git_ok else "tracked_changes=unknown" in lines()[-1]),
            lines()[-1][-60:] if lines() else "no line",
        )
        code, out = run(end("e5", reason=None), {"SAFE_BOUNDARY_AUDIT": str(audit)})
        check("an end with no reason field: a line with reason=unknown", code == 0 and "reason=unknown" in (lines()[-1] if lines() else ""), lines()[-1][-50:] if lines() else "no line")
        driver_dir = folder / "drivers" / "demo-lane-a"
        driver_dir.mkdir(parents=True)
        code, out = run(end("e6"), {"SESSION_DRIVER_STATE": str(driver_dir), "SESSION_DRIVER_ROLE": "companion"})
        root_log = folder / "drivers" / AUDIT_NAME
        check(
            "a driver's session, no audit path named: the line is written to the shared state directory with the driver's name and role",
            code == 0 and root_log.is_file() and "driver=demo-lane-a" in root_log.read_text() and "role=companion" in root_log.read_text(),
            root_log.read_text()[-70:] if root_log.is_file() else "no file",
        )
        code, out = run(end("e7"), {"SAFE_BOUNDARY_AUDIT": str(audit), "SAFE_BOUNDARY_OFF": "1"})
        check("an end with the hook switched off: no line", code == 0 and len(lines()) == 4, f"{len(lines())} lines")

    width = max(len(name) for name, _, _ in rows)
    for name, held, detail in rows:
        print(f"{'HELD' if held else 'FAIL'}  {name.ljust(width)}  {detail}")
    failed = sum(1 for _, held, _ in rows if not held)
    print(f"safe_boundary_hook self-test: {len(rows) - failed} of {len(rows)} held")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    """Dispatch: `--self-test` runs the planted faults; otherwise act as the hook."""
    if "--self-test" in argv:
        return self_test()
    return run_hook()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

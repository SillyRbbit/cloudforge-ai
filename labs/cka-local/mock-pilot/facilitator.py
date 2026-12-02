"""Local observation log for the two 30-minute CKA mock forms (macOS/Linux)."""

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import sys

DURATION = 1800
TICKETS = ("1", "2", "3", "4")
DEBRIEF = {"r": ("goal", "constraints", "wording"), "d": ("approach", "order", "verification")}
KEYS = """1–4 visit ticket   s skip current   a terminal ready   + / - begin/end confirmed work
w / e begin/end environment wait   h / H help requested/given   g / o gap/observe again
f observed submission   x confirmed expiry   q close console   ? show keys"""
DEBRIEF_KEYS = """Optional anonymous debrief: r2 wording = reread ticket 2's wording; d2 approach = time choosing an approach.
Use r1–r4 with goal, constraints or wording; d1–d4 with approach, order or verification. q closes."""


def utc_now():
    return datetime.now(timezone.utc)


def deadline_time(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError("Use the application deadline in ISO 8601 with a UTC offset.") from None


def duration(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


@dataclass(frozen=True)
class State:
    second: int = 0
    observing: bool = False
    ticket: str = ""
    work: bool = False
    wait: bool = False
    ready: int | None = None
    outcome: str = ""


def transition(state, second, key):
    if type(second) is not int or not state.second <= second <= DURATION:
        raise ValueError("Timestamp outside the session or earlier than the last event.")
    if state.outcome:
        raise ValueError("The session already ended.")
    if second == DURATION and key not in ("open", "g", "x"):
        raise ValueError("Deadline reached. Use x only if expiry was confirmed.")
    state = replace(state, second=second)
    if key == "open":
        return State(second=second, observing=True, ready=state.ready)
    if key == "o" and not state.observing:
        return replace(state, observing=True)
    if key == "x" and second == DURATION:
        return replace(state, outcome="Confirmed expiry")
    if not state.observing:
        raise ValueError("Observation is paused. Use o when observation resumes.")
    if key == "g":
        return replace(state, observing=False, ticket="", work=False, wait=False)
    if key in TICKETS and key != state.ticket:
        return replace(state, ticket=key, work=False)
    if key == "s" and state.ticket:
        return replace(state, ticket="", work=False)
    if key == "a" and state.ready is None:
        return replace(state, ready=second)
    if key == "+" and state.ticket and not (state.work or state.wait):
        return replace(state, work=True)
    if key == "-" and state.work:
        return replace(state, work=False)
    if key == "w" and not state.wait:
        return replace(state, wait=True, work=False)
    if key == "e" and state.wait:
        return replace(state, wait=False)
    if key in ("h", "H"):
        return state
    if key == "f":
        return replace(state, outcome="Observed submission")
    raise ValueError("Unknown command, duplicate state, or invalid transition. Enter ? for keys.")


def debrief_label(key):
    parts = key.split()
    if len(parts) == 2 and len(parts[0]) == 2:
        kind, ticket = parts[0]
        if ticket in TICKETS and parts[1] in DEBRIEF.get(kind, ()):
            return ("Reread" if kind == "r" else "Decision"), f"ticket {ticket} · {parts[1]}"
    raise ValueError("Use a ticket number and a listed debrief category.")


@contextmanager
def open_log(path, writer):
    flags = os.O_RDWR | os.O_CREAT if writer else os.O_RDONLY
    fd = os.open(path, flags | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+" if writer else "r", encoding="utf-8") as stream:
        lock = fcntl.LOCK_EX if writer else fcntl.LOCK_SH
        try:
            fcntl.flock(stream, lock | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("The log is in use. Close its console before reopening or reporting.") from None
        yield stream


def save(stream, record):
    stream.write(json.dumps(record, separators=(",", ":")) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def load(stream):
    try:
        rows = []
        for line in stream:
            if not line.endswith("\n"):
                raise ValueError
            rows.append(json.loads(line))
        header, *records = rows
        version, form, deadline = header
        if version != "cka-timing-1" or form not in ("A", "B"):
            raise ValueError
        end = deadline_time(deadline)
        state = State()
        events, notes = [], []
        for second, key in records:
            if second == "debrief":
                debrief_label(key)
                if not (state.outcome or state.second == DURATION) or key in notes:
                    raise ValueError
                notes.append(key)
            else:
                if not events and key != "open":
                    raise ValueError
                state = transition(state, second, key)
                events.append((second, key))
        return form, end, events, notes, state
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid or incomplete timing log. Preserve the original file for inspection.") from None


def offset(now, end):
    return min(DURATION, (now - (end - timedelta(seconds=DURATION))) // timedelta(seconds=1))


def console(stream, form, deadline, *, clock=utc_now, read=input):
    if os.fstat(stream.fileno()).st_size == 0:
        if not form:
            raise ValueError("Choose --form A or --form B for a new log.")
        end = deadline_time(deadline or read("Application deadline (ISO 8601 with offset): "))
        if not 0 <= offset(clock(), end) < DURATION:
            raise ValueError("The supplied deadline must belong to a currently running 30-minute mock.")
        save(stream, ["cka-timing-1", form, end.isoformat()])
        stream.seek(0)
    saved_form, end, events, notes, state = load(stream)
    if (form and form != saved_form) or (deadline and deadline_time(deadline) != end):
        raise ValueError("Form or deadline differs from the saved session.")
    print(f"Form {saved_form} · application deadline {end.isoformat()}")
    if not state.outcome:
        second = offset(clock(), end)
        # The previous process could have vanished immediately after its last write.
        # An open record bounds that entire intervening interval as unknown.
        if not events or state.second < DURATION:
            state = transition(state, second, "open")
            save(stream, [second, "open"])
    last_event = events[-1] if events else None
    print(DEBRIEF_KEYS if state.outcome or state.second == DURATION else KEYS)
    while True:
        try:
            key = read("> ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        second = offset(clock(), end)
        if key == "q":
            if state.observing and not state.outcome and state.second < DURATION:
                paused = transition(state, second, "g")
                save(stream, [paused.second, "g"])
            return
        if key == "?":
            print(KEYS, DEBRIEF_KEYS, sep="\n")
            continue
        try:
            if (state.outcome or state.second == DURATION) and key != "x":
                debrief_label(key)
                if key in notes:
                    raise ValueError("Already recorded.")
                save(stream, ["debrief", key])
                notes.append(key)
                print("Debrief saved.")
            else:
                if key == "open":
                    raise ValueError("Enter ? for observation keys.")
                if last_event == (second, key):
                    raise ValueError("Already recorded at this second.")
                updated = transition(state, second, key)
                save(stream, [second, key])
                state = updated
                last_event = (second, key)
                print(f"{duration(second)} · {event_text(key)}")
                if state.outcome:
                    print(DEBRIEF_KEYS)
        except ValueError as exc:
            print(exc)


LABELS = {"open": "Console opened", "o": "Observation resumed", "g": "Observation paused",
          "a": "Terminal access ready", "+": "Confirmed work began", "-": "Confirmed work ended",
          "s": "Current ticket skipped", "w": "Environment wait began", "e": "Environment wait ended",
          "h": "Help requested", "H": "Help given", "f": "Submission observed", "x": "Expiry confirmed"}


def event_text(key):
    return f"Visit ticket {key}" if key in TICKETS else LABELS[key]


@dataclass
class Visit:
    ticket: str
    start: int
    end: int
    work: int = 0
    wait: int = 0


def report(stream, now):
    form, end, events, notes, final = load(stream)
    elapsed = final.second if final.outcome else max(final.second, offset(now, end))
    totals = Counter()
    visits = []
    seen = set()
    timeline = []
    state = State()
    for second, key in [*events, (elapsed, "tail")]:
        span = second - state.second
        if key in ("open", "tail") or not state.observing:
            category = "Unknown"
        elif state.wait:
            category = "Environment wait"
        elif state.work:
            category = "Confirmed work"
        else:
            category = "Other observed"
        totals[category] += span
        if state.ticket and category != "Unknown":
            visits[-1].end = second
            if state.work:
                visits[-1].work += span
            if state.wait:
                visits[-1].wait += span
        if key == "tail":
            break
        label = event_text(key)
        if key in TICKETS:
            label = ("Return to" if key in seen else "Enter") + f" ticket {key}"
            visits.append(Visit(key, second, second))
            seen.add(key)
        elif state.ticket and key != "open":
            label += f" · ticket {state.ticket}"
        timeline.append(f"- {duration(second)} {label}")
        state = transition(state, second, key)

    outcome = final.outcome or ("Deadline reached without an observed submission" if elapsed == DURATION else "Partial observation")
    ready = duration(final.ready) if final.ready is not None else "Unobserved"
    lines = [f"# CKA mock facilitator report · Form {form}", "",
             f"Application Start: {(end - timedelta(seconds=DURATION)).isoformat()}  ",
             f"Application deadline: {end.isoformat()}  ", f"Outcome: {outcome}  ",
             f"Session elapsed: {duration(elapsed)}  ", f"Start to observed terminal access: {ready}", "",
             "| Elapsed time by observation | Duration |", "|---|---:|"]
    for category in ("Confirmed work", "Environment wait", "Other observed", "Unknown"):
        lines.append(f"| {category} | {duration(totals[category])} |")
    lines += ["", "## Observed visits", "",
              "Wait and confirmed work are portions of the visit. A visit alone establishes only which ticket was observed.",
              "", "| Ticket | Entry | Exit / last observation | Visit | Confirmed work | Wait |", "|---|---:|---:|---:|---:|---:|"]
    ticket_totals = Counter()
    for visit in visits:
        span = visit.end - visit.start
        ticket_totals[visit.ticket] += span
        cells = (visit.start, visit.end, span, visit.work, visit.wait)
        lines.append("| " + visit.ticket + " | " + " | ".join(map(duration, cells)) + " |")
    lines += ["", "Observed time by ticket: " + ", ".join(f"{t} = {duration(ticket_totals[t])}" for t in TICKETS),
              "", "## Event log", "", *timeline, "", "## Debrief", ""]
    labels = [debrief_label(note) for note in notes]
    for kind, title in (("Reread", "Instructions reread"), ("Decision", "Decisions that took time")):
        entries = [label for group, label in labels if group == kind]
        lines.append(f"- {title}: " + (", ".join(entries) or "Unrecorded"))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    observe = commands.add_parser("console")
    observe.add_argument("--form", choices=("A", "B"))
    observe.add_argument("--deadline", help="application's saved deadline, ISO 8601 with timezone")
    for sub in (observe, commands.add_parser("report")):
        sub.add_argument("log", type=Path)
    args = parser.parse_args()
    try:
        with open_log(args.log, args.command == "console") as stream:
            if args.command == "console":
                console(stream, args.form, args.deadline)
            else:
                print(report(stream, utc_now()))
    except (ValueError, OSError, EOFError, KeyboardInterrupt) as exc:
        parser.exit(1, f"Facilitator log: {exc}\n")


if __name__ == "__main__":
    main()

"""Offline CKA troubleshooting-04 snapshot exercise. Python standard library only."""
import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v1"
CASES = ("Harbor", "Orchard")
CONCLUSIONS = {
    "index": "The API exited because its inventory index header was invalid.",
    "collector": "Delayed metrics delivery caused the API to exit.",
    "unknown": "The API restarted. There is insufficient evidence to identify the cause.",
}
TARGET = "api/previous"


def choose(prompt, options):
    print("\n" + prompt)
    for number, label in enumerate(options, 1):
        print(f"  {number}. {label}")
    while True:
        value = input("> ").strip()
        if value.lower() == "q":
            raise EOFError
        if value in map(str, range(1, len(options) + 1)):
            return int(value) - 1
        print(f"Enter a number from 1 to {len(options)}, or q to quit.")


def observations(case, stream):
    lines = case["logs"][stream]
    if lines is None:
        container = stream.split("/")[0]
        message = ("No previous instance in the Pod status."
                   if case["containers"][container]["restarts"] == 0
                   else f"Previous API output unavailable in this snapshot. Pod status shows api restartCount={case['containers'][container]['restarts']}.")
        return {(stream, None): "Snapshot availability — " + message}
    return {(stream, i): line for i, line in enumerate(lines, 1)}


def grade(case, stream, citation, conclusion):
    key = case["answer"]
    wanted = (TARGET, key["line"])
    stream_note = {
        "api/current": "The current API output describes service after recovery.",
        "collector/current": "The collector reports its own metrics delivery.",
        "collector/previous": "The collector has zero recorded restarts.",
        TARGET: "This lookup addresses the API instance that exited.",
    }[stream]
    observation = observations(case, TARGET)[wanted]
    reason = ("The previous API instance explicitly reports the error and its decision to exit."
              if key["line"] is not None else
              "The API restart count and exit code establish a restart. Its prior output is unavailable, so the cause remains open.")
    return (
        ("Stream", stream == TARGET, f"{stream}. {stream_note}"),
        ("Observation", citation == wanted, f"Decisive evidence in {TARGET}: {observation}"),
        ("Conclusion", conclusion == key["conclusion"], reason),
    )


def play():
    print("Which log explains the restart?\nCKA troubleshooting-04 · snapshot exercise")
    print("All evidence is synthetic. Enter q at any prompt to leave.")
    name = CASES[choose("Choose a ticket", CASES)]
    case = json.loads((FIXTURES / (name.lower() + ".json")).read_text())
    print(f"\n{name} · revision {case['revision']}\nTicket — The API container restarted, the collector stayed healthy, and the Pod is serving again. What explains the restart?")
    print(f"\nPod-status snapshot · {case['namespace']}/{case['pod']} · {case['captured']}")
    for container, status in case["containers"].items():
        last = ("no recorded termination" if status["last_exit"] is None else
                f"last exit {status['last_exit']} at {status['finished']}")
        print(f"  {container}: Ready={status['ready']}  restarts={status['restarts']}  {last}")

    inspected = {}
    while True:
        containers = list(case["containers"])
        container = containers[choose("Which container will you inspect?", containers)]
        instances = ("current", "previous")
        instance = instances[choose("Which instance?", instances)]
        stream = f"{container}/{instance}"
        previous = " --previous" if instance == "previous" else ""
        print(f"\nSnapshot lookup · kubectl -n {case['namespace']} logs {case['pod']} -c {container}{previous}")
        inspected[stream] = observations(case, stream)
        for (_, number), line in inspected[stream].items():
            print(f"  {number}. {line}" if number is not None else f"  {line}")
        if choose("Next step", ("Inspect another stream", "Prepare my answer")) == 1:
            break

    streams = list(inspected)
    stream = streams[choose("Which inspected stream best addresses the incident?", streams)]
    evidence = {k: v for seen in inspected.values() for k, v in seen.items()}
    labels = [f"{source} · {line}" for (source, _), line in evidence.items()]
    citation = list(evidence)[choose("Cite the observation that identifies the cause or the gap in evidence.", labels)]
    conclusion = list(CONCLUSIONS)[choose("Submit your conclusion", list(CONCLUSIONS.values()))]
    print(f"\n{name} · revision {case['revision']} · snapshot exercise feedback")
    print(f"You cited {citation[0]} · {evidence[citation]}")
    for label, correct, feedback in grade(case, stream, citation, conclusion):
        print(f"{label} — {'Correct' if correct else 'Revisit'}. {feedback}")


if __name__ == "__main__":
    try:
        play()
    except (EOFError, KeyboardInterrupt):
        print("\nExercise closed.")

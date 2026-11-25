"""Local prediction exercises use a saved fixture for every draft and check."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from . import service_case
from .models import ExerciseDraft, ExerciseResult, NotePractice, NotePracticeResult
from .schemas import NotePracticeFixture
from .selector_questions import valid_labels, valid_namespace

FIXTURE_FILE = Path(__file__).with_name("note_practice_fixtures") / "revision-1.json"
REVIEWED_FIXTURE_SHA256 = "345dabbe2d33af3b72a223ddffb51eb0f90193856b67acc77e8913cc006e0959"


def matches(fixture, pod):
    return (pod["namespace"] == fixture["namespace"]
            and all(pod["labels"].get(key) == value for key, value in fixture["selector"].items()))


def load_fixtures():
    fixtures = {}
    identities = set()
    raw = FIXTURE_FILE.read_bytes()
    for item in json.loads(raw):
        fixture = NotePracticeFixture.model_validate(item["fixture"]).model_dump()
        finding = item["finding"]
        api_pods = set(item["api_pods"])
        worker = item["worker_pod"]
        pods = fixture["pods"]
        ids = {pod["id"] for pod in pods}
        identity = (fixture["id"], fixture["revision"])
        if (finding in fixtures or identity in identities or not fixture["id"]
                or not valid_namespace(fixture["namespace"]) or not valid_namespace(fixture["service_name"])
                or not fixture["selector"] or not valid_labels(fixture["selector"])
                or len(ids) != len(pods) or "" in ids or len(api_pods) < 2 or worker in api_pods
                or not (api_pods | {worker}).issubset(ids)
                or len({(pod["namespace"], pod["name"]) for pod in pods}) != len(pods)
                or any(not valid_namespace(pod["namespace"]) or not valid_namespace(pod["name"])
                       or not valid_labels(pod["labels"]) for pod in pods)):
            raise ValueError(f"Invalid note practice fixture {identity}")
        selected = {pod["id"] for pod in pods if matches(fixture, pod)}
        valid = {"none": not selected, "subset": bool(selected) and selected < api_pods,
                 "unintended": worker in selected and api_pods <= selected}
        if not valid.get(finding):
            raise ValueError(f"Pod snapshot does not demonstrate {finding} in {identity}")
        fixtures[finding] = fixture
        identities.add(identity)
    if fixtures.keys() != {"none", "subset", "unintended"}:
        raise ValueError("Each eligible selector finding needs a note practice fixture")
    if hashlib.sha256(raw).hexdigest() != REVIEWED_FIXTURE_SHA256:
        raise ValueError("Published note practice fixture digest changed")
    return fixtures


def open_for_note(db, note):
    existing = db.scalar(select(NotePractice).where(NotePractice.owner_id == note.owner_id,
                                                   NotePractice.note_id == note.id))
    if existing is not None:
        return existing
    fixture = load_fixtures()[note.failure_type]
    practice = NotePractice(id=str(uuid4()), owner_id=note.owner_id, note_id=note.id,
                            source_result_id=note.result_id, fixture_id=fixture["id"],
                            fixture_revision=fixture["revision"], fixture=fixture, revision=1,
                            selected_pod_ids=[], no_pods_match=False)
    db.add(practice)
    return practice


def view(db, practice):
    results = db.scalars(select(NotePracticeResult)
                         .where(NotePracticeResult.practice_id == practice.id)
                         .order_by(NotePracticeResult.submitted_revision.desc()))
    return {"id": practice.id, "note_id": practice.note_id, "source_result_id": practice.source_result_id,
            "fixture": practice.fixture, "revision": practice.revision,
            "selected_pod_ids": practice.selected_pod_ids, "no_pods_match": practice.no_pods_match,
            "results": [{**row.snapshot, "submitted_revision": row.submitted_revision} for row in results]}


def compare_choices(fixture, selected_ids):
    feedback = []
    for pod in fixture["pods"]:
        selected = pod["id"] in selected_ids
        matched = matches(fixture, pod)
        if selected == matched:
            continue
        labels = []
        for key, expected in sorted(fixture["selector"].items()):
            if key not in pod["labels"]:
                labels.append(f'{key}="{expected}" required (label absent)')
            elif pod["labels"][key] != expected:
                labels.append(f'{key}="{expected}" required (Pod has "{pod["labels"][key]}")')
            else:
                labels.append(f'{key}="{expected}" matches')
        namespace = pod["namespace"]
        service_ns = fixture["namespace"]
        location = (f"the Service namespace {namespace}" if namespace == service_ns
                    else f"namespace {namespace}, outside Service namespace {service_ns}")
        verdict = "matches" if matched else "does not match"
        explanation = f'{pod["name"]} in {location} {verdict}. ' + ", ".join(labels) + "."
        feedback.append({"pod_id": pod["id"], "name": pod["name"], "namespace": namespace,
                         "matched": matched, "selected": selected, "explanation": explanation})
    return feedback


def outcome(db, practice, correct):
    if not correct:
        return "incorrect"
    previous = list(db.scalars(select(NotePracticeResult.snapshot)
                               .where(NotePracticeResult.practice_id == practice.id)))
    if any(result["correct"] for result in previous):
        return "repeat"
    if previous:
        return "retry"
    # Other notes can open the same task before either is checked. Once seen
    # in another assignment, even a correct first check here is repeat practice.
    elsewhere = db.scalar(select(NotePractice.id).where(
        NotePractice.owner_id == practice.owner_id, NotePractice.id != practice.id,
        NotePractice.fixture_id == practice.fixture_id).limit(1))
    return "repeat" if elsewhere else "fresh_first"


def focused_comparison(fixture, feedback):
    namespace = fixture["namespace"]
    focus = min(feedback, key=lambda row: (row["namespace"] == namespace, row["pod_id"]))
    pod = next(pod for pod in fixture["pods"] if pod["id"] == focus["pod_id"])
    pod_reference = f'{pod["name"]} in namespace {pod["namespace"]}'
    if pod["namespace"] != namespace:
        return focus, f'Revisit extra Pod {pod_reference} because the saved Service selects only Pods in namespace {namespace}.'

    selector = fixture["selector"]
    key = min(selector, key=lambda label: (pod["labels"].get(label) == selector[label], label))
    expected = f'{key}="{selector[key]}"'
    if focus["matched"]:
        reason = f'Revisit missed Pod {pod_reference} because {expected} and every other selector label match in the Service namespace.'
    elif key in pod["labels"]:
        observed = f'{key}="{pod["labels"][key]}"'
        reason = f'Revisit extra Pod {pod_reference} because it has {observed} and the saved Service requires {expected}.'
    else:
        reason = f'Revisit extra Pod {pod_reference} because it lacks the {key} label required by the saved selector {expected}.'
    return focus, reason


CORRECT_PREDICTION = {
    "fresh_first": "correct first prediction on an unseen fixture",
    "retry": "correct prediction on retry",
    "repeat": "correct repeat prediction",
}
LATEST_SELECTOR_MISS = {
    "none": "the selector matched no Pods",
    "subset": "the selector missed an intended API Pod",
    "unintended": "the selector included the worker",
    "invalid": "the selector was invalid",
    "document": "the Service YAML could not be checked",
}


def selector_verdict(check):
    return next((row for row in check.snapshot["feedback"] if row["id"] == "selector"), {})


def repair_handoff(db, practice, prediction):
    base = {"practice_id": practice.id, "prediction_id": prediction.id,
            "source_result_id": practice.source_result_id, "exercise_id": service_case.ID,
            "focus": None, "draft_revision": None, "service_result_id": None}
    if not prediction.snapshot["correct"]:
        focus, reason = focused_comparison(practice.fixture, prediction.snapshot["feedback"])
        return {**base, "action": "retry_prediction", "reason": reason, "focus": focus}

    # Submitted draft revisions are monotonic per exercise and account. An
    # unchecked draft, another case or a later note prediction cannot resolve it.
    history = db.scalars(select(ExerciseResult).where(
        ExerciseResult.owner_id == practice.owner_id, ExerciseResult.exercise_id == service_case.ID
    ).order_by(ExerciseResult.draft_revision.desc()).execution_options(yield_per=10))
    latest = next(history)
    selector = selector_verdict(latest)
    evidence = CORRECT_PREDICTION[prediction.snapshot["outcome"]]
    if selector.get("passed") is True:
        # Confirmations point back to the check that first established the
        # current resolution. An intervening miss starts a new repair cycle.
        resolving = latest
        for previous in history:
            if previous.id == practice.source_result_id or selector_verdict(previous).get("passed") is not True:
                break
            resolving = previous
        reason = (f'After your {evidence}, open the {resolving.score}/{resolving.total} inventory Service check '
                  'where the selector first matched both intended API Pods and excluded the worker after the miss.')
        return {**base, "action": "view_resolution", "reason": reason, "service_result_id": resolving.id}

    draft = db.get(ExerciseDraft, (practice.owner_id, service_case.ID))
    finding = LATEST_SELECTOR_MISS.get(selector.get("finding"), "the selector requirement was unverified")
    reason = (f'Apply your {evidence} to the current Service draft alongside the original miss '
              f'because the latest inventory Service check scored {latest.score}/{latest.total} and {finding}.')
    return {**base, "action": "repair_selector", "reason": reason, "service_result_id": latest.id,
            "draft_revision": draft.revision if draft else None}

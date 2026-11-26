"""Portable exact-set assessment and explicit release upgrades on disposable learner ledgers."""
from copy import deepcopy
import json

import pytest

from cloudforge.database import write_session
from cloudforge.models import Attempt
from cloudforge.package_store import PackageStore
from test_enrolled_courses import card, enroll, start
from test_package_store import approve, write_bundle
from test_package_validation import POLICY, bundle, check, store


def expanded():
    env, blobs = bundle()
    manifest = env["manifest"]
    manifest["package_revision"] = 2
    activities = manifest["activities"]
    lesson = dict(activities["intro"])
    lesson["content_sha256"] = store(blobs, dict(title="Claims", body="Read the notice.", learning_outcome="Trace facts.",
                                                worked_example="The printed 4 supports 4."))
    activities["claims"] = lesson
    public = dict(prompt="Select all supported claims.", source_passage="Four tickets are available at noon.",
                  ai_reply="Four tickets at noon cost three euros.",
                  options=[{"id": key, "text": label} for key, label in
                           (("four", "Four tickets"), ("noon", "At noon"), ("price", "Three euros"))])
    grading = dict(correct_option_ids=["four", "noon"], option_explanations={
        "four": "The notice explicitly says four.", "noon": "Noon is the stated time.",
        "price": "The notice gives no price."})
    activities["claims-check"] = dict(activities["check"], strategy_id="multi-select-v1", validator_id="exact-set-v1",
                                      prerequisite_ids=["claims"], content_sha256=store(blobs, public),
                                      private_grading_sha256=store(blobs, grading))
    return env, blobs


def test_multiselect_bundle_enforces_strategy_specific_privacy_and_bindings():
    env, blobs = expanded()
    check(env, blobs)
    for member, changes in (
        ("private_grading_sha256", {"correct_option_ids": []}),
        ("private_grading_sha256", {"correct_option_ids": ["four", "four"]}),
        ("private_grading_sha256", {"correct_option_ids": ["other"]}),
        ("private_grading_sha256", {"option_explanations": {"four": "missing the rest"}}),
        ("content_sha256", {"option_explanations": {"four": "private"}}),
        ("content_sha256", {"source_passage": " "}),
    ):
        candidate, payloads = deepcopy((env, blobs))
        item = candidate["manifest"]["activities"]["claims-check"]
        asset = json.loads(payloads.pop(item[member]))
        item[member] = store(payloads, {**asset, **changes})
        with pytest.raises(ValueError):
            check(candidate, payloads)
    candidate, payloads = deepcopy((env, blobs))
    item = candidate["manifest"]["activities"]["claims-check"]
    public = json.loads(payloads.pop(item["content_sha256"]))
    del public["source_passage"]
    item["content_sha256"] = store(payloads, public)
    with pytest.raises(ValueError):
        check(candidate, payloads)
    # Courses can also ask a plain, multiple-response question without an AI reply.
    del payloads[item["content_sha256"]]
    del public["ai_reply"]
    item["content_sha256"] = store(payloads, public)
    check(candidate, payloads)
    # Same bytes cannot pass two different strategy shapes using validation's memoized result.
    mixed = dict(env["manifest"]["activities"]["check"], strategy_id="multi-select-v1", validator_id="exact-set-v1")
    env["manifest"]["activities"]["ambiguous"] = mixed
    with pytest.raises(ValueError):
        check(env, blobs)


@pytest.fixture
def upgraded(client, tmp_path, monkeypatch):
    registry = PackageStore(tmp_path / "registry.sqlite3", POLICY)
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(registry.path))
    edition = ("training", "skills", "2026.1")
    approve(registry, registry.stage(write_bundle(tmp_path / "r1")))
    registry.activate(*edition, 1, 0)
    root = "/v1/enrollments/" + enroll(client, card(client, "skills")).raise_for_status().json()["enrollment_id"]
    original = start(client, root).raise_for_status().json()
    old_path = root + "/attempts/" + original["id"]
    q = original["questions"][0]
    selection = next(o["id"] for o in q["options"] if o["text"] == "4")
    client.put(old_path + "/responses/" + q["id"], json={"option_id": selection, "revision": 0}).raise_for_status()
    client.put(root + "/lessons/intro/completion", json={"completed": True}).raise_for_status()
    client.put(root + "/study-plan", json={"lesson_id": "intro", "scheduled_date": "2030-01-01", "revision": 0}).raise_for_status()
    plan = client.get(root + "/study-plan").json()
    before = client.get(root + "/progress").raise_for_status().json()
    approve(registry, registry.stage(write_bundle(tmp_path / "r2", expanded())))
    registry.activate(*edition, 2, 1)
    assert client.get(root + "/lessons/claims").status_code == 404
    url = root + "/upgrade"
    assert client.post(url, json={"package_revision": 2, "generation": 1}).status_code == 409
    assert client.post(url, json={"package_revision": 2, "generation": 2},
                       headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert client.post("/v1/enrollments/other/upgrade", json={"package_revision": 2, "generation": 2}).status_code == 404
    for _ in range(2):
        assert client.post(url, json={"package_revision": 2, "generation": 2}).raise_for_status().json() == {
            "enrollment_id": root.split("/")[-1]}
    after = client.get(root + "/progress").raise_for_status().json()
    for key in ("resume", "attempts", "lessons_completed"):
        assert after[key] == before[key]
    assert client.get(root + "/study-plan").json() == plan
    old = client.get(old_path).raise_for_status().json()
    assert old["pack_revision"] == 1 and old["deadline_at"] == original["deadline_at"]
    assert old["questions"][0]["selected_option_id"] == selection
    assert start(client, root, key="resume-old").raise_for_status().json()["id"] == old["id"]
    result = client.post(old_path + "/submit", json={"revision": old["revision"]}).raise_for_status().json()
    assert result["score"] == result["total"] == 1 and result["review"][0]["correct_option_id"] == selection
    registry.activate(*edition, 1, 2)
    assert client.post(url, json={"package_revision": 1, "generation": 3}).status_code == 409
    return root


@pytest.mark.parametrize(("choices", "score"), [
    (["At noon", "Four tickets"], 1), (["Four tickets"], 0), (["Four tickets", "At noon", "Three euros"], 0), ([], 0),
])
def test_exact_set_requires_every_and_only_supported_claims(client, upgraded, choices, score):
    result = start(client, upgraded, key="new-form", lesson="claims").raise_for_status().json()
    assert result["pack_revision"] == 2
    question = result["questions"][0]
    assert question["strategy_id"] == "multi-select-v1" and question["selected_option_ids"] == []
    assert all(term not in json.dumps(result) for term in ("correct_option_id", "option_feedback", "option_explanations", "no price"))
    assert question["source_passage"] and question["ai_reply"]
    opts = {o["text"]: o["id"] for o in question["options"]}
    selected = [opts[label] for label in choices]
    url = upgraded + "/attempts/" + result["id"]
    save = url + "/responses/" + question["id"]
    for invalid in ({"option_id": opts["Four tickets"]}, {"option_ids": ["other"]},
                    {"option_ids": [opts["At noon"]]*2}, {"option_id": None, "option_ids": []}):
        assert client.put(save, json={**invalid, "revision": 0}).status_code == 422
    saved = client.put(save, json={"option_ids": selected, "revision": 0}).raise_for_status().json()
    assert set(saved["questions"][0]["selected_option_ids"]) == set(selected) and saved["review"] is None
    assert client.put(save, json={"option_ids": [], "revision": 0}).status_code == 409
    closed = client.post(url + "/submit", json={"revision": saved["revision"]}).raise_for_status().json()
    assert closed["score"] == score and closed["total"] == 1
    review = closed["review"][0]
    assert review["correct"] == bool(score) and set(review["correct_option_ids"]) == {opts["Four tickets"], opts["At noon"]}
    feedback = {o["option_id"]: o for o in review["option_feedback"]}
    for text, ident in opts.items():
        row = feedback[ident]
        assert row["selected"] == (text in choices) and row["supported"] == (text != "Three euros")
        assert row["explanation"]
    assert client.get(url).json()["review"] == closed["review"]


def test_expired_multi_read_preserves_row_and_returns_original_scenario(app, client, upgraded, monkeypatch):
    form = start(client, upgraded, lesson="claims", key="expiry").raise_for_status().json()
    url = upgraded + "/attempts/" + form["id"]
    with write_session(app.state.engine) as db:
        record = db.get(Attempt, form["id"])
        record.deadline_at = 1
        record.responses = {record.snapshot[0]["id"]: record.snapshot[0]["correct_option_ids"]}
    assert client.get(upgraded + "/progress").json()["attempts"][0]["score"] == 1
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", "/unavailable-fixture/cloudforge.sqlite3")
    expired = client.get(url).raise_for_status().json()
    assert expired["status"] == "expired" and expired["score"] == 1 and expired["review"][0]["correct"]
    with write_session(app.state.engine) as db:
        assert db.get(Attempt, form["id"]).status == "in_progress"
    assert client.put(url + "/responses/" + form["questions"][0]["id"],
                      json={"option_ids": [], "revision": 0}).status_code == 409

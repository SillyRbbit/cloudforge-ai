"""Phase 8 authoring and importer policy, isolated from learner or operator data."""
from hashlib import sha256
import json
from pathlib import Path

import pytest

from cloudforge import authoring_adapter as adapter
from cloudforge import package_validation as validator
from cloudforge.package_store import PackageStore
from test_package_store import write_bundle
from test_package_validation import POLICY as OTHER_POLICY, bundle as other_bundle, encode, store as add_blob


def draft(wording=1):
    source = adapter.source_preview()
    return adapter.generate_draft(source["id"], source["revision"], source["sha256"], wording=wording)


def bundle(revision=1, wording=1):
    return adapter.build_bundle(draft(wording), author_id=adapter.AUTHOR, draft_revision=revision)


def check(envelope, blobs):
    return validator.validate_bundle(encode(envelope), blobs, adapter.POLICY)


def test_reviewer_source_and_deterministic_artifacts():
    source = adapter.source_preview()
    repo = Path(__file__).resolve().parents[3]
    retained_blob = repo / "packages/certifications/microsoft/ai-103/2026-04-16/r2/blobs" / source["sha256"]
    assert source["text"].encode() == retained_blob.read_bytes()
    assert sha256(retained_blob.read_bytes()).hexdigest() == source["sha256"]
    assert source["section"] == "System evaluation: Groundedness and Relevance"
    first, second = draft(1), draft(2)
    assert [first["lesson"]["body"], second["lesson"]["body"]] == adapter.approved_wordings()
    assert first["lesson"]["body"] != second["lesson"]["body"]
    assert first["question"] == second["question"] and first["grading"] == second["grading"]
    assert bundle() == bundle()
    digests = {check(*bundle(revision, wording))[1] for revision, wording in [(1, 1), (2, 2), (3, 1)]}
    assert len(digests) == 3
    first["question"]["prompt"] = "Modified caller memory"
    assert draft()["question"]["prompt"] != first["question"]["prompt"]


@pytest.mark.parametrize("index", [0, 1, 2])
def test_reject_unknown_source_tuple(index):
    source = adapter.source_preview()
    selection = [source["id"], source["revision"], source["sha256"]]
    selection[index] = "unknown"
    with pytest.raises(ValueError, match="approved source"):
        adapter.generate_draft(*selection)


def test_source_template_and_revision_fail_closed(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="local workspace author"):
        adapter.build_bundle(draft(), author_id="other-person", draft_revision=1)
    for revision in (True, 0, -2, 1.0, 2**53):
        with pytest.raises(ValueError, match="positive safe integer"):
            adapter.build_bundle(draft(), author_id=adapter.AUTHOR, draft_revision=revision)
    data = adapter._FIXTURE.read_bytes()
    replacement = tmp_path / "unreviewed.json"
    replacement.write_bytes(data + b"\n")
    monkeypatch.setattr(adapter, "_FIXTURE", replacement)
    with pytest.raises(ValueError, match="pinned reviewer-prepared fixture"):
        adapter.source_preview()


@pytest.mark.parametrize("asset,field,edit,reason", [
    (adapter.LESSON, "content_sha256", lambda d: d.update(body="This local activity provisions a cloud deployment."), "Unsupported lesson claim"),
    (adapter.LESSON, "content_sha256", lambda d: d.update(worked_example="An unsupported example."), "Unsupported lesson claim"),
    (adapter.QUESTION, "content_sha256", lambda d: d["options"][0].update(text="The reported duration is supported but misses the requested quantity."), "ambiguous answer"),
    (adapter.QUESTION, "private_grading_sha256", lambda d: d.update(correct_option_id="choice-a"), "private answer"),
    (adapter.QUESTION, "private_grading_sha256", lambda d: d.update(explanation="Misleading rationale."), "private answer"),
])
def test_direct_import_rejects_rehashed_semantic_edits(tmp_path, asset, field, edit, reason):
    envelope, blobs = bundle()
    activity = envelope["manifest"]["activities"][asset]
    payload = json.loads(blobs.pop(activity[field]))
    edit(payload)
    activity[field] = add_blob(blobs, payload)
    store = PackageStore(tmp_path / "registry.sqlite3", adapter.POLICY)
    stage = store.stage(write_bundle(tmp_path / "altered", (envelope, blobs)))
    digest = validator.manifest_digest(envelope["manifest"])
    for action in [lambda: store.validate(stage),
                   lambda: store.review(stage, "technical", "tech", "test fixture review", digest),
                   lambda: store.publish(stage)]:
        with pytest.raises(ValueError, match=reason):
            action()
    assert not store.list_releases()


@pytest.mark.parametrize("failure", ["origin", "relabeled", "author", "source", "template", "title", "raw"])
def test_revision_metadata_and_assets_cannot_be_substituted(failure):
    envelope, blobs = bundle()
    manifest = envelope["manifest"]
    if failure in ("origin", "relabeled"):
        del manifest["authoring_provenance"]
        if failure == "relabeled":
            manifest["certification_id"] = "other"
            activities = manifest["activities"]
            activities["other-lesson"] = activities.pop(adapter.LESSON)
            activities["other-question"] = activities.pop(adapter.QUESTION)
            activities["other-question"]["prerequisite_ids"] = ["other-lesson"]
            manifest["study_path"] = ["other-lesson"]
    elif failure == "author":
        manifest["authoring_provenance"]["author_id"] = "other-author"
    elif failure == "source":
        source = manifest["sources"]["rag-evaluators"]
        del blobs[source["sha256"]]
        source["sha256"] = add_blob(blobs, b"Incorrect excerpt.")
    elif failure == "template":
        manifest["authoring_provenance"]["fixture_sha256"] = "a" * 64
    elif failure == "title":
        manifest["title"] = "Unsupported copy"
    elif failure == "raw":
        blobs[manifest["activities"][adapter.LESSON]["content_sha256"]] += b" "
    with pytest.raises(ValueError):
        check(envelope, blobs)


def test_shared_local_ids_do_not_mark_other_courses_as_authored():
    envelope, blobs = other_bundle()
    activities = envelope["manifest"]["activities"]
    activities[adapter.LESSON] = activities.pop("intro")
    activities[adapter.QUESTION] = activities.pop("check")
    activities[adapter.QUESTION]["prerequisite_ids"] = [adapter.LESSON]
    assert validator.validate_bundle(encode(envelope), blobs, OTHER_POLICY)[0] == envelope["manifest"]


def synthetic_receipt(catalog, digest, role, reviewer, evidence):
    """Put a unit-test-only decision in an isolated operator-owned receipt catalog."""
    path = catalog / digest / (role + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(digest=digest, role=role, reviewer=reviewer, evidence=evidence)))
    return path


def test_review_separation_revisions_and_public_projection(tmp_path, monkeypatch):
    catalog = tmp_path / "synthetic-trust-fixtures"
    monkeypatch.setattr(adapter, "_REVIEW_CATALOG", catalog)
    store = PackageStore(tmp_path / "test-registry.sqlite3", adapter.POLICY)
    first = store.stage(write_bundle(tmp_path / "original", bundle(1, 1)))
    edited = store.stage(write_bundle(tmp_path / "edited", bundle(2, 2)))
    original_digest = store.validate(first)["digest"]
    edited_digest = store.validate(edited)["digest"]
    assert original_digest != edited_digest
    for role in ("technical", "editorial"):
        with pytest.raises(ValueError, match="author"):
            store.review(edited, role, " LOCAL-WORKSPACE-AUTHOR ", "Self review test", edited_digest)
        with pytest.raises(ValueError, match="independent review receipt"):
            store.review(first, role, "made-up-reviewer", "Fabricated test decision", original_digest)
        synthetic_receipt(catalog, original_digest, role, f"test-{role}", "Original synthetic test receipt")
        store.review(first, role, f"test-{role}", "Original synthetic test receipt", original_digest)
        with pytest.raises(ValueError, match="digest"):
            store.review(edited, role, f"test-{role}", "Stale receipt", original_digest)
    with pytest.raises(ValueError, match="reviews"):
        store.publish(edited)
    with pytest.raises(ValueError, match="independent review receipt"):
        store.review(edited, "technical", "test-tech", "Edited synthetic test receipt", edited_digest)
    synthetic_receipt(catalog, edited_digest, "technical", "test-tech", "Edited synthetic test receipt")
    with pytest.raises(ValueError, match="identity and evidence"):
        store.review(edited, "technical", "fabricated-reviewer", "Edited synthetic test receipt", edited_digest)
    with pytest.raises(ValueError, match="identity and evidence"):
        store.review(edited, "technical", "test-tech", "Edited rationale", edited_digest)
    store.review(edited, "technical", "test-tech", "Edited synthetic test receipt", edited_digest)
    synthetic_receipt(catalog, edited_digest, "editorial", "test-tech", "Second role test")
    with pytest.raises(ValueError, match="distinct reviewers"):
        store.review(edited, "editorial", " TEST-TECH ", "Second role test", edited_digest)
    with pytest.raises(ValueError, match="reviews"):
        store.publish(edited)
    receipt = synthetic_receipt(catalog, edited_digest, "editorial", "test-editor", "Edited synthetic test receipt")
    store.review(edited, "editorial", "test-editor", "Edited synthetic test receipt", edited_digest)
    original_receipt = receipt.read_bytes()
    receipt.unlink()
    with pytest.raises(ValueError, match="independent review receipt"):
        store.publish(edited)
    receipt.write_bytes(original_receipt)
    assert store.publish(edited)["digest"] == edited_digest
    assert store.list_active() == []
    receipt.write_text("{}")
    with pytest.raises(ValueError, match="identity and evidence"):
        store.activate(*adapter.EDITION, 1, 0)
    assert store.list_active() == []
    receipt.write_bytes(original_receipt)
    store.activate(*adapter.EDITION, 1, 0)
    reopened = PackageStore(store.path, adapter.POLICY)
    course = reopened.read_course(*adapter.EDITION, 1)
    assert course["activities"][adapter.LESSON]["content"] == draft(2)["lesson"]
    question = reopened.read_public_activity(*adapter.EDITION, 1, adapter.QUESTION)
    assert question["content"] == draft(2)["question"]
    grading = reopened.read_grading(*adapter.EDITION, 1, adapter.QUESTION)
    assert grading == draft(2)["grading"]
    public = json.dumps([reopened.list_releases(), reopened.list_active(), course, question])
    assert all(value not in public for value in (
        grading["explanation"], "correct_option_id", "fixture_sha256", "private_grading_sha256",
        "authoring_provenance", adapter.AUTHOR, "reference_examples", "test-tech", "test-editor",
        bundle(2, 2)[0]["manifest"]["activities"][adapter.QUESTION]["private_grading_sha256"],
    ))


def test_retained_operator_receipts_apply_only_to_reviewed_draft():
    """Read the real reviewed artifacts without fabricating or registering approvals."""
    manifest, digest = check(*bundle(2, 2))
    identities = set()
    for role in ("technical", "editorial"):
        receipt = json.loads((adapter._REVIEW_CATALOG / digest / (role + ".json")).read_bytes())
        reviewer = receipt["reviewer"].strip().casefold()
        assert reviewer != adapter.AUTHOR
        adapter.require_independent_review(manifest, digest, role, reviewer, receipt["evidence"])
        original, original_digest = check(*bundle())
        with pytest.raises(ValueError, match="independent review receipt"):
            adapter.require_independent_review(original, original_digest, role, reviewer, receipt["evidence"])
        identities.add(reviewer)
    assert len(identities) == 2

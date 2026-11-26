"""Bind the reviewed cross-course relationship to the actual published teaching materials."""
import hashlib
import json
from pathlib import Path

import rfc8785

ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT / "services/api/cloudforge"
EDGE = ROOT / "packages/competencies/cka-outage-observation-to-ai103-claims-v1.json"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_reviewed_mapping_binds_both_source_and_destination_materials():
    mapping = read(EDGE)
    review = read(EDGE.with_name(EDGE.stem + "-reviews.json"))
    assert review["edge_sha256"] == digest(EDGE)
    assert review["technical"]["reviewer"] != review["editorial"]["reviewer"]
    source, dest = mapping["source"], mapping["destination"]

    pack = CONTENT / "content_packs" / f"cka-starter-v{source['package_revision']}.json"
    case = CONTENT / "outage_cases" / f"{source['case_id']}-v{source['case_revision']}.json"
    assert digest(pack) == source["manifest_sha256"]
    assert digest(case) == source["fixture_sha256"]
    fixture = read(case)
    assert fixture["grader_revision"] == source["grader_revision"]
    blueprint = read(CONTENT / "curriculum.json")
    assert read(pack)["curriculum_revision"] == blueprint["curriculum_revision"] == source["curriculum_revision"]
    assert source["objective_id"] in fixture["objectives"]
    assert any(obj["id"] == source["objective_id"] for d in blueprint["domains"] for obj in d["objectives"])

    pilot = ROOT / "packages/certifications" / dest["vendor_id"] / dest["certification_id"] / dest["exam_version"]
    release = pilot / f"r{dest['package_revision']}"
    manifest = read(release / "descriptor.json")["manifest"]
    assert hashlib.sha256(rfc8785.dumps(manifest)).hexdigest() == dest["manifest_sha256"]
    assert manifest["curriculum"]["revision"] == dest["curriculum_revision"]
    activities = manifest["activities"]
    lesson = activities[dest["activity_id"]]
    assert lesson["revision"] == dest["activity_revision"]
    assert dest["objective_id"] in lesson["direct_objective_ids"]
    questions = [q for q in activities.values() if q["kind"] == "question" and dest["activity_id"] in q["prerequisite_ids"]]
    assert len(questions) == 2
    assert all(q["strategy_id"] == "multi-select-v1" and q["validator_id"] == "exact-set-v1" for q in questions)

    citations = {s["url"]: s["revision"] for s in mapping["sources"]}
    assert citations[blueprint["source_url"]] == blueprint["source_commit"]
    service = read(CONTENT / "sources/service-explanations-v1.json")["diagnosis"]
    assert citations[service["url"]] in service["url"]
    for item in manifest["sources"].values():
        assert citations[item["url"]] == item["revision"]
        assert digest(release / "blobs" / item["sha256"]) == item["sha256"]

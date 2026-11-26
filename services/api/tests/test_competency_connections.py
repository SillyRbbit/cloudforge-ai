"""A single reviewed, directional relationship across two disposable course ledgers."""
import json
from pathlib import Path
from runpy import run_path
from shutil import copytree

import pytest
from sqlalchemy import select

from cloudforge import competency_connections, outage
from cloudforge.database import write_session
from cloudforge.models import Base, OutageCheckedResult, OutageRun, User
from cloudforge.package_store import PackageStore
from conftest import PASSWORD, anonymous_client
from test_enrolled_courses import card, enroll, start
from test_outage import path, save, see, solution, start as checkpoint, submit
from test_package_store import approve

ROOT = Path(__file__).resolve().parents[3]
INSTALL = run_path(str(ROOT / "scripts/install-ai103-pilot.py"))["install"]
CONNECTIONS = "/competency-connections"


def course_path(client, name):
    c = card(client, name)
    return "/v1/enrollments/" + enroll(client, c).raise_for_status().json()["enrollment_id"]


@pytest.fixture
def registry(tmp_path, monkeypatch):
    location = tmp_path / "registry.sqlite3"
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(location))
    INSTALL(location, 1)
    return location


@pytest.fixture
def destination(registry, client):
    INSTALL(registry, 2)
    return course_path(client, "ai-103")


def ledgers(engine):
    with engine.connect() as conn:
        return {table.name: conn.execute(select(table).order_by(*table.primary_key.columns)).all()
                for table in Base.metadata.sorted_tables}


def one(client, base):
    connections = client.get(base + CONNECTIONS).raise_for_status().json()["connections"]
    assert len(connections) == 1
    return connections[0]


def test_observation_has_own_grade_and_leaves_both_ledgers_unchanged(app, client, destination):
    assert client.get(destination + CONNECTIONS).json() == {"connections": []}
    run = checkpoint(client)
    run = see(client, run, "endpointslice")
    # A supported observation with an incorrect diagnosis and empty repair earns 1/3.
    first = submit(client, save(client, run, diagnosis="policy", observation="endpoints"))
    assert first["score"] == 1 and first["outcome"] == "miss"
    attempt = start(client, destination, lesson="supported-claims").raise_for_status().json()
    before = ledgers(app.state.engine)
    row = one(client, destination)
    assert row["relationship"] == "supporting-overlap" and row["revision"] == 1
    assert (row["source_objective_id"], row["destination_objective_id"]) == (
        "troubleshooting-05", "assess-response-grounding-and-relevance")
    ev = row["evidence"]
    assert ev["score"] == 1 and ev["total"] == 3 and ev["outcome"] == "miss"
    assert ev["observation_passed"] and ev["checked_at"] and ev["assistance"] == "No hint used"
    assert ev["href"] == f"#checkpoint/{run['id']}/result/{first['id']}"
    assert ev["case_revision"] == ev["grader_revision"] == 1
    assert row["practice"]["href"] == "#" + destination.removeprefix("/v1/") + "/lessons/supported-claims"
    assert row["practice"]["title"] == client.get(destination + "/lessons/supported-claims").json()["title"]
    assert all(key not in json.dumps(row) for key in ("correct_option", "option_explanations",
                                                      '"answer"', '"feedback"', '"draft"', '"snapshots"'))
    assert one(client, destination) == row
    assert client.get(path(run) + "/results/" + first["id"]).json() == first
    assert client.get(destination + "/attempts/" + attempt["id"]).json()["deadline_at"] == attempt["deadline_at"]
    assert ledgers(app.state.engine) == before

    # A later hint must not relabel the original frozen check. The next check uses it.
    hinted = client.post(path(run) + "/hint", json={"result_id": first["id"]}).raise_for_status().json()
    assert one(client, destination)["evidence"] == ev
    next_result = submit(client, save(client, hinted, diagnosis="service", observation="ingress"))
    next_ev = one(client, destination)["evidence"]
    assert next_ev["result_id"] == next_result["id"] and not next_ev["observation_passed"]
    assert next_ev["assistance"] == "Hint used"
    repaired = submit(client, solution(client, client.get(path(run)).json()))
    last = one(client, destination)["evidence"]
    assert last["result_id"] == repaired["id"] and last["observation_passed"]
    assert last["outcome"] == "hinted_repair" and last["assistance"] == "Hint used"
    # A newer policy incident addresses a different reviewed finding.
    another = checkpoint(client, run["id"])
    assert another["case_id"] == "outage-02"
    submit(client, solution(client, another))
    assert one(client, destination)["evidence"] == last


def test_release_and_owner_boundaries(app, client, registry):
    base = course_path(client, "ai-103")
    run = checkpoint(client)
    submit(client, solution(client, run))
    cka = course_path(client, "cka")
    assert client.get(cka + CONNECTIONS).json() == {"connections": []}
    INSTALL(registry, 2)
    assert client.get(base + CONNECTIONS).json() == {"connections": []}
    client.post(base + "/upgrade", json={"package_revision": 2, "generation": 2}).raise_for_status()
    assert one(client, base)["evidence"]["run_id"] == run["id"]

    with write_session(app.state.engine) as db:
        owner = db.scalar(select(User))
        db.add(User(id="peer", owner_slot=2, display_name="Fixture", email="peer@example.test", password_hash=owner.password_hash))
    with anonymous_client(app) as peer:
        assert peer.get(base + CONNECTIONS).status_code == 401
        login = peer.post("/v1/auth/login", json={"email": "peer@example.test", "password": PASSWORD}).raise_for_status()
        peer.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        other = course_path(peer, "ai-103")
        assert peer.get(base + CONNECTIONS).status_code == client.get(other + CONNECTIONS).status_code == 404
        assert peer.get(other + CONNECTIONS).json() == {"connections": []}
        assert peer.get(path(run)).status_code == 404


def test_missing_evidence_or_stale_pin_never_authorizes_suggestion(app, client, destination, monkeypatch, tmp_path):
    run = see(client, checkpoint(client), "endpointslice")
    run = save(client, run, observation="endpoints")
    earlier = submit(client, run)
    assert one(client, destination)["evidence"]["result_id"] == earlier["id"]
    checked = submit(client, solution(client, run))
    assert one(client, destination)["evidence"]["result_id"] == checked["id"]
    with monkeypatch.context() as m:
        key = ("microsoft", "ai-103", "2026-04-16", 2)
        filename, _digest = competency_connections.EDGES[key]
        m.setitem(competency_connections.EDGES, key, (filename, "0" * 64))
        assert client.get(destination + CONNECTIONS).json() == {"connections": []}
    with monkeypatch.context() as m:
        m.setattr(outage, "CATALOG", tmp_path)
        assert client.get(destination + CONNECTIONS).json() == {"connections": []}
    with write_session(app.state.engine) as db:
        row = db.get(OutageCheckedResult, checked["id"])
        row.snapshot = {k: v for k, v in row.snapshot.items() if k != "checked_at"}
    assert one(client, destination)["evidence"]["checked_at"] is None

    with write_session(app.state.engine) as db:
        assignment = db.get(OutageRun, run["id"])
        original = assignment.content
        assignment.content = {**original, "ticket": "Different frozen fixture"}
    assert client.get(destination + CONNECTIONS).json() == {"connections": []}
    with write_session(app.state.engine) as db:
        db.get(OutageRun, run["id"]).content = original
        result = db.get(OutageCheckedResult, checked["id"])
        result.snapshot = {**result.snapshot, "feedback": [f for f in result.snapshot["feedback"] if f["id"] != "evidence"]}
    assert client.get(destination + CONNECTIONS).json() == {"connections": []}


def test_same_release_numbers_with_different_package_bytes_cannot_reuse_mapping(client, destination, tmp_path, monkeypatch):
    run = checkpoint(client)
    submit(client, solution(client, run))
    assert one(client, destination)["practice"]["lesson_id"] == "supported-claims"
    other_path = tmp_path / "other-registry.sqlite3"
    registry = PackageStore(other_path, {"microsoft": ["learn.microsoft.com"]})
    original = ROOT / "packages/certifications/microsoft/ai-103/2026-04-16/r2"
    candidate = copytree(original, tmp_path / "alternate-package")
    descriptor = candidate / "descriptor.json"
    edited = json.loads(descriptor.read_bytes())
    edited["manifest"]["title"] = "Different reviewed local release"
    descriptor.write_text(json.dumps(edited))
    approve(registry, registry.stage(candidate))
    monkeypatch.setenv("CLOUDFORGE_PACKAGE_REGISTRY", str(other_path))
    assert client.get(destination + "/progress").json()["course"]["title"] == "Different reviewed local release"
    assert client.get(destination + CONNECTIONS).json() == {"connections": []}


def test_upgrade_keeps_exact_source_with_separately_reviewed_destination(client, destination, registry):
    run = checkpoint(client)
    submit(client, solution(client, run))
    old = one(client, destination)
    INSTALL(registry, 3)
    assert one(client, destination) == old
    client.post(destination + "/upgrade", json={"package_revision": 3, "generation": 3}).raise_for_status()
    current = one(client, destination)
    assert current["evidence"] == old["evidence"]
    assert current["practice"] == old["practice"]
    assert (old["revision"], old["destination_package_revision"]) == (1, 2)
    assert (current["revision"], current["destination_package_revision"]) == (2, 3)

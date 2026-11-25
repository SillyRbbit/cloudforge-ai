"""Account-owned predictions backed by a real offline kubectl render."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from cloudforge import main, overlay
from cloudforge.database import initialize, write_session
from cloudforge.models import AuthSession, OverlayResult, OverlayRun, User
from conftest import ORIGIN

URL = "/v1/overlay/runs"
SUMMARY = {"replicas": 2, "config_map": "generated", "key": "MODE"}
DETAIL = {"name_changes": True, "reference_changes": True}


def start(client, variant="summary"):
    return client.post(URL, json={"variant": variant}).raise_for_status().json()


def save(client, row, prediction):
    return client.put(URL + "/" + row["id"] + "/draft", json={
        "revision": row["revision"], "prediction": prediction,
    }).raise_for_status().json()


def check(client, row):
    return client.post(URL + "/" + row["id"] + "/check", json={"revision": row["revision"]})


def hint(client, row, result=None):
    return client.post(URL + "/" + row["id"] + "/hint", json={"result_id": result or row["results"][-1]["id"]})


def test_real_summary_followup_idempotent_first_check_and_repeat(client, monkeypatch):
    assert client.post(URL, json={"variant": "detail"}).status_code == 409
    draft = save(client, start(client), SUMMARY)
    with ThreadPoolExecutor(max_workers=2) as pool:
        checks = list(pool.map(lambda _: check(client, draft).raise_for_status().json(), range(2)))
    assert checks[0] == checks[1]
    result, = checks[0]["results"]
    fields = result["evidence"]["summary"]
    assert result["outcome"] == "first_unassisted" and result["passed"] and result["hint"] is None
    assert result["fixture_revision"] == 1 and result["label"] == "local render verified"
    assert fields["replicas"] == 2 and fields["namespace"] == "reporting"
    assert fields["config_map"] == fields["reference_name"] and fields["key"] == "MODE" and fields["value"] == "summary"
    assert fields["reference_name"].startswith("report-settings-") and fields["reference_name"] in fields["manifest_yaml"]
    assert result["evidence"]["kubectl_version"] and result["evidence"]["kustomize_version"]
    assert checks[0]["detail_unlocked"] and start(client) == checks[0]
    assert hint(client, checks[0]).status_code == 409

    detail = start(client, "detail")
    assert "MODE=detail" in next(f["content"] for f in detail["inputs"] if f["path"] == overlay.GENERATOR)
    followup = check(client, save(client, detail, DETAIL)).raise_for_status().json()["results"][0]
    expected = followup["evidence"]["detail"]
    original = followup["evidence"]["summary"]
    assert original == fields and expected["value"] == "detail"
    assert expected["config_map"] == expected["reference_name"] != fields["reference_name"]
    assert followup["outcome"] == "first_unassisted"
    repeat = check(client, save(client, checks[0], SUMMARY)).raise_for_status().json()
    assert [r["outcome"] for r in repeat["results"]] == ["first_unassisted", "repeat"]
    monkeypatch.setenv("CLOUDFORGE_KUBECTL", "/no/such/client")
    assert check(client, repeat).json() == repeat


@pytest.mark.parametrize("wrong,observation,hint_term", [
    ({"replicas": 1, "config_map": "literal", "key": "wrong"}, "spec.replicas", "replicas"),
    ({"config_map": "literal"}, "REPORT_MODE references", "metadata.name"),
    ({"key": "mode"}, "selects key MODE", "case-sensitive"),
])
def test_each_miss_earns_one_observation_and_optional_hint(client, wrong, observation, hint_term):
    row = save(client, start(client), {**SUMMARY, **wrong})
    miss = check(client, row).raise_for_status().json()
    first, = miss["results"]
    assert not first["passed"] and first["outcome"] == "miss" and observation in first["observation"]
    assert first["hint"] is None
    helped = hint(client, miss).raise_for_status().json()
    assert hint_term in helped["results"][0]["hint"]
    assert hint(client, miss).json() == helped
    repaired = check(client, save(client, helped, SUMMARY)).raise_for_status().json()
    assert repaired["results"][0] == helped["results"][0]
    assert repaired["results"][1]["outcome"] == "hinted_retry"
    assert hint(client, repaired, first["id"]).status_code == 409
    new_detail = check(client, save(client, start(client, "detail"), DETAIL)).raise_for_status().json()
    assert new_detail["results"][0]["outcome"] == "first_unassisted"


@pytest.mark.parametrize("incorrect,field", [({"name_changes": False}, "ConfigMap"), ({"reference_changes": False}, "REPORT_MODE")])
def test_detail_misses_and_retry_without_hints(client, incorrect, field):
    check(client, save(client, start(client), SUMMARY)).raise_for_status()
    row = save(client, start(client, "detail"), dict(DETAIL, **incorrect))
    miss = check(client, row).raise_for_status().json()
    assert field in miss["results"][0]["observation"]
    assert check(client, save(client, miss, DETAIL)).json()["results"][1]["outcome"] == "retry"


def test_owner_scope_draft_restart_and_schema_upgrade(app, client, tmp_path, monkeypatch):
    with app.state.engine.begin() as db:
        OverlayResult.__table__.drop(db)
        OverlayRun.__table__.drop(db)
        db.execute(text("UPDATE schema_version SET version=13 WHERE id=1"))
    initialize(app.state.engine)
    initialize(app.state.engine)
    original = check(client, save(client, start(client), dict(SUMMARY, replicas=1))).raise_for_status().json()
    hint(client, original).raise_for_status()
    current = save(client, original, {"replicas": 2})
    url = URL + "/" + current["id"]
    reopened = main.create_app(app.state.engine.url.render_as_string(hide_password=False), {ORIGIN}, pack_revision=3)
    monkeypatch.setattr(overlay, "FIXTURE", tmp_path / "removed")
    try:
        with TestClient(reopened) as browser:
            browser.headers.update(client.headers)
            browser.cookies.update(client.cookies)
            assert browser.get(url).json() == current == start(browser)
        with write_session(app.state.engine) as db:
            db.add(User(id="other", owner_slot=2, display_name="Other", email="other@example.test", password_hash="x"))
            db.flush()
            db.add(AuthSession(token_hash=main.token_hash("another"), csrf_token="csrf", user_id="other", expires_at=main.now()+600))
        with TestClient(reopened) as foreign:
            assert foreign.get(url).status_code == 401
            foreign.cookies.set(main.COOKIE, "another")
            foreign.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "csrf"})
            assert foreign.get(url).status_code == 404
            assert foreign.post(URL, json={"variant": "summary"}).status_code == 404
            assert check(foreign, current).status_code == 404
            assert hint(foreign, current).status_code == 404
            assert foreign.put(url + "/draft", json={"revision": current["revision"], "prediction": {}}).status_code == 404
    finally:
        reopened.state.engine.dispose()


def test_incomplete_wrong_variant_missing_tool_and_changed_files(client, tmp_path, monkeypatch):
    row = start(client)
    url = URL + "/" + row["id"]
    assert not row["results"]
    assert check(client, row).status_code == 422
    assert client.post(url + "/check", json={"revision": 0, "path": "../runtime"}).status_code == 422
    assert client.put(url + "/draft", json={"revision": 0, "prediction": DETAIL}).status_code == 422
    assert client.post(url + "/check", json={"revision": 0}, headers={"X-CSRF-Token": "x"}).status_code == 403
    ready = save(client, row, SUMMARY)
    monkeypatch.setenv("CLOUDFORGE_KUBECTL", str(tmp_path / "nonexistent"))
    response = check(client, ready)
    assert response.status_code == 503 and response.json()["code"] == "overlay_tool_unavailable"
    assert client.get(url).json() == ready
    assert check(client, row).status_code == 409
    altered = [dict(item) for item in row["inputs"]]
    altered[0]["content"] += "\n"
    with pytest.raises(overlay.OverlayError, match="reviewed reporting fixture"):
        overlay.render(altered, 1, "summary")
    monkeypatch.delenv("CLOUDFORGE_KUBECTL")
    assert check(client, ready).json()["results"][0]["outcome"] == "first_unassisted"


def test_edit_while_rendering_never_grades_different_draft(client, monkeypatch):
    row = save(client, start(client), SUMMARY)
    rendering, edited = Event(), Event()
    original = overlay.render

    def delayed(*args):
        rendering.set()
        assert edited.wait(8)
        return original(*args)

    monkeypatch.setattr(overlay, "render", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(check, client, row)
        assert rendering.wait(8)
        newer = save(client, row, {"key": "other"})
        edited.set()
        assert pending.result().status_code == 409
    assert client.get(URL + "/" + row["id"]).json() == newer


@pytest.mark.parametrize("failure", ["timeout", "unreadable", "unresolved-ref"])
def test_renderer_failure_records_no_evidence_or_assistance(client, monkeypatch, failure):
    import subprocess

    row = save(client, start(client), SUMMARY)
    original = subprocess.run

    def altered(argv, **kwargs):
        if "kustomize" not in argv:
            return original(argv, **kwargs)
        assert argv[1:] == ["kustomize", "reporting"]
        assert set(kwargs["env"]) == {"PATH", "HOME", "KUBECONFIG", "LC_ALL"}
        assert kwargs["timeout"] > 0 and not kwargs.get("shell")
        if failure == "timeout":
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        real = original(argv, **kwargs)
        if failure == "unreadable":
            real.stdout = "kind: ["
        else:
            # Only change the consumer, leaving the generated resource in place.
            generated = overlay.rendered_fields(real.stdout)["reference_name"]
            head, tail = real.stdout.split("---", maxsplit=1)
            real.stdout = head + "---" + tail.replace(generated, "missing-config")
        return real

    monkeypatch.setattr(overlay.subprocess, "run", altered)
    response = check(client, row)
    assert response.status_code == 503 and response.json()["code"] == "overlay_render_failed"
    assert client.get(URL + "/" + row["id"]).json() == row

"""Exercise coach writes on real enrollment records with a disposable release-3 registry."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from cloudforge import followups, main
from cloudforge.database import write_session
from cloudforge.models import AuthSession, User
from conftest import ORIGIN
from test_foundry_claim_practice import ledger, quiz
from test_foundry_lab import base


def command(view, name, **values):
    return dict(command=name, decision_key=view["decision_key"], session_revision=view["session_revision"], **values)


def test_session_and_block_safe_replay_exact_switch_and_weekly_budget(app, client, base):
    course = base.removesuffix("/foundry-lab/attempts")
    path = course + "/coach"
    before = ledger(app.state.engine)
    first = client.get(path).raise_for_status().json()
    assert first["recommendation"]["kind"] == "study_lesson"
    assert first["weekly_minutes"] == 0 and not first["dates"]
    assert ledger(app.state.engine) == before
    day = followups.today(main.now())
    assert client.post(path, json=command(first, "plan", scheduled_date=day)).status_code == 409
    assert ledger(app.state.engine) == before
    started = client.post(path, json=command(first, "start")).raise_for_status().json()
    assert started["active"] == first["recommendation"]
    assert client.get(path).json() == started
    budget = client.post(path, json=command(started, "budget", weekly_minutes=15)).raise_for_status().json()
    assert budget["active"] == started["active"] and day in budget["dates"]
    accept = command(budget, "plan", scheduled_date=day)

    def book(_):
        with TestClient(app, cookies=client.cookies, headers=client.headers) as parallel:
            return parallel.post(path, json=accept).raise_for_status().json()

    with ThreadPoolExecutor(2) as workers:
        left, right = workers.map(book, range(2))
    assert left == right and len(left["blocks"]) == 1
    block = left["blocks"][0]
    assert block["activity"] == first["recommendation"]
    assert day not in left["dates"]
    assert client.get(course + "/study-plan").json()["coach_blocks"] == [block]
    vision_path = path + "?scope=vision"
    vision = client.get(vision_path).raise_for_status().json()
    assert vision["active"] == first["recommendation"]
    assert vision["recommendation"]["href"] != vision["active"]["href"]
    assert client.post(vision_path, json=command(vision, "start")).status_code == 409
    switched = client.post(vision_path, json=command(vision, "switch")).raise_for_status().json()
    assert switched["active"] == vision["recommendation"]
    assert switched["blocks"] == [block]
    assert client.post(path, json=command(first, "end")).status_code == 409
    assert client.post(path, json=accept).json()["blocks"] == [block]
    ended = client.post(vision_path, json=command(switched, "end")).raise_for_status().json()
    assert ended["active"] is None and ended["blocks"] == [block]
    finished = client.post(vision_path, json=command(ended, "finish_block", block_id=block["id"])).raise_for_status().json()
    assert not finished["blocks"] and day in finished["dates"]
    assert "coach_blocks" not in client.get(course + "/study-plan").json()


def test_budget_respects_lesson_dates_and_draft_deadlines(app, client, base, monkeypatch):
    from datetime import datetime, timezone
    # Pin Monday so the complete seven-day window is one budget week.
    monday = datetime(2026, 11, 23, 12, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(main, "now", lambda: monday)
    course = base.removesuffix("/foundry-lab/attempts")
    path = course + "/coach"
    dated = client.put(course + "/study-plan", json=dict(lesson_id="group-02", scheduled_date="2026-11-23",
                                                        revision=0)).raise_for_status().json()
    v = client.get(path).raise_for_status().json()
    v = client.post(path, json=command(v, "budget", weekly_minutes=15)).raise_for_status().json()
    assert not v["dates"] and "No open date" in v["date_reason"]
    assert client.get(course + "/study-plan").json()["entries"] == dated["entries"]
    v = client.post(path, json=command(v, "budget", weekly_minutes=30)).raise_for_status().json()
    assert min(v["dates"]) == "2026-11-24"
    attempt = quiz(client, course, "check-vision")
    state = ledger(app.state.engine)
    scoped = client.get(path + "?scope=vision").raise_for_status().json()
    assert scoped["recommendation"]["href"].endswith("/" + attempt["id"])
    assert scoped["recommendation"]["deadline_at"] == attempt["deadline_at"]
    assert not scoped["dates"] and "deadline" in scoped["date_reason"]
    assert client.post(path + "?scope=vision", json=command(scoped, "plan", scheduled_date="2026-11-24")).status_code == 409
    assert ledger(app.state.engine) == state


def test_coach_scope_owner_and_csrf_checks(app, client, base):
    path = base.removesuffix("/foundry-lab/attempts") + "/coach"
    view = client.get(path).raise_for_status().json()
    create = command(view, "start")
    with write_session(app.state.engine) as db:
        db.add(User(id="coach-peer", owner_slot=2, email="peer@cloudforge.test", display_name="Peer", password_hash="unused"))
        db.flush()
        db.add(AuthSession(token_hash=main.token_hash("peer-session"), csrf_token="peer-csrf", user_id="coach-peer",
                           expires_at=main.now() + 600))
    before = ledger(app.state.engine)
    assert client.get(path + "?scope=unpublished").status_code == 404
    assert client.post(path, json=create, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    with TestClient(app) as peer:
        assert peer.get(path).status_code == 401
        peer.cookies.set(main.COOKIE, "peer-session")
        peer.headers.update({"Origin": ORIGIN, "X-CSRF-Token": "peer-csrf"})
        for method in ("GET", "POST"):
            kwargs = {"json": create} if method == "POST" else {}
            denied = peer.request(method, path, **kwargs)
            assert denied.status_code == 404 and view["recommendation"]["href"] not in denied.text
    assert ledger(app.state.engine) == before

"""Account-scoped bookmarks with a terminal-invited learner on either supported database."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from conftest import anonymous_client
from test_beta_access import LEARNER, REDEEM, identity, payload
from test_beta_revocation import sign_in
from test_selector_notes import check, save
from test_terraform_course import course, enroll, stable, start


@pytest.fixture
def beta(app, client):
    app.state.beta_invites_enabled = True
    issued = subprocess.run(
        [sys.executable, "-m", "cloudforge", "issue-beta-invite"],
        cwd=Path(__file__).resolve().parents[1], input=LEARNER + "\n",
        capture_output=True, text=True, check=True, timeout=30,
        env={**os.environ, "CLOUDFORGE_BETA_INVITES": "true",
             "CLOUDFORGE_DATABASE_URL": app.state.engine.url.render_as_string(hide_password=False)},
    )
    _, marker, code = issued.stdout.partition("Invitation code (expires in 24 hours): ")
    if not marker:
        pytest.fail("The terminal did not issue an invitation")
    with anonymous_client(app) as learner:
        assert learner.post(REDEEM, json=payload(code.strip())).status_code == 204
        assert sign_in(learner) != identity(client)["user"]["id"]
        assert identity(learner)["user"]["beta_learner"] is True
        yield learner


def missing(response, code):
    assert response.status_code == 404
    assert response.json()["code"] == code


def test_invited_accounts_keep_private_cka_notes(client, beta):
    records = []
    for account, text in ((client, "Owner selector observation"), (beta, "Beta selector observation")):
        result = check(account, {"app": "inventory"})
        note = save(account, result)
        path = "/v1/notes/" + note["id"]
        edited = account.patch(path, json={"text": text, "revision": note["revision"]}).raise_for_status().json()
        assert edited["text"] == text
        records.append((account, path, edited))

    assert records[0][1] != records[1][1]
    for (account, _, _), (_, foreign_path, foreign_note) in zip(records, reversed(records)):
        missing(account.get(foreign_path), "note_not_found")
        missing(account.patch(foreign_path, json={
            "text": "Replacement observation", "revision": foreign_note["revision"],
        }), "note_not_found")

    for account, path, expected in records:
        assert account.get(path).raise_for_status().json() == expected
        assert account.get("/v1/notes").raise_for_status().json()["notes"] == [expected]


def test_invited_accounts_keep_private_terraform_drafts(client, beta, course):
    records = []
    for account, lesson in ((client, "iac-foundations"), (beta, "integrated-capstone")):
        base, _ = enroll(account)
        draft = start(account, base, lesson)
        path = base + "/attempts/" + draft["id"]
        question = draft["questions"][0]
        option = question["options"][0]["id"]
        saved = account.put(path + "/responses/" + question["id"], json={
            "option_id": option, "revision": draft["revision"],
        }).raise_for_status().json()
        assert saved["questions"][0]["selected_option_id"] == option
        records.append((account, base, saved))

    assert records[0][1] != records[1][1]
    assert records[0][2]["id"] != records[1][2]["id"]
    for (account, own_base, _), (_, foreign_base, foreign) in zip(records, reversed(records)):
        question = foreign["questions"][0]
        edit = {"revision": foreign["revision"], "option_id": None}
        for base, code in ((foreign_base, "enrollment_not_found"), (own_base, "attempt_not_found")):
            path = base + "/attempts/" + foreign["id"]
            missing(account.get(path), code)
            missing(account.put(path + "/responses/" + question["id"], json=edit), code)

    for account, base, expected in records:
        reopened = account.get(base + "/attempts/" + expected["id"]).raise_for_status().json()
        assert stable(reopened) == stable(expected)

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from cloudforge.database import initialize
from cloudforge.main import create_app
from cloudforge.models import Base

ORIGIN = "http://127.0.0.1:3000"
PASSWORD = "correct horse battery staple"


@pytest.fixture
def app(tmp_path):
    url = os.getenv("CLOUDFORGE_TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.sqlite3'}"
    if os.getenv("CLOUDFORGE_TEST_DATABASE_URL"):
        # These tests reset all API tables. Only explicitly named disposable DBs.
        database_name = make_url(url).database or ""
        if not database_name.startswith("cloudforge_test"):
            raise RuntimeError("Test database name must start with cloudforge_test")
    application = create_app(url, {ORIGIN})
    if os.getenv("CLOUDFORGE_TEST_DATABASE_URL"):
        Base.metadata.drop_all(application.state.engine)
    initialize(application.state.engine)
    yield application
    application.state.engine.dispose()


def anonymous_client(app):
    client = TestClient(app)
    client.headers["Origin"] = ORIGIN
    session = client.get("/v1/auth/session")
    assert session.status_code == 200, session.text
    client.headers["X-CSRF-Token"] = session.json()["csrf_token"]
    return client


@pytest.fixture
def client(app):
    client = anonymous_client(app)
    response = client.post("/v1/auth/setup", json={
        "email": "owner@example.com", "password": PASSWORD, "display_name": "Owner",
    })
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    yield client
    client.close()



@pytest.fixture
def independent_service(client):
    """Credit the third objective in tests comparing the two delayed-review tracks."""
    from test_service_case import document, saved_check
    return saved_check(client, document({"tier": "api"}), "selector")[1]

import pytest
from cloudforge import snapshot_guides
from conftest import anonymous_client

ROUTE = "/v1/cka/snapshots/{}/walkthrough"


def test_walkthrough_access(app, client):
    with anonymous_client(app) as visitor:
        assert visitor.get(ROUTE.format("volume-reclaim")).status_code == 401
    assert client.get(ROUTE.format("pending-pvc")).status_code == 404


@pytest.mark.parametrize("doc", [
    "# Title\n## Case review\nPRIVATE",
    "# Title\n## Walkthrough\nRun this.\nPRIVATE",
    "# Title\n## Walkthrough\nRun this.\nPRIVATE\n## Local verification\nTests",
    "# Title\n## Walkthrough\n\n## Case review\nPRIVATE",
    "# Title\n## Walkthrough\nRun this.\n```text\n## Case review\nPRIVATE",
    "# Title\n```text\n## Walkthrough\n```\nPRIVATE\n## Case review\nTests",
])
def test_incomplete_boundaries_fail_closed(client, tmp_path, monkeypatch, doc):
    monkeypatch.setattr(snapshot_guides, "LAB_ROOT", tmp_path)
    folder = tmp_path / "volume-reclaim"
    folder.mkdir()
    (folder / "README.md").write_text(doc)
    response = client.get(ROUTE.format(folder.name))
    assert response.status_code == 404
    assert "missing_walkthrough" in response.text
    assert "PRIVATE" not in response.text

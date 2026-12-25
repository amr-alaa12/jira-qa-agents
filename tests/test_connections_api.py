"""Connecting Model B in the app, against a real HTTP server with a fake model."""

from __future__ import annotations

import pytest

from tests.conftest import auth_header
from tests.test_model_b import KEY, model, server_url  # noqa: F401 (fixtures)

URL = "/connections/model-b"


@pytest.fixture
def admin(client, admin_token):
    client.headers.update(auth_header(admin_token))
    return client


def test_model_b_is_connected_without_a_redeploy(admin, server_url, db):  # noqa: F811
    before = admin.get("/connections").json()
    assert (before["model_b_ready"], before["model_b_saved"]) == (False, False)
    assert [part["name"] for part in before["parts"] if part["connected"]] == ["Sandbox"]

    assert admin.put(URL, json={"url": f"{server_url}/", "api_key": KEY}).status_code == 204
    after = admin.get("/connections").json()
    assert (after["model_b_ready"], after["model_b_saved"]) == (True, True)
    assert [part["connected"] for part in after["parts"]] == [True, True, False, True, False]
    assert KEY not in str(db["connections"].find_one())  # stored encrypted
    assert KEY not in str(after)

    assert admin.delete(URL).status_code == 204
    assert admin.get("/connections").json()["model_b_saved"] is False


def test_a_wrong_key_or_address_is_not_saved(admin, server_url):  # noqa: F811
    wrong_key = admin.put(URL, json={"url": server_url, "api_key": "wrong"})
    assert wrong_key.status_code == 400 and "key" in wrong_key.json()["detail"]
    nobody = admin.put(URL, json={"url": "http://localhost:1", "api_key": KEY})
    assert nobody.status_code == 400 and "does not answer" in nobody.json()["detail"]
    for url in ("http://example.com", "https://u:p@example.com", "https://a.com/?x=1", "file:///x"):
        refused = admin.put(URL, json={"url": url, "api_key": KEY})
        assert refused.status_code == 422, url
    assert admin.get("/connections").json()["model_b_saved"] is False


def test_only_admins_connect_model_b(client, lead_token):
    lead = auth_header(lead_token)
    assert client.get("/connections", headers=lead).status_code == 200
    body = {"url": "https://example.com", "api_key": KEY}
    assert client.put(URL, json=body, headers=lead).status_code == 403
    assert client.delete(URL, headers=lead).status_code == 403

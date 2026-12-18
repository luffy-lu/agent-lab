from fastapi.testclient import TestClient

from src.api.main import app


def test_health():
    with TestClient(app) as c:
        r = c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_echo_validation():
    with TestClient(app) as c:
        r = c.post("/echo", json={"text": ""})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "text"]


def test_echo_nested_validation():
    with TestClient(app) as c:
        r = c.post("/echo", json={"text": "hi", "meta": {"tags": "not-a-list"}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "meta", "tags"]


def test_chat_missing_message():
    with TestClient(app) as c:
        assert c.post("/chat", json={}).status_code == 422


def test_extract_missing_text():
    with TestClient(app) as c:
        assert c.post("/extract", json={}).status_code == 422


def test_tools_requires_message():
    with TestClient(app) as c:
        assert c.post("/chat/tools", json={}).status_code == 422
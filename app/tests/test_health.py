from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_liveness():
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.headers["X-Request-ID"]


def test_database_health():
    """Integration test: requires PostgreSQL running."""
    r = client.get("/api/v1/health/db")
    assert r.status_code == 200
    body = r.json()
    assert body["database"] == "connected"
    assert "version" not in body

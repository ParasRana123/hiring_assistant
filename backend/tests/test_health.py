"""Phase 1 health endpoint tests."""


def test_health_endpoint_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["app_name"] == "Hiring Radar"
    assert data["status"] in {"ok", "degraded"}
    assert "timestamp" in data

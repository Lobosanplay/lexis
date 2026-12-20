"""Readiness against the real compose services (`podman compose up -d --wait` first)."""

from httpx import AsyncClient


async def test_ready_with_real_postgres_and_redis(client: AsyncClient) -> None:
    response = await client.get("/ready")

    assert response.status_code == 200, response.json()
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["postgres"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"

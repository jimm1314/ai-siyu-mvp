"""健康检查集成测试：数据库、迁移、私有目录与 worker 心跳分开展示。"""

from __future__ import annotations

from datetime import timedelta

from siyu_persistence.repositories import HeartbeatRepository, utcnow


def test_live_returns_alive(api) -> None:
    response = api.client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "alive"
    assert response.headers["X-Trace-Id"] == response.json()["trace_id"]


def test_ready_reports_core_components_without_worker(api) -> None:
    response = api.client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["components"]["database"]["status"] == "ok"
    assert body["components"]["migrations"]["status"] == "ok"
    assert body["components"]["migrations"]["current"] == body["components"]["migrations"]["expected"]
    assert "0002_m02_catalog" in body["components"]["migrations"]["current"]
    assert body["components"]["storage"]["status"] == "ok"
    # worker 心跳单独展示：未启动时是 missing，但不影响核心就绪
    assert body["components"]["worker"]["status"] == "missing"


def test_ready_shows_fresh_worker_heartbeat(api) -> None:
    with api.session_factory() as session:
        HeartbeatRepository(session).upsert("worker-test", "idle", {"pid": 1}, now=utcnow())
        session.commit()
    body = api.client.get("/health/ready").json()
    worker = body["components"]["worker"]
    assert worker["status"] == "ok"
    assert worker["worker_id"] == "worker-test"
    assert worker["age_seconds"] < 30


def test_ready_marks_stale_heartbeat(api) -> None:
    with api.session_factory() as session:
        HeartbeatRepository(session).upsert(
            "worker-old", "idle", {}, now=utcnow() - timedelta(seconds=120)
        )
        session.commit()
    body = api.client.get("/health/ready").json()
    assert body["components"]["worker"]["status"] == "stale"
    assert body["components"]["worker"]["age_seconds"] >= 120
    assert body["ready"] is True


def test_ready_returns_503_when_storage_not_writable(api, tmp_path) -> None:
    blocked = tmp_path / "blocked-file"
    blocked.write_text("not a directory")
    api.app.state.settings.storage_dir = blocked
    response = api.client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["ready"] is False
    assert body["components"]["storage"]["status"] == "error"

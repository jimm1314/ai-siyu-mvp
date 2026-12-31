"""T11 进程恢复与租约测试：过期回收、旧租约写回被丢弃、最大次数后失败。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from siyu_adapters.model import MockModelProvider
from siyu_application.pipeline import claim_job, execute_run, reclaim_expired
from siyu_application.settings import DEMO_TOKENS
from siyu_persistence.models import Draft, Job, Run, Step

from ..conftest import auth
from ..pdf_samples import sample_a_pdf

OPERATOR = auth(DEMO_TOKENS["operator"])


def _queued_run(api) -> str:
    asset = api.client.post(
        "/api/v1/assets",
        headers={**OPERATOR, "Idempotency-Key": "lease-up"},
        files={"file": ("sample.pdf", sample_a_pdf(), "application/pdf")},
        data={"rights": "display_and_sales", "evidence": "contract-a-2026", "expires_at": "2099-01-01T00:00:00Z"},
    )
    product = api.client.post(
        "/api/v1/products", headers={**OPERATOR, "Idempotency-Key": "lease-prod"}, json={"title": "复习计划"}
    )
    version = api.client.post(
        f"/api/v1/products/{product.json()['product_id']}/versions",
        headers={**OPERATOR, "Idempotency-Key": "lease-ver"},
        data={"asset_ids": [asset.json()["asset_id"]], "price_fen": 1990, "currency": "CNY"},
        files={"delivery_file": ("delivery.pdf", sample_a_pdf(), "application/pdf")},
    )
    run = api.client.post(
        "/api/v1/runs",
        headers={**OPERATOR, "Idempotency-Key": "lease-run"},
        json={"product_version_id": version.json()["product_version_id"], "audience": "在职备考", "channel": "xiaohongshu"},
    )
    assert run.status_code == 202, run.text
    return run.json()["run_id"]


def test_t11_stale_lease_writeback_is_discarded(api) -> None:
    run_id = _queued_run(api)
    now = datetime.now(timezone.utc)
    provider = MockModelProvider()

    with api.session_factory() as session:
        lease_a = claim_job(session, "worker-a", now=now)
    assert lease_a.lease_version == 1

    # 模拟 worker A 卡住、租约过期后被回收
    with api.session_factory() as session:
        job = session.get(Job, lease_a.job_id)
        job.lease_until = now - timedelta(seconds=1)
        session.commit()
        assert reclaim_expired(session, now=now) == 1
        job = session.get(Job, lease_a.job_id)
        assert job.status == "retry_wait"
        assert job.next_attempt_at == now

    with api.session_factory() as session:
        lease_b = claim_job(session, "worker-b", now=now)
    assert lease_b.job_id == lease_a.job_id
    assert lease_b.lease_version == 2
    assert lease_b.attempts == 2

    # 迟到的旧执行者写回：租约版本不匹配，直接丢弃
    stale = execute_run(
        api.session_factory, provider, job_id=lease_a.job_id, lease_version=lease_a.lease_version, now=now
    )
    assert stale == "lease_lost"
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Step)) == 0
        assert session.scalar(select(func.count()).select_from(Draft)) == 0

    # 新租约持有者正常完成
    fresh = execute_run(
        api.session_factory, provider, job_id=lease_b.job_id, lease_version=lease_b.lease_version, now=now
    )
    assert fresh == "succeeded"
    detail = api.client.get(f"/api/v1/runs/{run_id}", headers=OPERATOR).json()
    assert detail["status"] == "succeeded"
    assert detail["draft_id"]
    assert detail["attempt_count"] == 2
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Step)) == 3
        assert session.scalar(select(func.count()).select_from(Draft)) == 1
        assert session.scalar(select(func.count()).select_from(Run).where(Run.status == "succeeded")) == 1


def test_expired_lease_cannot_write_back_even_without_reclaim(api) -> None:
    _queued_run(api)
    now = datetime.now(timezone.utc)
    with api.session_factory() as session:
        lease = claim_job(session, "worker-a", now=now)
    late = now + timedelta(seconds=120)
    outcome = execute_run(
        api.session_factory, MockModelProvider(), job_id=lease.job_id, lease_version=lease.lease_version, now=late
    )
    assert outcome == "lease_lost"
    with api.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Draft)) == 0


def test_reclaim_marks_failed_after_max_attempts(api) -> None:
    _queued_run(api)
    now = datetime.now(timezone.utc)
    with api.session_factory() as session:
        lease = claim_job(session, "worker-a", now=now)
        job = session.get(Job, lease.job_id)
        job.attempts = 3
        job.lease_until = now - timedelta(seconds=1)
        session.commit()
        assert reclaim_expired(session, now=now) == 1
        job = session.get(Job, lease.job_id)
        assert job.status == "failed"
        assert job.last_error == "lease_expired_max_attempts"

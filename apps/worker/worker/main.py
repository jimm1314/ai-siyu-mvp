"""独立 worker 进程：写心跳 + 领取 jobs 执行生成流水线（租约、重试、失败恢复）。

用法：python -m worker.main
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import time

from siyu_adapters.model import MockModelProvider
from siyu_application.pipeline import claim_job, execute_run, reclaim_expired
from siyu_application.settings import Settings, load_settings
from siyu_persistence.repositories import HeartbeatRepository, utcnow
from siyu_persistence.session import create_db_engine, create_session_factory

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("worker")

_running = True
STARTED_AT = utcnow().isoformat()


def _stop(signum, frame) -> None:  # noqa: ANN001
    global _running
    _running = False
    logger.info("收到信号 %s，准备退出", signum)


def beat(session_factory, worker_id: str) -> None:
    with session_factory() as session:
        HeartbeatRepository(session).upsert(
            worker_id,
            "idle",
            {"host": socket.gethostname(), "pid": os.getpid(), "started_at": STARTED_AT},
            now=utcnow(),
        )
        session.commit()


def process_jobs(session_factory, provider, worker_id: str, *, max_jobs: int = 10) -> int:
    """领取并执行到期任务，直到没有可领取的为止。返回执行数量。"""
    processed = 0
    while processed < max_jobs:
        with session_factory() as session:
            reclaim_expired(session)
            lease = claim_job(session, worker_id)
        if lease is None:
            break
        outcome = execute_run(
            session_factory, provider, job_id=lease.job_id, lease_version=lease.lease_version
        )
        processed += 1
        logger.info(
            "job %s lease=v%s attempts=%s outcome=%s",
            lease.job_id,
            lease.lease_version,
            lease.attempts,
            outcome,
        )
    return processed


def main(
    settings: Settings | None = None,
    *,
    max_beats: int | None = None,
    interval: float = 5.0,
    provider=None,
) -> int:
    settings = settings or load_settings()
    settings.assert_safe_for_startup()
    worker_id = os.environ.get("WORKER_ID") or f"worker-{socket.gethostname()}-{os.getpid()}"
    provider = provider or MockModelProvider()
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    logger.info("worker 启动：%s env=%s model=%s", worker_id, settings.app_env, provider.name)

    beats = 0
    while _running:
        try:
            beat(session_factory, worker_id)
            process_jobs(session_factory, provider, worker_id)
            beats += 1
            logger.info("heartbeat ok worker_id=%s beat=%s", worker_id, beats)
        except Exception as exc:  # pragma: no cover - 数据库不可用时重试
            logger.warning("worker 循环失败：%s", type(exc).__name__)
        if max_beats is not None and beats >= max_beats:
            break
        time.sleep(interval)
    logger.info("worker 退出：%s", worker_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())

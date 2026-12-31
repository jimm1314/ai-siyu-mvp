"""worker 心跳循环：定期把心跳写入 worker_heartbeats，供 /health/ready 单独展示。

用法：python -m worker.main
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import time

from siyu_application.settings import Settings, load_settings
from siyu_persistence.repositories import HeartbeatRepository, utcnow
from siyu_persistence.session import create_db_engine, create_session_factory

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("worker")

_running = True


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


STARTED_AT = utcnow().isoformat()


def main(settings: Settings | None = None, *, max_beats: int | None = None, interval: float = 5.0) -> int:
    settings = settings or load_settings()
    settings.assert_safe_for_startup()
    worker_id = os.environ.get("WORKER_ID") or f"worker-{socket.gethostname()}-{os.getpid()}"
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    logger.info("worker 启动：%s env=%s", worker_id, settings.app_env)

    beats = 0
    while _running:
        try:
            beat(session_factory, worker_id)
            beats += 1
            logger.info("heartbeat ok worker_id=%s beat=%s", worker_id, beats)
        except Exception as exc:  # pragma: no cover - 数据库不可用时重试
            logger.warning("heartbeat 失败：%s", type(exc).__name__)
        if max_beats is not None and beats >= max_beats:
            break
        time.sleep(interval)
    logger.info("worker 退出：%s", worker_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())

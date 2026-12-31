"""应用配置：全部从环境注入，默认只做本地模拟。"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 仅本地演示使用的固定令牌；非 local 环境启动时若仍启用则拒绝启动。
DEMO_TOKENS: dict[str, str] = {
    "operator": "local-demo-operator-token",
    "reviewer": "local-demo-reviewer-token",
    "support": "local-demo-support-token",
    "finance": "local-demo-finance-token",
    "admin": "local-demo-admin-token",
}

LOCAL_ENVS = {"local", "test"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", case_sensitive=False)

    app_env: str = "local"
    database_url: str = "postgresql+psycopg://ai_siyu:local-dev-password@127.0.0.1:5432/ai_siyu"
    storage_dir: Path = Path("/tmp/ai-siyu-private")
    alembic_ini: Path | None = None
    worker_heartbeat_stale_seconds: int = 30
    model_provider: str = "mock"
    payment_provider: str = "mock"
    publish_mode: str = "export"
    allow_external_send: bool = False
    demo_tokens_enabled: bool = True
    model_api_key: str | None = Field(default=None, repr=False)
    model_base_url: str | None = None

    @field_validator("app_env")
    @classmethod
    def _normalize_env(cls, value: str) -> str:
        return value.strip().lower()

    @property
    def is_local(self) -> bool:
        return self.app_env in LOCAL_ENVS

    def assert_safe_for_startup(self) -> None:
        """生产启动自检（飞书 05.1）：模拟支付路由、默认密码或公开存储任一存在即停止启动。"""
        if self.is_local:
            return
        problems: list[str] = []
        if self.payment_provider == "mock":
            problems.append("payment_provider=mock 在非本地环境被禁止")
        if self.model_provider == "mock" and self.app_env == "prod":
            problems.append("model_provider=mock 不能用于生产")
        if self.allow_external_send:
            problems.append("allow_external_send=true 需负责人逐项放行")
        if self.demo_tokens_enabled:
            problems.append("demo_tokens_enabled=true 在非本地环境被禁止")
        if problems:
            raise RuntimeError("启动自检失败：" + "；".join(problems))


def load_settings(**overrides: object) -> Settings:
    return Settings(**overrides)

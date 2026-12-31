"""配置守卫单测：默认模拟、生产启动自检拒绝模拟支付与演示令牌。"""

from __future__ import annotations

import pytest

from siyu_application.settings import load_settings


# pydantic-settings 会读取这些环境变量；CI 注入了 APP_ENV=test 等，
# 测“默认值”前必须清掉，否则断言的是 CI 注入值而不是代码默认值。
_SETTINGS_ENV_KEYS = (
    "APP_ENV",
    "DATABASE_URL",
    "STORAGE_DIR",
    "ALEMBIC_INI",
    "WORKER_HEARTBEAT_STALE_SECONDS",
    "MODEL_PROVIDER",
    "PAYMENT_PROVIDER",
    "PUBLISH_MODE",
    "ALLOW_EXTERNAL_SEND",
    "DEMO_TOKENS_ENABLED",
    "MODEL_API_KEY",
    "MODEL_BASE_URL",
)


def test_defaults_are_local_mock_and_no_external_send(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _SETTINGS_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    settings = load_settings()
    assert settings.app_env == "local"
    assert settings.model_provider == "mock"
    assert settings.payment_provider == "mock"
    assert settings.publish_mode == "export"
    assert settings.allow_external_send is False


def test_local_env_passes_startup_guard() -> None:
    load_settings(app_env="local").assert_safe_for_startup()


def test_prod_rejects_mock_payment_and_demo_tokens() -> None:
    with pytest.raises(RuntimeError) as excinfo:
        load_settings(app_env="prod", payment_provider="mock").assert_safe_for_startup()
    message = str(excinfo.value)
    assert "payment_provider=mock" in message
    assert "demo_tokens_enabled" in message


def test_prod_rejects_external_send() -> None:
    settings = load_settings(
        app_env="prod",
        payment_provider="alipay",
        model_provider="real",
        demo_tokens_enabled=False,
        allow_external_send=True,
    )
    with pytest.raises(RuntimeError):
        settings.assert_safe_for_startup()


def test_staging_with_mock_payment_is_refused() -> None:
    with pytest.raises(RuntimeError):
        load_settings(app_env="staging", demo_tokens_enabled=False).assert_safe_for_startup()

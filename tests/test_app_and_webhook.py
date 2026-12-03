from typing import Optional

from fastapi.testclient import TestClient
import httpx

from app_logging import reset_logging, setup_logging
from ConfigRead.ConfigReader import Config, Debug, DingTalk, InputToken, LoggingConfig, Server
from core.models import PushMessage
from core.plugins import ProcessorPlugin
from httpServer import create_app, create_default_plugins


def _make_config(
    *,
    url_token: str = "path_token_abc",
    input_token: str = "body_secret_123456",
    require_input_token: bool = True,
    dingtalk_enabled: bool = True,
    api_docs: bool = False,
) -> Config:
    return Config(
        server=Server(),
        debug=Debug(api_docs=api_docs, debug_mode=False),
        dingtalk=DingTalk(
            enabled=dingtalk_enabled,
            access_token="dt_tok_123456" if dingtalk_enabled else "",
            secret="SEC_dt_secret_123456" if dingtalk_enabled else "",
        ),
        logging=LoggingConfig(),
        input_token=InputToken(
            require_input_token=require_input_token,
            input_access_token=input_token,
            url_access_token=url_token,
        ),
    )


def _valid_payload(*, token: Optional[str] = "body_secret_123456", body: str = "Hello"):
    data = {
        "sender": "ci-bot",
        "time": "2026-12-01T12:00:00Z",
        "platform": ["DingTalk"],
        "message": {
            "type": "text",
            "content": [{"type": "text", "title": "Notice", "body": body}],
        },
    }
    if token is not None:
        data["token"] = token
    return data


def test_healthz_reports_plugin_snapshot():
    cfg = _make_config(dingtalk_enabled=False)
    app = create_app(cfg)
    with TestClient(app) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["plugins"]["receivers"] == [{"name": "webhook", "enabled": True}]
    assert body["plugins"]["processors"] == [{"name": "normalize", "enabled": True}]
    assert body["plugins"]["senders"] == [{"name": "DingTalk", "enabled": False}]


def test_wrong_url_token_returns_404_even_with_garbage_body():
    cfg = _make_config()
    app = create_app(cfg)
    with TestClient(app) as client:
        resp = client.post("/v1/webhook/wrong_path", content=b"{not-valid-json")
    assert resp.status_code == 404


def test_webhook_supports_bearer_header_and_body_token_and_redacts_logs(tmp_path):
    reset_logging()
    try:
        cfg = _make_config()
        setup_logging(
            log_dir=tmp_path / "logs",
            console_level="INFO",
            file_level="DEBUG",
            sensitive_values=cfg.sensitive_values(),
        )
        transport = httpx.MockTransport(
            lambda req: httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})
        )
        async_client = httpx.AsyncClient(transport=transport)
        app = create_app(cfg, httpx_client=async_client)

        with TestClient(app) as client:
            # 1. Body token auth
            resp_body = client.post("/v1/webhook/path_token_abc", json=_valid_payload())
            assert resp_body.status_code == 201
            assert resp_body.json()["message"] == "Success"

            # 2. Bearer header auth (without token in JSON body)
            resp_bearer = client.post(
                "/v1/webhook/path_token_abc",
                headers={"Authorization": "Bearer body_secret_123456"},
                json=_valid_payload(token=None),
            )
            assert resp_bearer.status_code == 201

            # 3. Wrong body token returns 401 with distinct message
            resp_bad = client.post(
                "/v1/webhook/path_token_abc",
                json=_valid_payload(token="wrong_secret_999"),
            )
            assert resp_bad.status_code == 401
            assert resp_bad.json()["message"] == "Invalid input token"

            # 4. Wrong Bearer header rejects before schema validation
            resp_bad_bearer = client.post(
                "/v1/webhook/path_token_abc",
                headers={"Authorization": "Bearer wrong_bearer_999"},
                json={"incomplete": True},
            )
            assert resp_bad_bearer.status_code == 401

        log_files = list((tmp_path / "logs").glob("*.log"))
        assert len(log_files) == 1
        log_text = log_files[0].read_text(encoding="utf-8")
        assert "body_secret_123456" not in log_text
        assert "wrong_secret_999" not in log_text
        assert "wrong_bearer_999" not in log_text
        assert "dt_tok_123456" not in log_text
        assert "SEC_dt_secret_123456" not in log_text
    finally:
        reset_logging()


def test_webhook_url_only_mode_and_fixed_path_mode():
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})
    )

    # Mode A: require_input_token=False (URL token only)
    cfg_url_only = _make_config(require_input_token=False, url_token="only_url_key")
    app_a = create_app(cfg_url_only, httpx_client=httpx.AsyncClient(transport=transport))
    with TestClient(app_a) as client:
        resp_a = client.post(
            "/v1/webhook/only_url_key",
            json=_valid_payload(token=None),
        )
    assert resp_a.status_code == 201

    # Mode B: url_access_token="" (fixed /v1/webhook path + Bearer/Body auth)
    cfg_fixed = _make_config(url_token="", require_input_token=True)
    app_b = create_app(cfg_fixed, httpx_client=httpx.AsyncClient(transport=transport))
    with TestClient(app_b) as client:
        resp_b = client.post("/v1/webhook", json=_valid_payload())
    assert resp_b.status_code == 201


def test_webhook_reflects_delivery_failure_and_processor_interception():
    # Delivery failure -> 502
    fail_transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"errcode": 310000, "errmsg": "bad sign"})
    )
    cfg = _make_config()
    app_fail = create_app(cfg, httpx_client=httpx.AsyncClient(transport=fail_transport))
    with TestClient(app_fail) as client:
        resp_fail = client.post("/v1/webhook/path_token_abc", json=_valid_payload())
    assert resp_fail.status_code == 502
    assert resp_fail.json()["message"] == "DeliveryFailed"

    # Disabled DingTalk -> 200 Skipped
    cfg_off = _make_config(dingtalk_enabled=False)
    app_off = create_app(cfg_off)
    with TestClient(app_off) as client:
        resp_off = client.post("/v1/webhook/path_token_abc", json=_valid_payload())
    assert resp_off.status_code == 200
    assert resp_off.json()["message"] == "Skipped"

    # Custom processor intercepts -> 202 Intercepted
    class _MuteAll(ProcessorPlugin):
        order = 20

        @property
        def name(self) -> str:
            return "mute"

        async def process(self, message: PushMessage) -> Optional[PushMessage]:
            return None

    plugins = create_default_plugins(cfg, httpx_client=httpx.AsyncClient(transport=fail_transport))
    plugins.register_processor(_MuteAll())
    app_mute = create_app(cfg, plugins=plugins)
    with TestClient(app_mute) as client:
        resp_mute = client.post("/v1/webhook/path_token_abc", json=_valid_payload())
    assert resp_mute.status_code == 202
    assert resp_mute.json()["intercepted_by"] == "mute"

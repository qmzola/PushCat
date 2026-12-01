import json
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from ConfigRead.ConfigReader import DingTalk as DingTalkConfig
from core.models import PushMessage
from pushWork.DingTalk import DingTalkSender


def _make_message(**overrides: Any) -> PushMessage:
    data: dict[str, Any] = {
        "source": "webhook",
        "sender": "ci",
        "title": "Build Alert",
        "body": "Pipeline succeeded",
        "msg_type": "text",
        "targets": ["DingTalk"],
    }
    data.update(overrides)
    return PushMessage(**data)


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_dingtalk_signature_and_url_format():
    sender = DingTalkSender(
        DingTalkConfig(enabled=True, access_token="tok_123", secret="sec_abc")
    )
    url = sender._build_url(timestamp_ms=1700000000000)
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "oapi.dingtalk.com"
    assert params["access_token"] == ["tok_123"]
    assert params["timestamp"] == ["1700000000000"]
    assert len(params["sign"][0]) > 10


@pytest.mark.asyncio
async def test_dingtalk_disabled_skips_without_http_call():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    async with _mock_client(handler) as client:
        sender = DingTalkSender(
            DingTalkConfig(enabled=False, access_token="tok", secret="sec"),
            client=client,
        )
        result = await sender.send(_make_message())

    assert called is False
    assert result.status == "skipped"


@pytest.mark.asyncio
async def test_dingtalk_send_text_and_markdown_success():
    captured_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    async with _mock_client(handler) as client:
        sender = DingTalkSender(
            DingTalkConfig(enabled=True, access_token="tok_ok", secret="sec_ok"),
            client=client,
        )
        res_text = await sender.send(_make_message())
        res_md = await sender.send(
            _make_message(
                msg_type="markdown",
                metadata={"at_all": True, "at_user_ids": ["u1"]},
            )
        )

    assert res_text.status == "success"
    assert res_md.status == "success"
    assert captured_bodies[0]["msgtype"] == "text"
    assert "Build Alert\nPipeline succeeded" in captured_bodies[0]["text"]["content"]
    assert captured_bodies[1]["msgtype"] == "markdown"
    assert captured_bodies[1]["markdown"]["title"] == "Build Alert"
    assert captured_bodies[1]["at"] == {"isAtAll": True, "atUserIds": ["u1"]}


@pytest.mark.asyncio
async def test_dingtalk_handles_error_codes_non_json_http_error_and_timeout():
    async def run_with_handler(handler):
        async with _mock_client(handler) as client:
            sender = DingTalkSender(
                DingTalkConfig(enabled=True, access_token="tok_ok", secret="sec_ok"),
                client=client,
            )
            return await sender.send(_make_message())

    # DingTalk business error
    res_biz = await run_with_handler(
        lambda req: httpx.Response(200, json={"errcode": 310000, "errmsg": "sign not match"})
    )
    assert res_biz.status == "failed"
    assert res_biz.error_code == "310000"

    # Non-JSON 200 response
    res_non_json = await run_with_handler(
        lambda req: httpx.Response(200, text="<html>oops</html>")
    )
    assert res_non_json.status == "failed"
    assert res_non_json.error_code == "INVALID_JSON"

    # Non-200 status
    res_500 = await run_with_handler(lambda req: httpx.Response(503, text="unavailable"))
    assert res_500.status == "failed"
    assert res_500.error_code == "HTTP_503"

    # Timeout exception (must not embed secret URL)
    def timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    res_timeout = await run_with_handler(timeout_handler)
    assert res_timeout.status == "failed"
    assert res_timeout.error_code == "TIMEOUT"
    assert "tok_ok" not in res_timeout.detail

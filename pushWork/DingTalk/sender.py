import base64
import hashlib
import hmac
import logging
import time
import urllib.parse
from typing import Any, Optional

import httpx

from ConfigRead.ConfigReader import DingTalk as DingTalkConfig
from core.models import PushMessage, SendResult
from core.plugins import SenderPlugin

logger = logging.getLogger("pushWork.DingTalk")

_DINGTALK_SEND_URL = "https://oapi.dingtalk.com/robot/send"


class DingTalkSender(SenderPlugin):
    """Async DingTalk custom robot webhook sender."""

    def __init__(
        self,
        config: DingTalkConfig,
        *,
        client: Optional[httpx.AsyncClient] = None,
        timeout: float = 10.0,
    ) -> None:
        self._config = config
        self._client = client
        self._timeout = timeout

    @property
    def name(self) -> str:
        return "DingTalk"

    def is_enabled(self) -> bool:
        return bool(
            self._config.enabled
            and self._config.access_token
            and self._config.access_token.strip()
            and self._config.secret
            and self._config.secret.strip()
        )

    def _calculate_sign(self, timestamp_ms: Optional[int] = None) -> str:
        secret = self._config.secret or ""
        ts = str(timestamp_ms if timestamp_ms is not None else round(time.time() * 1000))
        string_to_sign = f"{ts}\n{secret}"
        hmac_code = hmac.new(
            secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
        return f"timestamp={ts}&sign={sign}"

    def _build_url(self, timestamp_ms: Optional[int] = None) -> str:
        query_sign = self._calculate_sign(timestamp_ms=timestamp_ms)
        return f"{_DINGTALK_SEND_URL}?access_token={self._config.access_token}&{query_sign}"

    def _build_payload(self, message: PushMessage) -> dict[str, Any]:
        at_all = bool(message.metadata.get("at_all", False))
        raw_at_users = message.metadata.get("at_user_ids", [])
        at_user_ids = [str(uid) for uid in raw_at_users] if isinstance(raw_at_users, list) else []

        title = message.title.strip()
        body = message.body.strip()
        combined_text = f"{title}\n{body}" if title and body else (title or body)

        at_block = {
            "isAtAll": at_all,
            "atUserIds": at_user_ids,
        }
        if message.msg_type == "markdown":
            return {
                "msgtype": "markdown",
                "markdown": {
                    "title": title or "PushCat 通知",
                    "text": combined_text,
                },
                "at": at_block,
            }
        return {
            "msgtype": "text",
            "text": {"content": combined_text},
            "at": at_block,
        }

    async def _post(self, url: str, payload: dict[str, Any]) -> httpx.Response:
        if self._client is not None:
            return await self._client.post(url, json=payload, timeout=self._timeout)
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            return await client.post(url, json=payload, timeout=self._timeout)

    def _parse_response(self, response: httpx.Response, message_id: str) -> SendResult:
        if response.status_code != 200:
            logger.error(
                "DingTalk 返回非 200 状态码 (message_id=%s, status=%s)",
                message_id,
                response.status_code,
            )
            return SendResult(
                platform=self.name,
                status="failed",
                error_code=f"HTTP_{response.status_code}",
                detail=f"钉钉接口返回 HTTP {response.status_code}",
            )

        try:
            result = response.json()
        except ValueError:
            logger.error("DingTalk 返回非 JSON 响应 (message_id=%s)", message_id)
            return SendResult(
                platform=self.name,
                status="failed",
                error_code="INVALID_JSON",
                detail="钉钉返回非 JSON 响应",
            )

        if not isinstance(result, dict):
            logger.error("DingTalk 响应格式非对象 (message_id=%s)", message_id)
            return SendResult(
                platform=self.name,
                status="failed",
                error_code="INVALID_JSON",
                detail="钉钉响应 JSON 格式无效",
            )

        errcode = result.get("errcode")
        if errcode == 0:
            logger.info("DingTalk 推送成功 (message_id=%s)", message_id)
            return SendResult(platform=self.name, status="success", detail="发送成功")

        errmsg = str(result.get("errmsg") or "未知错误")
        logger.error(
            "DingTalk 业务返回失败 (message_id=%s, errcode=%s, errmsg=%s)",
            message_id,
            errcode,
            errmsg,
        )
        return SendResult(
            platform=self.name,
            status="failed",
            error_code=str(errcode) if errcode is not None else "UNKNOWN_ERR",
            detail=f"钉钉返回错误: {errmsg}",
        )

    async def send(self, message: PushMessage) -> SendResult:
        if not self.is_enabled():
            return SendResult(
                platform=self.name,
                status="skipped",
                detail="DingTalk 未启用或缺少凭证",
            )

        if not message.title.strip() and not message.body.strip():
            return SendResult(
                platform=self.name,
                status="failed",
                error_code="EMPTY_MESSAGE",
                detail="消息标题和正文均为空",
            )

        payload = self._build_payload(message)
        try:
            response = await self._post(self._build_url(), payload)
        except httpx.TimeoutException:
            logger.error("DingTalk 推送超时 (message_id=%s)", message.message_id)
            return SendResult(
                platform=self.name,
                status="failed",
                error_code="TIMEOUT",
                detail="钉钉请求超时",
            )
        except httpx.HTTPError as exc:
            # Avoid propagating raw httpx exceptions whose strings may embed signed URLs.
            logger.error(
                "DingTalk 网络请求异常 (message_id=%s, type=%s)",
                message.message_id,
                type(exc).__name__,
            )
            return SendResult(
                platform=self.name,
                status="failed",
                error_code="HTTP_ERROR",
                detail=f"网络请求失败: {type(exc).__name__}",
            )

        return self._parse_response(response, message.message_id)

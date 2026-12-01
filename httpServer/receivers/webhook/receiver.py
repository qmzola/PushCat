import json
import logging
import secrets
from typing import Literal, Optional

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from app_logging import token_fingerprint
from ConfigRead.ConfigReader import InputToken
from core.models import DispatchReport, PushMessage
from core.pipeline import MessagePipeline
from core.plugins import ReceiverPlugin

logger = logging.getLogger("httpServer.receivers.webhook")


class MessageBody(BaseModel):
    type: Literal["text", "markdown"] = "text"
    title: str = ""
    body: str


class MessagePayload(BaseModel):
    type: Literal["text", "markdown"] = "text"
    content: list[MessageBody] = Field(min_length=1)


class WebhookRequest(BaseModel):
    sender: str = "webhook"
    time: Optional[str] = None
    token: Optional[str] = None
    platform: list[str] = Field(min_length=1)
    message: MessagePayload


def _extract_bearer_token(auth_header: Optional[str]) -> Optional[str]:
    if not auth_header:
        return None
    scheme, _, credentials = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None
    return credentials.strip()


def _build_push_message(payload: WebhookRequest, url_keys: str) -> PushMessage:
    items = payload.message.content
    first_title = next((item.title for item in items if item.title.strip()), "")
    bodies = [item.body for item in items if item.body]
    combined_body = "\n\n".join(bodies)

    msg_type = payload.message.type
    if msg_type == "text" and any(item.type == "markdown" for item in items):
        msg_type = "markdown"

    metadata = {
        "channel": "webhook",
        "client_time": payload.time,
        "item_count": len(items),
    }
    if url_keys:
        metadata["entry_key"] = url_keys

    return PushMessage(
        source="webhook",
        sender=payload.sender,
        title=first_title,
        body=combined_body,
        msg_type=msg_type,
        targets=payload.platform,
        metadata=metadata,
    )


def _response_for_report(report: DispatchReport) -> JSONResponse:
    results_payload = [item.model_dump() for item in report.results]
    if report.intercepted:
        if report.has_failures:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={
                    "error": "ProcessorError",
                    "message": "Message processing failed",
                    "message_id": report.message_id,
                    "results": results_payload,
                },
            )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={
                "message": "Intercepted",
                "message_id": report.message_id,
                "intercepted_by": report.intercepted_by,
            },
        )

    if report.has_failures:
        http_code = (
            status.HTTP_207_MULTI_STATUS
            if report.succeeded_count > 0
            else status.HTTP_502_BAD_GATEWAY
        )
        return JSONResponse(
            status_code=http_code,
            content={
                "message": "PartialSuccess" if report.succeeded_count > 0 else "DeliveryFailed",
                "message_id": report.message_id,
                "results": results_payload,
            },
        )

    if report.succeeded_count == 0:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "message": "Skipped",
                "message_id": report.message_id,
                "results": results_payload,
            },
        )

    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content={
            "message": "Success",
            "message_id": report.message_id,
            "results": results_payload,
        },
    )


class WebhookReceiver(ReceiverPlugin):
    """HTTP JSON webhook receiver with pre-parse path gate and flexible token auth."""

    def __init__(self, input_token: InputToken, *, enabled: bool = True) -> None:
        self._input_token = input_token
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "webhook"

    def is_enabled(self) -> bool:
        return self._enabled

    def _verify_url_key(self, url_keys: str) -> Optional[JSONResponse]:
        expected_url = self._input_token.url_access_token.strip()
        if not expected_url:
            return None
        if not secrets.compare_digest(url_keys, expected_url):
            logger.warning("Webhook 路径未匹配，已拒绝访问: /v1/webhook/%s", url_keys)
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"error": "Not Found", "message": "Endpoint not found"},
            )
        return None

    def _verify_token_value(self, provided: Optional[str]) -> Optional[JSONResponse]:
        expected = self._input_token.input_access_token
        if not provided or not secrets.compare_digest(provided, expected):
            logger.warning(
                "Webhook Token 鉴权失败 (got_fp=%s, expected_fp=%s)",
                token_fingerprint(provided) or "none",
                token_fingerprint(expected),
            )
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "Unauthorized", "message": "Invalid input token"},
            )
        return None

    async def _parse_and_authenticate(
        self, request: Request
    ) -> tuple[Optional[WebhookRequest], Optional[JSONResponse]]:
        bearer_token = _extract_bearer_token(request.headers.get("Authorization"))
        if self._input_token.require_input_token and bearer_token is not None:
            auth_rejection = self._verify_token_value(bearer_token)
            if auth_rejection is not None:
                return None, auth_rejection

        try:
            raw_body = await request.json()
        except (json.JSONDecodeError, ValueError):
            return None, JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                content={"error": "Unprocessable Entity", "message": "Invalid JSON body"},
            )

        if not isinstance(raw_body, dict):
            return None, JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                content={"error": "Unprocessable Entity", "message": "JSON body must be an object"},
            )

        if self._input_token.require_input_token and bearer_token is None:
            body_token = raw_body.get("token")
            token_candidate = body_token if isinstance(body_token, str) else None
            auth_rejection = self._verify_token_value(token_candidate)
            if auth_rejection is not None:
                return None, auth_rejection

        try:
            return WebhookRequest.model_validate(raw_body), None
        except ValidationError as exc:
            return None, JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                content={"error": "Unprocessable Entity", "detail": exc.errors()},
            )

    async def _handle_webhook(
        self, request: Request, pipeline: MessagePipeline, url_keys: str = ""
    ) -> JSONResponse:
        # Enforce the path gate before reading or validating the JSON body.
        url_rejection = self._verify_url_key(url_keys)
        if url_rejection is not None:
            return url_rejection

        payload, rejection = await self._parse_and_authenticate(request)
        if rejection is not None or payload is None:
            assert rejection is not None
            return rejection

        push_message = _build_push_message(payload, url_keys)
        logger.info(
            "接收 Webhook 消息 (message_id=%s, sender=%s, targets=%s)",
            push_message.message_id,
            push_message.sender,
            push_message.targets,
        )
        report = await pipeline.dispatch(push_message)
        return _response_for_report(report)

    def build_router(self, pipeline: MessagePipeline) -> APIRouter:
        router = APIRouter(tags=["webhook"])
        openapi_body = {
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": WebhookRequest.model_json_schema(),
                    }
                },
            }
        }

        if self._input_token.url_access_token.strip():

            @router.post("/{url_keys}", openapi_extra=openapi_body)
            async def webhook_with_url_key(url_keys: str, request: Request):
                return await self._handle_webhook(request, pipeline, url_keys=url_keys)

        else:

            @router.post("", openapi_extra=openapi_body)
            async def webhook_fixed_path(request: Request):
                return await self._handle_webhook(request, pipeline)

        return router

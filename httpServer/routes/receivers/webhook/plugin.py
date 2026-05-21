from typing import List, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel
from starlette.responses import JSONResponse

from ConfigRead.ConfigReader import load_config
from msgedit import msgPrint
from app_logging import get_logger
from httpServer.routes.receivers.base import ReceiverPlugin
from httpServer.routes.receivers.registry import ReceiverRegistry


class WebhookReceiver(ReceiverPlugin):
    channel_name = "webhook"

    def __init__(self):
        self.logger = get_logger("WebhookReceiver")
        self.config = load_config()

    def is_enabled(self) -> bool:
        return True

    def get_router(self) -> APIRouter:
        config = self.config

        class MessageBody(BaseModel):
            type: Literal["text"]
            title: str
            body: str

        class Message(BaseModel):
            type: Literal["text"]
            content: List[MessageBody]

        class WebhookRequest(BaseModel):
            sender: str
            time: str
            token: str
            platform: List[str]
            message: Message

        router = APIRouter(prefix="/{url_keys}", tags=["webhook"])

        @router.post("", tags=["webhook"])
        async def handle_webhook(url_keys: str, request: WebhookRequest):
            if url_keys != config.input_token.url_access_token:
                self.logger.warning("消息请求路径不正确")
                self.logger.debug(
                    f"请求地址 /webhook/{url_keys}，实际应为 {config.input_token.url_access_token}"
                )
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"error": "Unauthorized", "message": "Invalid URL token"},
                )
            if request.token != config.input_token.input_access_token:
                self.logger.warning("消息体内Token不正确")
                self.logger.debug(
                    f"消息体内token与配置文件中的不符"
                )
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"error": "Unauthorized", "message": "Invalid token"},
                )
            msgPrint.msg_print(request)
            self.logger.info(f"接收到一条 webhook 请求，已被正确接收")
            return JSONResponse(
                status_code=status.HTTP_201_CREATED,
                content={"message": "Success"},
            )

        return router


ReceiverRegistry.register(WebhookReceiver())

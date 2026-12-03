from contextlib import asynccontextmanager
import logging
from typing import Optional

from fastapi import FastAPI
import httpx

from app_logging import setup_logging
from ConfigRead.ConfigReader import Config, load_config
from core.pipeline import MessagePipeline
from core.registry import PluginManager
from httpServer.receivers.webhook import WebhookReceiver
from msgedit import NormalizeMessageProcessor
from pushWork import DingTalkSender

logger = logging.getLogger("httpServer.app")


def create_default_plugins(
    config: Config,
    *,
    httpx_client: Optional[httpx.AsyncClient] = None,
) -> PluginManager:
    """Instantiate built-in plugins with sliced, least-privilege config."""
    manager = PluginManager()
    manager.register_receiver(WebhookReceiver(config.input_token))
    manager.register_processor(NormalizeMessageProcessor())
    manager.register_sender(DingTalkSender(config.dingtalk, client=httpx_client))
    return manager


def create_app(
    config: Config,
    *,
    plugins: Optional[PluginManager] = None,
    httpx_client: Optional[httpx.AsyncClient] = None,
) -> FastAPI:
    """Application factory with zero import-time I/O side effects."""
    owned_client: Optional[httpx.AsyncClient] = None
    if plugins is None:
        if httpx_client is None:
            owned_client = httpx.AsyncClient(timeout=10.0)
            client_for_plugins = owned_client
        else:
            client_for_plugins = httpx_client
        manager = create_default_plugins(config, httpx_client=client_for_plugins)
    else:
        manager = plugins

    pipeline = MessagePipeline(manager)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("PushCat 服务启动，已加载插件: %s", manager.snapshot())
        try:
            yield
        finally:
            if owned_client is not None:
                await owned_client.aclose()

    api = FastAPI(
        title="PushCat",
        root_path="/api",
        docs_url="/docs" if config.debug.api_docs else None,
        openapi_url="/openapi.json" if config.debug.api_docs else None,
        redoc_url="/redoc" if config.debug.api_docs else None,
        lifespan=lifespan,
    )
    api.state.config = config
    api.state.plugins = manager
    api.state.pipeline = pipeline

    @api.get("/healthz", tags=["system"])
    async def healthz():
        return {"status": "ok", "plugins": manager.snapshot()}

    for receiver in manager.receivers.enabled():
        api.include_router(
            receiver.build_router(pipeline),
            prefix=f"/v1/{receiver.name}",
            tags=[receiver.name],
        )

    return api


def create_default_app() -> FastAPI:
    """Factory entrypoint for ASGI servers (e.g., uvicorn --factory)."""
    config = load_config()
    setup_logging(
        log_dir=config.logging.log_dir,
        console_level=config.logging.console_level.value,
        file_level=config.logging.file_level.value,
        retention_days=config.logging.retention_days,
        sensitive_values=config.sensitive_values(),
    )
    return create_app(config)

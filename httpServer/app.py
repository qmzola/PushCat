from fastapi import FastAPI

from ConfigRead.ConfigReader import load_config
from httpServer.routes import receivers

config = load_config()

api = FastAPI(
    root_path="/api",
    docs_url="/docs" if config.debug.api_docs else None,
    openapi_url="/openapi.json" if config.debug.api_docs else None,
    redoc_url="/redoc" if config.debug.api_docs else None,
)

import pushWork
pushWork.discover_senders()

receivers.discover_receivers()

from httpServer.routes.receivers.registry import ReceiverRegistry

for plugin in ReceiverRegistry.get_enabled():
    api.include_router(
        plugin.get_router(),
        prefix=f"/v1/{plugin.channel_name}",
        tags=[plugin.channel_name],
    )

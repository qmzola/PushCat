from typing import Optional

from .base import ReceiverPlugin


class ReceiverRegistry:
    _plugins: dict[str, ReceiverPlugin] = {}

    @classmethod
    def register(cls, plugin: ReceiverPlugin) -> None:
        cls._plugins[plugin.channel_name] = plugin

    @classmethod
    def get(cls, channel: str) -> Optional[ReceiverPlugin]:
        return cls._plugins.get(channel)

    @classmethod
    def get_enabled(cls) -> list[ReceiverPlugin]:
        return [p for p in cls._plugins.values() if p.is_enabled()]

    @classmethod
    def list_channels(cls) -> list[str]:
        return list(cls._plugins.keys())

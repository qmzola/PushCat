from typing import Optional

from .base import SenderPlugin


class SenderRegistry:
    _plugins: dict[str, SenderPlugin] = {}

    @classmethod
    def register(cls, plugin: SenderPlugin) -> None:
        cls._plugins[plugin.platform_name] = plugin

    @classmethod
    def get(cls, platform: str) -> Optional[SenderPlugin]:
        return cls._plugins.get(platform)

    @classmethod
    def list_platforms(cls) -> list[str]:
        return list(cls._plugins.keys())

    @classmethod
    def get_enabled(cls) -> dict[str, SenderPlugin]:
        return {
            name: p for name, p in cls._plugins.items() if p.is_enabled()
        }

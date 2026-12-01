from typing import Any, Generic, Optional, Protocol, TypeVar

from .plugins import ProcessorPlugin, ReceiverPlugin, SenderPlugin


class _NamedPlugin(Protocol):
    @property
    def name(self) -> str: ...

    def is_enabled(self) -> bool: ...


T = TypeVar("T", bound=_NamedPlugin)


class PluginRegistry(Generic[T]):
    """In-memory registry for a single plugin category with duplicate protection."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._plugins: dict[str, T] = {}

    def register(self, plugin: T) -> None:
        plugin_name = plugin.name.strip()
        if not plugin_name:
            raise ValueError(f"{self.kind} 插件名称不能为空")
        if plugin_name in self._plugins:
            raise ValueError(f"重复注册 {self.kind} 插件: {plugin_name!r}")
        self._plugins[plugin_name] = plugin

    def get(self, name: str) -> Optional[T]:
        return self._plugins.get(name)

    def all(self) -> list[T]:
        return list(self._plugins.values())

    def enabled(self) -> list[T]:
        return [plugin for plugin in self._plugins.values() if plugin.is_enabled()]

    def names(self) -> list[str]:
        return list(self._plugins.keys())

    def status_summary(self) -> list[dict[str, Any]]:
        return [
            {"name": plugin.name, "enabled": plugin.is_enabled()}
            for plugin in self._plugins.values()
        ]


class PluginManager:
    """Explicit container grouping receiver, processor, and sender registries."""

    def __init__(self) -> None:
        self.receivers: PluginRegistry[ReceiverPlugin] = PluginRegistry("receiver")
        self.processors: PluginRegistry[ProcessorPlugin] = PluginRegistry("processor")
        self.senders: PluginRegistry[SenderPlugin] = PluginRegistry("sender")

    def register_receiver(self, plugin: ReceiverPlugin) -> None:
        self.receivers.register(plugin)

    def register_processor(self, plugin: ProcessorPlugin) -> None:
        self.processors.register(plugin)

    def register_sender(self, plugin: SenderPlugin) -> None:
        self.senders.register(plugin)

    def enabled_processors(self) -> list[ProcessorPlugin]:
        # Sort deterministically by priority first, then name for equal orders.
        return sorted(
            self.processors.enabled(),
            key=lambda plugin: (plugin.order, plugin.name),
        )

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "receivers": self.receivers.status_summary(),
            "processors": self.processors.status_summary(),
            "senders": self.senders.status_summary(),
        }

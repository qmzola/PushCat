import asyncio
import logging
from typing import Optional

from .models import DispatchReport, PushMessage, SendResult
from .plugins import SenderPlugin
from .registry import PluginManager

logger = logging.getLogger("core.pipeline")


class MessagePipeline:
    """Coordinates processor execution and concurrent outbound sender dispatch."""

    def __init__(self, plugins: PluginManager) -> None:
        self._plugins = plugins

    async def dispatch(self, message: PushMessage) -> DispatchReport:
        current, failure_report = await self._run_processors(message)
        if failure_report is not None:
            return failure_report
        assert current is not None

        unique_targets = list(dict.fromkeys(t for t in current.targets if t))
        if not unique_targets:
            logger.warning("消息 %s 未指定任何目标发送平台", current.message_id)
            return DispatchReport(message_id=current.message_id)

        results = await self._send_to_targets(current, unique_targets)
        return DispatchReport(message_id=current.message_id, results=results)

    async def _run_processors(
        self, message: PushMessage
    ) -> tuple[Optional[PushMessage], Optional[DispatchReport]]:
        current = message
        for processor in self._plugins.enabled_processors():
            try:
                next_message = await processor.process(current)
            except Exception as exc:
                logger.exception(
                    "消息处理器 '%s' 处理消息 %s 时发生异常",
                    processor.name,
                    current.message_id,
                )
                return None, DispatchReport(
                    message_id=current.message_id,
                    intercepted=True,
                    intercepted_by=processor.name,
                    results=[
                        SendResult(
                            platform=processor.name,
                            status="failed",
                            detail=f"处理器异常: {exc}",
                        )
                    ],
                )
            if next_message is None:
                logger.info(
                    "消息 %s 已被处理器 '%s' 拦截",
                    current.message_id,
                    processor.name,
                )
                return None, DispatchReport(
                    message_id=current.message_id,
                    intercepted=True,
                    intercepted_by=processor.name,
                )
            current = next_message
        return current, None

    async def _send_to_targets(
        self, message: PushMessage, targets: list[str]
    ) -> list[SendResult]:
        # Preserve target order while executing enabled senders concurrently.
        indexed_results: list[Optional[SendResult]] = [None] * len(targets)
        pending: list[tuple[int, SenderPlugin]] = []

        for idx, target in enumerate(targets):
            sender = self._plugins.senders.get(target)
            if sender is None:
                logger.warning("目标平台 '%s' 未注册发送插件", target)
                indexed_results[idx] = SendResult(
                    platform=target,
                    status="skipped",
                    detail="发送插件未注册",
                )
            elif not sender.is_enabled():
                logger.warning("目标平台 '%s' 处于禁用状态，已跳过发送", target)
                indexed_results[idx] = SendResult(
                    platform=target,
                    status="skipped",
                    detail="平台未启用",
                )
            else:
                pending.append((idx, sender))

        if pending:
            async_results = await asyncio.gather(
                *(self._safe_send(sender, message) for _, sender in pending)
            )
            for (idx, _), result in zip(pending, async_results):
                indexed_results[idx] = result

        return [res for res in indexed_results if res is not None]

    async def _safe_send(
        self, sender: SenderPlugin, message: PushMessage
    ) -> SendResult:
        try:
            return await sender.send(message)
        except Exception as exc:
            logger.exception(
                "发送插件 '%s' 推送消息 %s 时发生未捕获异常",
                sender.name,
                message.message_id,
            )
            return SendResult(
                platform=sender.name,
                status="failed",
                detail=f"发送插件异常: {exc}",
            )

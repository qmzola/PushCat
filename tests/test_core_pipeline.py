from typing import Optional

import pytest

from core import (
    MessagePipeline,
    PluginManager,
    ProcessorPlugin,
    PushMessage,
    ReceiverPlugin,
    SenderPlugin,
    SendResult,
)


class _DummyReceiver(ReceiverPlugin):
    def __init__(self, channel: str = "webhook", enabled: bool = True) -> None:
        self._name = channel
        self._enabled = enabled

    @property
    def name(self) -> str:
        return self._name

    def is_enabled(self) -> bool:
        return self._enabled

    def build_router(self, pipeline: MessagePipeline):  # pragma: no cover - tested in M3
        return None


class _TagProcessor(ProcessorPlugin):
    def __init__(self, proc_name: str, order: int, tag: str, enabled: bool = True) -> None:
        self._name = proc_name
        self.order = order
        self._tag = tag
        self._enabled = enabled

    @property
    def name(self) -> str:
        return self._name

    def is_enabled(self) -> bool:
        return self._enabled

    async def process(self, message: PushMessage) -> Optional[PushMessage]:
        trace = list(message.metadata.get("trace", []))
        trace.append(self._tag)
        return message.model_copy(
            update={
                "body": f"{message.body} [{self._tag}]",
                "metadata": {**message.metadata, "trace": trace},
            }
        )


class _DropProcessor(ProcessorPlugin):
    order = 5

    @property
    def name(self) -> str:
        return "dropper"

    async def process(self, message: PushMessage) -> Optional[PushMessage]:
        return None


class _BrokenProcessor(ProcessorPlugin):
    order = 1

    @property
    def name(self) -> str:
        return "broken_proc"

    async def process(self, message: PushMessage) -> Optional[PushMessage]:
        raise RuntimeError("boom in processor")


class _RecordingSender(SenderPlugin):
    def __init__(self, platform: str, enabled: bool = True, fail: bool = False) -> None:
        self._name = platform
        self._enabled = enabled
        self._fail = fail
        self.received: list[PushMessage] = []

    @property
    def name(self) -> str:
        return self._name

    def is_enabled(self) -> bool:
        return self._enabled

    async def send(self, message: PushMessage) -> SendResult:
        if self._fail:
            raise TimeoutError("simulated timeout")
        self.received.append(message)
        return SendResult(platform=self.name, status="success", detail="ok")


def test_registry_rejects_duplicates_and_summarizes_status():
    manager = PluginManager()
    manager.register_receiver(_DummyReceiver("webhook", enabled=True))
    with pytest.raises(ValueError, match="重复注册"):
        manager.register_receiver(_DummyReceiver("webhook"))

    manager.register_sender(_RecordingSender("DingTalk", enabled=True))
    manager.register_sender(_RecordingSender("Feishu", enabled=False))

    snap = manager.snapshot()
    assert snap["receivers"] == [{"name": "webhook", "enabled": True}]
    assert snap["senders"] == [
        {"name": "DingTalk", "enabled": True},
        {"name": "Feishu", "enabled": False},
    ]


@pytest.mark.asyncio
async def test_pipeline_runs_processors_in_order_and_dispatches_targets():
    manager = PluginManager()
    manager.register_processor(_TagProcessor("p_late", order=20, tag="second"))
    manager.register_processor(_TagProcessor("p_early", order=10, tag="first"))
    manager.register_processor(_TagProcessor("p_off", order=1, tag="disabled", enabled=False))

    dingtalk = _RecordingSender("DingTalk", enabled=True)
    disabled_sender = _RecordingSender("Email", enabled=False)
    manager.register_sender(dingtalk)
    manager.register_sender(disabled_sender)

    pipeline = MessagePipeline(manager)
    msg = PushMessage(
        source="webhook",
        sender="ci",
        title="Build",
        body="hello",
        targets=["DingTalk", "DingTalk", "Email", "MissingPlatform"],
    )

    report = await pipeline.dispatch(msg)

    assert report.intercepted is False
    assert report.has_failures is False
    assert report.succeeded_count == 1
    assert len(dingtalk.received) == 1  # deduplicated
    assert dingtalk.received[0].metadata["trace"] == ["first", "second"]
    assert dingtalk.received[0].body == "hello [first] [second]"
    assert len(disabled_sender.received) == 0

    statuses = {r.platform: r.status for r in report.results}
    assert statuses == {
        "DingTalk": "success",
        "Email": "skipped",
        "MissingPlatform": "skipped",
    }


@pytest.mark.asyncio
async def test_pipeline_stops_when_processor_intercepts():
    manager = PluginManager()
    sender = _RecordingSender("DingTalk", enabled=True)
    manager.register_processor(_DropProcessor())
    manager.register_sender(sender)

    pipeline = MessagePipeline(manager)
    report = await pipeline.dispatch(
        PushMessage(source="webhook", body="ignore me", targets=["DingTalk"])
    )

    assert report.intercepted is True
    assert report.intercepted_by == "dropper"
    assert report.results == []
    assert sender.received == []


@pytest.mark.asyncio
async def test_pipeline_isolates_processor_and_sender_failures():
    # Processor failure blocks dispatch safely
    manager_bad_proc = PluginManager()
    sender = _RecordingSender("DingTalk", enabled=True)
    manager_bad_proc.register_processor(_BrokenProcessor())
    manager_bad_proc.register_sender(sender)

    report_proc = await MessagePipeline(manager_bad_proc).dispatch(
        PushMessage(source="webhook", body="test", targets=["DingTalk"])
    )
    assert report_proc.intercepted is True
    assert report_proc.has_failures is True
    assert sender.received == []

    # One broken sender does not prevent other targets from succeeding
    manager_senders = PluginManager()
    bad_sender = _RecordingSender("BadPlat", enabled=True, fail=True)
    good_sender = _RecordingSender("DingTalk", enabled=True)
    manager_senders.register_sender(bad_sender)
    manager_senders.register_sender(good_sender)

    report_send = await MessagePipeline(manager_senders).dispatch(
        PushMessage(source="webhook", body="test", targets=["BadPlat", "DingTalk"])
    )
    assert report_send.has_failures is True
    assert report_send.succeeded_count == 1
    assert len(good_sender.received) == 1

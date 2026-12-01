import pytest

from core.models import PushMessage
from msgedit import NormalizeMessageProcessor


@pytest.mark.asyncio
async def test_normalize_processor_trims_and_deduplicates():
    proc = NormalizeMessageProcessor()
    msg = PushMessage(
        source="webhook",
        title="  Alert  ",
        body="  Disk almost full  ",
        targets=[" DingTalk ", "DingTalk", "", "Feishu"],
    )
    out = await proc.process(msg)
    assert out is not None
    assert out.title == "Alert"
    assert out.body == "Disk almost full"
    assert out.targets == ["DingTalk", "Feishu"]


@pytest.mark.asyncio
async def test_normalize_processor_intercepts_blank_message():
    proc = NormalizeMessageProcessor()
    msg = PushMessage(source="webhook", title="   ", body=" \n\t ", targets=["DingTalk"])
    assert await proc.process(msg) is None

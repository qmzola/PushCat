from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field

SendStatus = Literal["success", "skipped", "failed"]


class PushMessage(BaseModel):
    """Canonical internal message passed between receivers, processors, and senders."""

    message_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    source: str
    sender: str = "unknown"
    title: str = ""
    body: str
    msg_type: str = "text"
    targets: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SendResult(BaseModel):
    """Outcome of dispatching a message to a single target sender plugin."""

    platform: str
    status: SendStatus
    detail: str = ""
    error_code: Optional[str] = None


class DispatchReport(BaseModel):
    """Aggregated outcome returned by MessagePipeline.dispatch()."""

    message_id: str
    intercepted: bool = False
    intercepted_by: Optional[str] = None
    results: list[SendResult] = Field(default_factory=list)

    @property
    def has_failures(self) -> bool:
        return any(item.status == "failed" for item in self.results)

    @property
    def succeeded_count(self) -> int:
        return sum(1 for item in self.results if item.status == "success")

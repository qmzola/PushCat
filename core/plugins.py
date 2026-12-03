from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Optional

from .models import PushMessage, SendResult

if TYPE_CHECKING:
    from fastapi import APIRouter

    from .pipeline import MessagePipeline


class ReceiverPlugin(ABC):
    """Extension point for inbound channels that translate requests into PushMessage."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique channel identifier (used as route segment and message source)."""

    def is_enabled(self) -> bool:
        return True

    @abstractmethod
    def build_router(self, pipeline: "MessagePipeline") -> "APIRouter":
        """Build the FastAPI router bound to the given dispatch pipeline."""


class ProcessorPlugin(ABC):
    """Extension point for transforming, routing, or filtering PushMessage objects."""

    order: int = 100

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique processor identifier."""

    def is_enabled(self) -> bool:
        return True

    @abstractmethod
    async def process(self, message: PushMessage) -> Optional[PushMessage]:
        """Return updated message to continue, or None to stop propagation."""


class SenderPlugin(ABC):
    """Extension point for outbound notification platforms."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique platform identifier matching PushMessage.targets entries."""

    def is_enabled(self) -> bool:
        return True

    @abstractmethod
    async def send(self, message: PushMessage) -> SendResult:
        """Deliver the canonical PushMessage and report structured status."""

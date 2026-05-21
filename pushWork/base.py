from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


class Message(BaseModel):
    sender: str
    time: str
    token: str
    platform: list[str]
    message: Any


class SenderPlugin(ABC):

    @property
    @abstractmethod
    def platform_name(self) -> str:
        ...

    @abstractmethod
    def is_enabled(self) -> bool:
        ...

    @abstractmethod
    def push(self, message: Message) -> None:
        ...

from abc import ABC, abstractmethod

from fastapi import APIRouter


class ReceiverPlugin(ABC):

    @property
    @abstractmethod
    def channel_name(self) -> str:
        ...

    @abstractmethod
    def is_enabled(self) -> bool:
        ...

    @abstractmethod
    def get_router(self) -> APIRouter:
        ...

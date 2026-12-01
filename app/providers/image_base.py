from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ImageResult:
    data: bytes
    provider: str
    model: str
    request_id: str | None


class ImageProvider(ABC):
    @abstractmethod
    async def generate(self, prompt: str, references: list[bytes]) -> ImageResult: ...


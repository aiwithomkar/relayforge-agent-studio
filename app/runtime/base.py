from __future__ import annotations

from abc import ABC, abstractmethod


class AgentRuntime(ABC):
    @abstractmethod
    async def execute(self, role: str, task: str, packet: dict) -> dict: ...


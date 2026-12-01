from __future__ import annotations

import asyncio

from app.runtime.base import AgentRuntime


class FakeAgentRuntime(AgentRuntime):
    async def execute(self, role: str, task: str, packet: dict) -> dict:
        await asyncio.sleep(0.08)
        return {
            "schemaVersion": 1,
            "status": "succeeded",
            "summary": f"{role} completed its bounded fixture task.",
            "artifact_ids": [],
            "evidence_ids": [],
            "validation_ids": [],
            "changeset_id": None,
            "warnings": [],
            "blockers": [],
            "suggested_next_tasks": [],
        }


from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StrictV1(StrictModel):
    schemaVersion: Literal[1] = 1


class ManualBriefV1(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    topic: str | None = Field(default=None, min_length=1, max_length=2000)
    transcript: str | None = Field(default=None, min_length=1, max_length=12000)
    channel_label: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def topic_or_transcript(self):
        if not self.topic and not self.transcript:
            raise ValueError("manual brief requires topic or transcript")
        return self


class RunCreateRequestV1(StrictV1):
    workflow_key: Literal["thumbgen-v1"]
    input_mode: Literal["golden_preset", "manual"]
    preset_id: str | None = None
    agent_runtime: Literal["fixture", "managed"]
    manual_brief: ManualBriefV1 | None = None
    reference_ids: list[str] = Field(default_factory=list, max_length=24)
    style_analyzer_provider: Literal["auto", "openai", "gemini"] = "auto"
    image_provider: Literal["auto", "openai", "gemini", "fixture"] = "auto"
    thumbnail_text_mode: Literal["integrated_model_text", "deterministic_overlay"] = "integrated_model_text"

    @model_validator(mode="after")
    def source_contract(self):
        if self.input_mode == "golden_preset":
            if self.preset_id != "preset_quick_commerce_001" or self.manual_brief is not None:
                raise ValueError("golden_preset requires the supported preset only")
        elif self.manual_brief is None or self.preset_id is not None:
            raise ValueError("manual input requires only manual_brief")
        if len(self.reference_ids) != len(set(self.reference_ids)):
            raise ValueError("reference_ids must be unique")
        return self


class UnlockRequestV1(StrictV1):
    demo_access_token: str = Field(min_length=16, max_length=256)


class ReplayCreateRequestV1(StrictV1):
    playback_policy: Literal["original_timing", "accelerated"] = "accelerated"


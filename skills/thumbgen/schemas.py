from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    AwareDatetime,
    AfterValidator,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OpaqueId = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z]+_[A-Za-z0-9_-]+$", min_length=5),
]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]

def require_portable_relative_path(value: str):
    if value.startswith("/") or "\\" in value or ":" in value:
        raise ValueError("path must be portable POSIX-relative")
    segments = value.split("/")
    if any(segment in {"", ".", ".."} for segment in segments):
        raise ValueError("path cannot contain empty, dot, or parent segments")
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", segment) for segment in segments):
        raise ValueError("path contains a non-portable segment")
    return value


RelativePath = Annotated[
    str,
    StringConstraints(min_length=1, max_length=240),
    AfterValidator(require_portable_relative_path),
]
StableReferenceTag = Annotated[
    str,
    StringConstraints(pattern=r"^@ref:[a-z0-9][a-z0-9-]*$", min_length=7, max_length=80),
]
ReferenceUri = Annotated[
    str,
    StringConstraints(pattern=r"^reference://[a-z]+_[A-Za-z0-9_-]+$"),
]
Score100 = Annotated[int, Field(ge=0, le=100)]


def parse_wire_datetime(value):
    if isinstance(value, str):
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            return datetime.fromisoformat(normalized)
        except ValueError as error:
            raise ValueError("timestamp must be ISO 8601") from error
    return value


def require_utc(value: AwareDatetime):
    if value.utcoffset() != timedelta(0):
        raise ValueError("timestamp must use UTC")
    return value


UtcDateTime = Annotated[
    AwareDatetime,
    BeforeValidator(parse_wire_datetime),
    AfterValidator(require_utc),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        populate_by_name=True,
        str_strip_whitespace=True,
        validate_assignment=True,
        frozen=True,
    )

class StrictV1(StrictModel):
    schema_version: Literal[1] = Field(alias="schemaVersion")


class EtlVideoV1(StrictModel):
    video_id: NonEmpty
    title: NonEmpty
    published_at: UtcDateTime
    thumbnail_reference_id: OpaqueId
    transcript_artifact_id: OpaqueId | None = None
    view_count: int | None = Field(default=None, ge=0)


class EtlSnapshotV1(StrictV1):
    snapshot_id: OpaqueId
    channel_id: NonEmpty
    channel_name: NonEmpty
    captured_at: UtcDateTime
    videos: list[EtlVideoV1] = Field(min_length=1, max_length=30)
    topic_artifact_id: OpaqueId
    source_evidence_ids: list[OpaqueId] = Field(min_length=1)
    topic_content_sha256: Sha256
    input_manifest_sha256: Sha256
    warnings: list[NonEmpty] = Field(default_factory=list)

    @field_validator("videos")
    @classmethod
    def unique_video_ids(cls, videos: list[EtlVideoV1]):
        ids = [video.video_id for video in videos]
        if len(ids) != len(set(ids)):
            raise ValueError("video_id values must be unique")
        return videos


class ObservedRuleV1(StrictModel):
    key: NonEmpty
    statement: NonEmpty
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[OpaqueId] = Field(min_length=1)


class LayoutTemplateV1(StrictModel):
    key: NonEmpty
    subject_slots: int = Field(ge=0, le=4)
    subject_positions: list[NonEmpty] = Field(min_length=1, max_length=4)
    text_zone: NonEmpty
    background_recipe: NonEmpty
    evidence_ids: list[OpaqueId] = Field(min_length=1)


class VisualDnaV1(StrictV1):
    channel_id: NonEmpty
    source_etl_artifact_id: OpaqueId
    channel_format: Literal[
        "podcast_interview",
        "news_commentary",
        "education_explainer",
        "tech_product",
        "entertainment",
        "faceless_story",
        "mixed",
    ]
    palette: list[HexColor] = Field(min_length=2, max_length=8)
    energy_level: int = Field(ge=1, le=5)
    subject_treatment: list[NonEmpty] = Field(min_length=1, max_length=8)
    layout_templates: list[LayoutTemplateV1] = Field(min_length=1, max_length=8)
    typography_zones: list[NonEmpty] = Field(min_length=1, max_length=6)
    graphic_elements: list[NonEmpty] = Field(default_factory=list, max_length=12)
    scroll_stopper: NonEmpty
    rules: list[ObservedRuleV1] = Field(min_length=1, max_length=30)
    warnings: list[NonEmpty] = Field(default_factory=list)


ReferenceRole = Literal["identity", "style", "topic"]


class GoalContractV1(StrictV1):
    run_id: OpaqueId
    workflow_key: Literal["thumbgen-v1"]
    normalized_goal: NonEmpty
    acceptance_criteria: list[NonEmpty] = Field(min_length=1, max_length=20)
    required_reference_roles: list[ReferenceRole] = Field(min_length=1, max_length=3)
    source_etl_artifact_id: OpaqueId
    source_manifest_sha256: Sha256
    warnings: list[NonEmpty] = Field(default_factory=list)

    @field_validator("required_reference_roles")
    @classmethod
    def exact_d0_roles(cls, roles: list[ReferenceRole]):
        if roles != ["identity", "style", "topic"]:
            raise ValueError("thumbgen-v1 requires identity, style, topic in canonical order")
        return roles


class ReferenceItemV1(StrictModel):
    reference_id: OpaqueId
    tag: StableReferenceTag
    role: ReferenceRole
    label: NonEmpty
    subject_role: NonEmpty | None = None
    intended_use: NonEmpty
    forbidden_uses: list[NonEmpty] = Field(default_factory=list, max_length=12)
    order_index: int = Field(ge=0)
    priority: int = Field(default=50, ge=0, le=100)
    source_uri: ReferenceUri
    mime_type: NonEmpty
    size_bytes: int = Field(ge=1, le=10_485_760)
    width: int = Field(ge=1, le=8192)
    height: int = Field(ge=1, le=8192)
    content_sha256: Sha256
    trust_class: Literal["user", "first_party", "third_party", "generated"]
    license_status: Literal["owned", "licensed", "public", "unknown"]
    consent_status: Literal["confirmed", "not_required", "unknown"]
    public_demo_allowed: bool
    evidence_ids: list[OpaqueId] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_reference_metadata(self):
        if self.source_uri != f"reference://{self.reference_id}":
            raise ValueError("source_uri must be the logical URI for reference_id")
        if self.role == "identity" and not self.subject_role:
            raise ValueError("identity reference requires subject_role")
        if self.role != "identity" and self.subject_role is not None:
            raise ValueError("only identity references may have subject_role")
        if self.public_demo_allowed and (
            self.license_status == "unknown" or self.consent_status == "unknown"
        ):
            raise ValueError("unknown rights or consent cannot be public-demo allowed")
        return self


class ReferenceManifestV1(StrictV1):
    source_etl_artifact_id: OpaqueId
    references: list[ReferenceItemV1] = Field(min_length=1, max_length=24)
    reference_order: list[OpaqueId] = Field(min_length=1, max_length=24)
    missing_required_roles: list[ReferenceRole] = Field(default_factory=list)
    warnings: list[NonEmpty] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_order(self):
        by_id = {item.reference_id: item for item in self.references}
        if len(by_id) != len(self.references):
            raise ValueError("reference_id values must be unique")
        tags = [item.tag for item in self.references]
        if len(tags) != len(set(tags)):
            raise ValueError("reference tags must be unique")
        if len(self.reference_order) != len(set(self.reference_order)):
            raise ValueError("reference_order must not contain duplicates")
        if set(self.reference_order) != set(by_id):
            raise ValueError("reference_order must contain every reference exactly once")
        ordered = [by_id[reference_id] for reference_id in self.reference_order]
        if [item.order_index for item in ordered] != list(range(len(ordered))):
            raise ValueError("order_index must be contiguous and match reference_order")
        rank = {"identity": 0, "style": 1, "topic": 2}
        ranks = [rank[item.role] for item in ordered]
        if ranks != sorted(ranks):
            raise ValueError("reference order must be identity, then style, then topic")
        present_roles = {item.role for item in self.references}
        if present_roles != {"identity", "style", "topic"}:
            raise ValueError("thumbgen-v1 requires identity, style, and topic references")
        if self.missing_required_roles:
            raise ValueError("a publishable D0 manifest cannot report missing required roles")
        return self


class RejectedFormatV1(StrictModel):
    format: NonEmpty
    reason: NonEmpty


class FormatDecisionV1(StrictV1):
    source_etl_artifact_id: OpaqueId
    selected_format: Literal[
        "podcast_interview",
        "news_commentary",
        "education_explainer",
        "tech_product",
        "entertainment",
        "faceless_story",
        "custom",
    ]
    proposed_layout_key: NonEmpty
    rationale: NonEmpty
    topic_fit: NonEmpty
    evidence_ids: list[OpaqueId] = Field(min_length=1)
    rejected_alternatives: list[RejectedFormatV1] = Field(min_length=1, max_length=6)
    warnings: list[NonEmpty] = Field(default_factory=list)


class ReferenceUseV1(StrictModel):
    reference_id: OpaqueId
    use: NonEmpty
    forbidden_uses: list[NonEmpty] = Field(default_factory=list)


class CreativeBriefV1(StrictV1):
    topic: NonEmpty
    source_visual_dna_artifact_id: OpaqueId
    source_reference_manifest_artifact_id: OpaqueId
    source_format_decision_artifact_id: OpaqueId
    selected_format: NonEmpty
    concept: NonEmpty
    emotional_hook: NonEmpty
    subject_hierarchy: list[NonEmpty] = Field(min_length=1, max_length=5)
    scene_metaphor: NonEmpty
    composition: NonEmpty
    reserved_typography_zone: NonEmpty
    reference_usage: list[ReferenceUseV1] = Field(min_length=1)
    prohibited_elements: list[NonEmpty] = Field(default_factory=list)
    production_risks: list[NonEmpty] = Field(default_factory=list)
    evidence_ids: list[OpaqueId] = Field(min_length=1)


class ExcludedProviderReferenceV1(StrictModel):
    reference_id: OpaqueId
    reason: NonEmpty


class GenerationRequestV1(StrictV1):
    provider: Literal["openai", "google_gemini"]
    model: NonEmpty
    action: Literal["edit", "reference_generate"] = "edit"
    quality: Literal["low", "medium", "high", "auto"] = "auto"
    size: Literal[
        "auto",
        "1024x1024",
        "1536x1024",
        "1024x1536",
        "2048x1152",
        "3840x2160",
    ] = "2048x1152"
    output_format: Literal["png", "jpeg", "webp"] = "png"
    image_count: Literal[1] = 1
    text_mode: Literal["integrated_model_text", "pillow_overlay"] = "integrated_model_text"
    source_creative_brief_artifact_id: OpaqueId
    source_prompt_artifact_id: OpaqueId
    source_typography_artifact_id: OpaqueId
    source_reference_manifest_artifact_id: OpaqueId
    ordered_reference_ids: list[OpaqueId] = Field(min_length=1, max_length=24)
    provider_input_reference_ids: list[OpaqueId] = Field(min_length=1, max_length=24)
    excluded_provider_references: list[ExcludedProviderReferenceV1] = Field(default_factory=list)
    negative_constraints: list[NonEmpty] = Field(default_factory=list)
    target_width: int = Field(default=1280, ge=1280, le=4096)
    target_height: int = Field(default=720, ge=720, le=4096)

    @model_validator(mode="after")
    def validate_delivery_ratio(self):
        if self.target_width * 9 != self.target_height * 16:
            raise ValueError("delivery target must be exactly 16:9")
        if len(self.ordered_reference_ids) != len(set(self.ordered_reference_ids)):
            raise ValueError("ordered_reference_ids must be unique")
        if len(self.provider_input_reference_ids) != len(set(self.provider_input_reference_ids)):
            raise ValueError("provider_input_reference_ids must be unique")
        if any(ref not in self.ordered_reference_ids for ref in self.provider_input_reference_ids):
            raise ValueError("provider inputs must come from the ordered reference manifest")
        expected_subsequence = [
            ref for ref in self.ordered_reference_ids if ref in set(self.provider_input_reference_ids)
        ]
        if expected_subsequence != self.provider_input_reference_ids:
            raise ValueError("provider input references must preserve manifest relative order")
        excluded_ids = [item.reference_id for item in self.excluded_provider_references]
        if len(excluded_ids) != len(set(excluded_ids)):
            raise ValueError("excluded provider reference IDs must be unique")
        if set(excluded_ids) != set(self.ordered_reference_ids) - set(self.provider_input_reference_ids):
            raise ValueError("every non-provider reference requires one exclusion reason")
        return self


class GenerationMetadataV1(StrictV1):
    runtime_provider: Literal["fake", "openai", "google_gemini", "cache"]
    model: NonEmpty
    action: Literal["edit", "reference_generate"] = "edit"
    text_mode: Literal["integrated_model_text", "pillow_overlay"]
    input_fingerprint_sha256: Sha256
    provider_request_id: NonEmpty | None = None
    cached_source_run_id: OpaqueId | None = None
    cached_source_artifact_id: OpaqueId | None = None
    cached_source_sha256: Sha256 | None = None
    cached_source_generation_request_artifact_id: OpaqueId | None = None
    cached_source_generation_metadata_artifact_id: OpaqueId | None = None
    cached_source_origin: Literal["managed_live_openai", "managed_live_gemini"] | None = None
    ordered_reference_ids: list[OpaqueId] = Field(min_length=1, max_length=24)
    provider_input_reference_ids: list[OpaqueId] = Field(min_length=1, max_length=24)
    attempted_http_calls: int = Field(ge=0, le=2)
    latency_ms: int = Field(ge=0)
    output_mime_type: NonEmpty
    output_size_bytes: int = Field(ge=1)
    created_at: UtcDateTime
    warnings: list[NonEmpty] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_runtime_provenance(self):
        if self.runtime_provider == "cache":
            if (
                self.cached_source_run_id is None
                or self.cached_source_artifact_id is None
                or self.cached_source_sha256 is None
                or self.cached_source_generation_request_artifact_id is None
                or self.cached_source_generation_metadata_artifact_id is None
                or self.cached_source_origin is None
                or self.attempted_http_calls != 0
            ):
                raise ValueError("cache runtime requires source run/artifact/hash and zero HTTP calls")
            if self.provider_request_id is not None:
                raise ValueError("cache runtime cannot claim a provider request ID")
        elif any(
            value is not None
            for value in (
                self.cached_source_run_id,
                self.cached_source_artifact_id,
                self.cached_source_sha256,
                self.cached_source_generation_request_artifact_id,
                self.cached_source_generation_metadata_artifact_id,
                self.cached_source_origin,
            )
        ):
            raise ValueError("only cache runtime may name cached source provenance")
        return self


class TypographySpecV1(StrictV1):
    source_creative_brief_artifact_id: OpaqueId
    exact_headline: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40)]
    lines: list[NonEmpty] = Field(min_length=1, max_length=3)
    case: Literal["upper", "title", "sentence", "mixed"]
    font_characteristics: list[NonEmpty] = Field(min_length=1, max_length=6)
    fill_color: HexColor
    stroke_color: HexColor
    stroke_width_px: int = Field(ge=0, le=24)
    backplate: NonEmpty | None = None
    placement_zone: NonEmpty
    alignment: Literal["left", "center", "right"]
    render_mode: Literal["integrated_model_text", "pillow_overlay"] = "integrated_model_text"
    fallback_font_family: NonEmpty
    require_exactly_once: Literal[True] = True
    allow_other_text: Literal[False] = False

    @model_validator(mode="after")
    def validate_lines(self):
        normalize = lambda value: " ".join(value.split()).casefold()
        if normalize(" ".join(self.lines)) != normalize(self.exact_headline):
            raise ValueError("lines must reproduce exact_headline")
        return self


QualityCheckName = Literal[
    "decoded_image",
    "mime_type",
    "min_dimensions",
    "aspect_ratio_16_9",
    "exact_headline",
    "text_safe_zone",
    "reference_order",
]

CORE_QUALITY_CHECKS = {
    "decoded_image",
    "mime_type",
    "min_dimensions",
    "aspect_ratio_16_9",
    "exact_headline",
    "text_safe_zone",
    "reference_order",
}


class DeterministicCheckV1(StrictModel):
    name: QualityCheckName
    status: Literal["pass", "warn", "fail", "skipped"]
    required: bool
    observed: NonEmpty
    evidence_ids: list[OpaqueId] = Field(default_factory=list)


class DeterministicChecksV1(StrictV1):
    candidate_image_artifact_id: OpaqueId
    checks: list[DeterministicCheckV1] = Field(min_length=1)
    all_required_passed: bool
    created_at: UtcDateTime

    @model_validator(mode="after")
    def validate_summary(self):
        names = [check.name for check in self.checks]
        if len(names) != len(set(names)):
            raise ValueError("deterministic check names must be unique")
        missing = CORE_QUALITY_CHECKS - set(names)
        if missing:
            raise ValueError(f"deterministic checks are missing core checks: {sorted(missing)}")
        if any(not check.required for check in self.checks if check.name in CORE_QUALITY_CHECKS):
            raise ValueError("every core deterministic check must be required")
        observed = all(check.status == "pass" for check in self.checks if check.required)
        if self.all_required_passed != observed:
            raise ValueError("all_required_passed must match required check statuses")
        return self


class QualityScoresV1(StrictModel):
    overall: Score100
    style_match: Score100
    composition: Score100
    subject_quality: Score100
    typography: Score100
    mobile_readability: Score100
    identity_confidence: Score100


class QualityReportV1(StrictV1):
    final_image_artifact_id: OpaqueId
    source_reference_manifest_artifact_id: OpaqueId
    deterministic_checks: list[DeterministicCheckV1] = Field(min_length=1)
    scores: QualityScoresV1
    decision: Literal["pass", "needs_review", "fail"]
    issues: list[NonEmpty] = Field(default_factory=list)
    required_failures: list[NonEmpty] = Field(default_factory=list)
    recommended_fix: NonEmpty | None = None
    repair_kind: Literal["none", "typography", "image"] = "none"
    repair_number: int = Field(default=0, ge=0, le=1)
    evidence_ids: list[OpaqueId] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_decision(self):
        names = [check.name for check in self.deterministic_checks]
        if len(names) != len(set(names)):
            raise ValueError("deterministic check names must be unique")
        missing = CORE_QUALITY_CHECKS - set(names)
        if missing:
            raise ValueError(f"quality report is missing core checks: {sorted(missing)}")
        if any(
            not check.required
            for check in self.deterministic_checks
            if check.name in CORE_QUALITY_CHECKS
        ):
            raise ValueError("every core quality check must be required")
        failed_required = [
            check.name
            for check in self.deterministic_checks
            if check.required and check.status == "fail"
        ]
        nonpassing_required = [
            check.name
            for check in self.deterministic_checks
            if check.required and check.status != "pass"
        ]
        if set(failed_required) != set(self.required_failures):
            raise ValueError("required_failures must match failed required checks")
        if failed_required and self.decision != "fail":
            raise ValueError("a failed required check forces decision=fail")
        if self.decision == "pass" and nonpassing_required:
            raise ValueError("every required check must pass for decision=pass")
        pass_thresholds = {
            "overall": 75,
            "composition": 70,
            "typography": 75,
            "mobile_readability": 75,
        }
        below_threshold = [
            name
            for name, minimum in pass_thresholds.items()
            if getattr(self.scores, name) < minimum
        ]
        if self.decision == "pass" and below_threshold:
            raise ValueError(
                f"decision=pass does not meet score thresholds: {below_threshold}"
            )
        if self.repair_kind != "none" and not self.recommended_fix:
            raise ValueError("a repair recommendation requires recommended_fix")
        return self


class RepairRecordV1(StrictV1):
    source_quality_report_artifact_id: OpaqueId
    performed: bool
    repair_kind: Literal["none", "typography", "image"]
    repair_number: int = Field(ge=0, le=1)
    reason: NonEmpty
    source_image_artifact_id: OpaqueId
    final_image_artifact_id: OpaqueId
    final_quality_report_artifact_id: OpaqueId
    provider_calls_used: int = Field(ge=0, le=1)
    deterministic_checks_artifact_id: OpaqueId
    created_at: UtcDateTime

    @model_validator(mode="after")
    def validate_repair(self):
        if self.performed != (self.repair_kind != "none"):
            raise ValueError("performed must match repair_kind")
        if self.performed != (self.repair_number == 1):
            raise ValueError("performed must match repair_number")
        if self.repair_kind != "image" and self.provider_calls_used != 0:
            raise ValueError("only an image repair may use the image provider")
        return self


class LessonV1(StrictModel):
    statement: NonEmpty
    verified: bool
    evidence_ids: list[OpaqueId] = Field(default_factory=list)


class HumanFeedbackV1(StrictModel):
    rating: int = Field(ge=1, le=5)
    notes: NonEmpty | None = None
    tags: list[NonEmpty] = Field(default_factory=list)


class LearningEntryV1(StrictV1):
    run_id: OpaqueId
    workflow_version: NonEmpty
    final_image_artifact_id: OpaqueId
    quality_report_artifact_id: OpaqueId
    prompt_artifact_id: OpaqueId
    reference_manifest_artifact_id: OpaqueId
    outcome: Literal["success", "partial", "needs_review", "failure"]
    lessons: list[LessonV1] = Field(min_length=1)
    next_experiments: list[NonEmpty] = Field(default_factory=list, max_length=8)
    human_feedback: HumanFeedbackV1 | None = None
    created_at: UtcDateTime


class AgentResultV1(StrictV1):
    status: Literal["succeeded", "blocked", "failed"]
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    artifact_ids: list[OpaqueId] = Field(default_factory=list)
    evidence_ids: list[OpaqueId] = Field(default_factory=list)
    validation_ids: list[OpaqueId] = Field(default_factory=list)
    changeset_id: OpaqueId | None = None
    warnings: list[NonEmpty] = Field(default_factory=list)
    blockers: list[NonEmpty] = Field(default_factory=list)
    suggested_next_tasks: list[NonEmpty] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_status(self):
        if self.status == "succeeded" and self.blockers:
            raise ValueError("a succeeded result cannot have blockers")
        if self.status == "blocked" and not self.blockers:
            raise ValueError("a blocked result requires at least one blocker")
        return self


TaskKind = Literal["agent", "tool", "join", "deterministic", "controller"]


class WorkflowTaskSpecV1(StrictModel):
    task_key: NonEmpty = Field(alias="taskKey")
    label: NonEmpty
    kind: TaskKind
    agent_path: NonEmpty | None = Field(alias="agentPath")
    depends_on: list[NonEmpty] = Field(default_factory=list, alias="dependsOn")
    allowed_tools: list[NonEmpty] = Field(default_factory=list, alias="allowedTools")
    input_schemas: list[NonEmpty] = Field(default_factory=list, alias="inputSchemas")
    result_schema: NonEmpty | None = Field(alias="resultSchema")
    output_logical_names: list[NonEmpty] = Field(
        default_factory=list,
        alias="outputLogicalNames",
    )
    output_schemas: dict[NonEmpty, NonEmpty | None] = Field(alias="outputSchemas")
    max_attempts: int = Field(ge=1, le=3, alias="maxAttempts")
    required: bool

    @model_validator(mode="after")
    def validate_executor(self):
        if self.kind == "agent" and not self.agent_path:
            raise ValueError("agent task requires agentPath")
        if self.kind != "agent" and self.agent_path is not None:
            raise ValueError("non-agent task cannot have agentPath")
        if self.kind == "agent" and self.result_schema != "agent_result.v1":
            raise ValueError("every agent task must return agent_result.v1")
        if self.kind != "agent" and self.result_schema is not None:
            raise ValueError("non-agent task cannot declare an agent result schema")
        if set(self.output_schemas) != set(self.output_logical_names):
            raise ValueError("outputSchemas keys must exactly match outputLogicalNames")
        for logical_name, schema_key in self.output_schemas.items():
            if logical_name.endswith(".json") and schema_key is None:
                raise ValueError("every JSON task output requires a schema key")
            if not logical_name.endswith(".json") and schema_key is not None:
                raise ValueError("non-JSON task outputs must not declare a JSON schema")
        return self


class WorkflowRepairPolicyV1(StrictModel):
    workflow_repair_maximum: Literal[1] = Field(alias="workflowRepairMaximum")
    image_or_typography_repair_maximum: Literal[1] = Field(
        alias="imageOrTypographyRepairMaximum"
    )
    schema_repair_does_not_consume_workflow_repair: Literal[True] = Field(
        alias="schemaRepairDoesNotConsumeWorkflowRepair"
    )
    provider_retry_does_not_consume_workflow_repair: Literal[True] = Field(
        alias="providerRetryDoesNotConsumeWorkflowRepair"
    )
    repair_must_match_failed_gate: Literal[True] = Field(
        alias="repairMustMatchFailedGate"
    )


class WorkflowCompletionPolicyV1(StrictModel):
    required_task_status: Literal["SUCCEEDED"] = Field(alias="requiredTaskStatus")
    required_schemas_must_validate: Literal[True] = Field(
        alias="requiredSchemasMustValidate"
    )
    required_artifacts_must_verify: Literal[True] = Field(
        alias="requiredArtifactsMustVerify"
    )
    required_quality_checks_must_pass: Literal[True] = Field(
        alias="requiredQualityChecksMustPass"
    )
    bundle_must_verify: Literal[True] = Field(alias="bundleMustVerify")


class WorkflowSpecV1(StrictV1):
    workflow_key: NonEmpty = Field(alias="workflowKey")
    display_name: NonEmpty = Field(alias="displayName")
    root_agent_path: Literal["/root"] = Field(alias="rootAgentPath")
    max_concurrent_specialists: int = Field(ge=1, le=3, alias="maxConcurrentSpecialists")
    required_full_agent_count: Literal[9] = Field(alias="requiredFullAgentCount")
    tasks: list[WorkflowTaskSpecV1] = Field(min_length=1, max_length=64)
    repair_policy: WorkflowRepairPolicyV1 = Field(alias="repairPolicy")
    completion_policy: WorkflowCompletionPolicyV1 = Field(alias="completionPolicy")

    @model_validator(mode="after")
    def validate_graph(self):
        by_key = {task.task_key: task for task in self.tasks}
        if len(by_key) != len(self.tasks):
            raise ValueError("workflow task keys must be unique")

        for task in self.tasks:
            missing = set(task.depends_on) - set(by_key)
            if missing:
                raise ValueError(
                    f"task {task.task_key} has unknown dependencies: {sorted(missing)}"
                )
            if task.task_key in task.depends_on:
                raise ValueError(f"task {task.task_key} cannot depend on itself")

        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(task_key: str):
            if task_key in visiting:
                raise ValueError("workflow graph must be acyclic")
            if task_key in visited:
                return
            visiting.add(task_key)
            for dependency in by_key[task_key].depends_on:
                visit(dependency)
            visiting.remove(task_key)
            visited.add(task_key)

        for task_key in by_key:
            visit(task_key)

        agent_paths = [
            task.agent_path for task in self.tasks if task.kind == "agent"
        ]
        if len(set(agent_paths)) != self.required_full_agent_count:
            raise ValueError("workflow must contain exactly nine unique agent paths")
        if agent_paths.count(self.root_agent_path) != 2:
            raise ValueError("root must have exactly two turns under one execution record")
        for path in set(agent_paths) - {self.root_agent_path}:
            if agent_paths.count(path) != 1:
                raise ValueError("each specialist path must appear exactly once")
        return self


class BundleEntryV1(StrictModel):
    artifact_id: OpaqueId
    logical_name: NonEmpty
    version: int = Field(ge=1)
    relative_path: RelativePath
    mime_type: NonEmpty
    payload_schema: NonEmpty | None = None
    payload_schema_version: int | None = Field(default=None, ge=1)
    sha256: Sha256
    size_bytes: int = Field(ge=0)
    required: bool

    @field_validator("relative_path")
    @classmethod
    def safe_relative_path(cls, value: str):
        normalized = value.replace("\\", "/")
        if normalized.startswith("/") or ".." in normalized.split("/"):
            raise ValueError("relative_path must stay inside the bundle")
        return normalized

    @model_validator(mode="after")
    def validate_payload_schema(self):
        structured = self.mime_type == "application/json"
        if structured != (self.payload_schema is not None):
            raise ValueError("JSON entries require payload_schema; non-JSON entries must omit it")
        if structured != (self.payload_schema_version is not None):
            raise ValueError("JSON entries require payload_schema_version")
        return self


REQUIRED_FINAL_LOGICAL_NAMES = {
    "etl_snapshot.json",
    "goal_contract.json",
    "visual_dna.json",
    "reference_manifest.json",
    "format_decision.json",
    "creative_brief.json",
    "image_prompt.md",
    "typography_spec.json",
    "generation_request.json",
    "generation_metadata.json",
    "thumbnail_final.png",
    "deterministic_checks.json",
    "quality_report.json",
    "repair_record.json",
    "learning_entry.json",
    "run_summary.md",
    "RUN.md",
    "PLAN.json",
    "EVENTS.jsonl",
    "ARTIFACTS.json",
    "EVIDENCE.json",
    "REFERENCES.json",
    "VALIDATION.json",
    "USAGE.json",
    "AGENTS.json",
    "TOOLS.json",
    "root_result.json",
}


TruthLabel = Literal[
    "LIVE",
    "DEMO_FIXTURE",
    "CACHED",
    "REPLAY",
    "SEQUENTIAL_DEGRADED",
]


class BundleManifestV1(StrictV1):
    run_id: OpaqueId
    created_at: UtcDateTime
    source_manifest_sha256: Sha256
    run_status: Literal["COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"]
    run_outcome: Literal["success", "partial", "needs_review", "failure"]
    agent_runtime: Literal["fixture", "managed", "hosted-beta", "replay"]
    image_runtime: Literal["fixture", "live", "cached", "replay"]
    scheduling_mode: Literal["parallel", "sequential_degraded"]
    truth_labels: list[TruthLabel] = Field(min_length=1)
    events_first_seq: Literal[1] = 1
    events_last_seq: int = Field(ge=1)
    event_count: int = Field(ge=1)
    events_sha256: Sha256
    entries: list[BundleEntryV1] = Field(min_length=1)
    root_result_artifact_id: OpaqueId

    @model_validator(mode="after")
    def validate_entries(self):
        if self.event_count != self.events_last_seq - self.events_first_seq + 1:
            raise ValueError("bundled event range must be contiguous")
        artifact_ids = [entry.artifact_id for entry in self.entries]
        paths = [entry.relative_path for entry in self.entries]
        logical_versions = [(entry.logical_name, entry.version) for entry in self.entries]
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("bundle artifact IDs must be unique")
        if len(paths) != len(set(paths)):
            raise ValueError("bundle relative paths must be unique")
        if len(logical_versions) != len(set(logical_versions)):
            raise ValueError("bundle logical-name/version pairs must be unique")
        if self.root_result_artifact_id not in set(artifact_ids):
            raise ValueError("root_result_artifact_id must identify a bundled artifact")
        root_entry = next(
            entry
            for entry in self.entries
            if entry.artifact_id == self.root_result_artifact_id
        )
        if root_entry.logical_name != "root_result.json":
            raise ValueError("root_result_artifact_id must point to root_result.json")
        if self.run_status == "COMPLETED" and self.run_outcome == "failure":
            raise ValueError("a completed run cannot have failure outcome")
        if self.run_status == "FAILED" and self.run_outcome != "failure":
            raise ValueError("a failed run requires failure outcome")
        if self.run_status in {"CANCELLED", "INTERRUPTED"} and self.run_outcome == "success":
            raise ValueError("a cancelled or interrupted run cannot have success outcome")
        if self.run_status == "COMPLETED":
            present = {entry.logical_name for entry in self.entries if entry.required}
            missing = REQUIRED_FINAL_LOGICAL_NAMES - present
            if missing:
                raise ValueError(f"completed bundle is missing required artifacts: {sorted(missing)}")
            if self.agent_runtime == "replay" and "replay_projection.json" not in present:
                raise ValueError("completed replay bundle requires replay_projection.json")
            if self.agent_runtime != "replay" and "replay_projection.json" in present:
                raise ValueError("only replay bundles may require replay_projection.json")
        expected_labels: set[str] = set()
        if self.agent_runtime == "fixture":
            expected_labels.add("DEMO_FIXTURE")
        elif self.agent_runtime == "replay":
            expected_labels.add("REPLAY")
        else:
            expected_labels.add("LIVE")
        if self.image_runtime == "cached":
            expected_labels.add("CACHED")
        if self.scheduling_mode == "sequential_degraded":
            expected_labels.add("SEQUENTIAL_DEGRADED")
        label_order = ["LIVE", "DEMO_FIXTURE", "CACHED", "REPLAY", "SEQUENTIAL_DEGRADED"]
        expected_order = [label for label in label_order if label in expected_labels]
        if self.truth_labels != expected_order:
            raise ValueError("truth_labels must exactly match runtime and scheduling facts")
        if self.agent_runtime == "fixture" and self.image_runtime != "fixture":
            raise ValueError("fixture agents require fixture image runtime")
        if self.agent_runtime == "replay" and self.image_runtime != "replay":
            raise ValueError("replay agents require replay image runtime")
        if self.agent_runtime in {"managed", "hosted-beta"} and self.image_runtime not in {"live", "cached"}:
            raise ValueError("live agent runtimes require live or cached image provenance")
        if self.scheduling_mode == "sequential_degraded" and self.agent_runtime not in {"managed", "hosted-beta"}:
            raise ValueError("sequential degradation applies only to real live agent execution")
        return self


class ReplayManifestV1(StrictV1):
    replay_id: OpaqueId
    source_run_id: OpaqueId
    source_agent_runtime: Literal["managed"]
    source_image_runtime: Literal["live"]
    source_scheduling_mode: Literal["parallel", "sequential_degraded"]
    source_truth_labels: list[TruthLabel] = Field(min_length=1)
    projection_policy_version: Literal["replay-projection-v1"] = "replay-projection-v1"
    source_run_status: Literal["COMPLETED"] = "COMPLETED"
    recorded_at: UtcDateTime
    duration_ms: int = Field(ge=0)
    first_event_seq: int = Field(ge=1)
    last_event_seq: int = Field(ge=1)
    event_count: int = Field(ge=1)
    events_relative_path: RelativePath
    events_sha256: Sha256
    bundle_manifest_relative_path: RelativePath
    bundle_manifest_sha256: Sha256
    bundle_zip_sha256: Sha256
    verified: Literal[True] = True
    external_calls_allowed: Literal[False] = False
    legacy_import: Literal[False] = False

    @model_validator(mode="after")
    def validate_sequence(self):
        if self.last_event_seq < self.first_event_seq:
            raise ValueError("last_event_seq must not precede first_event_seq")
        if self.event_count != self.last_event_seq - self.first_event_seq + 1:
            raise ValueError("replay event sequence must be contiguous")
        expected = {"LIVE"}
        if self.source_scheduling_mode == "sequential_degraded":
            expected.add("SEQUENTIAL_DEGRADED")
        label_order = ["LIVE", "SEQUENTIAL_DEGRADED"]
        if self.source_truth_labels != [label for label in label_order if label in expected]:
            raise ValueError("source_truth_labels must match recorded source runtime facts")
        return self


class ReplayIdMapItemV1(StrictModel):
    kind: Literal["run", "task", "agent", "artifact", "reference", "evidence", "validation"]
    source_id: OpaqueId
    target_id: OpaqueId


class ReplayEventMapItemV1(StrictModel):
    source_event_id: OpaqueId
    source_seq: int = Field(ge=1)
    target_event_id: OpaqueId
    target_seq: int = Field(ge=1)


class ReplayProjectionV1(StrictV1):
    replay_id: OpaqueId
    source_run_id: OpaqueId
    target_run_id: OpaqueId
    projection_policy_version: Literal["replay-projection-v1"] = "replay-projection-v1"
    source_first_seq: Literal[1] = 1
    source_last_seq: int = Field(ge=1)
    source_event_count: int = Field(ge=1)
    source_events_sha256: Sha256
    copied_source_id_count: int = Field(ge=1)
    id_map: list[ReplayIdMapItemV1] = Field(min_length=1)
    event_map: list[ReplayEventMapItemV1] = Field(min_length=1)
    target_only_event_ids: list[OpaqueId] = Field(min_length=1)
    target_only_artifact_ids: list[OpaqueId] = Field(min_length=1)
    created_at: UtcDateTime

    @model_validator(mode="after")
    def validate_projection(self):
        if self.source_run_id == self.target_run_id:
            raise ValueError("replay target requires a new run ID")
        if self.source_event_count != self.source_last_seq - self.source_first_seq + 1:
            raise ValueError("source event range must be contiguous")
        if len(self.event_map) != self.source_event_count:
            raise ValueError("every source event requires exactly one projection link")
        if len(self.id_map) != self.copied_source_id_count:
            raise ValueError("every copied source entity ID requires exactly one projection link")
        source_pairs = [(item.source_event_id, item.source_seq) for item in self.event_map]
        target_pairs = [(item.target_event_id, item.target_seq) for item in self.event_map]
        if len(source_pairs) != len(set(source_pairs)) or len(target_pairs) != len(set(target_pairs)):
            raise ValueError("replay event mappings must be one-to-one")
        if len({item.source_event_id for item in self.event_map}) != len(self.event_map):
            raise ValueError("source event IDs must be unique")
        if len({item.target_event_id for item in self.event_map}) != len(self.event_map):
            raise ValueError("target event IDs must be unique")
        if len({item.target_seq for item in self.event_map}) != len(self.event_map):
            raise ValueError("target replay sequences must be unique")
        if [item.source_seq for item in self.event_map] != list(
            range(self.source_first_seq, self.source_last_seq + 1)
        ):
            raise ValueError("event_map must follow the complete source sequence")
        if [item.target_seq for item in self.event_map] != sorted(
            item.target_seq for item in self.event_map
        ):
            raise ValueError("target replay sequence must preserve source order")
        id_sources = [(item.kind, item.source_id) for item in self.id_map]
        id_targets = [(item.kind, item.target_id) for item in self.id_map]
        if len(id_sources) != len(set(id_sources)) or len(id_targets) != len(set(id_targets)):
            raise ValueError("replay ID mappings must be one-to-one within kind")
        mapped_target_event_ids = {item.target_event_id for item in self.event_map}
        if len(self.target_only_event_ids) != len(set(self.target_only_event_ids)):
            raise ValueError("target-only event IDs must be unique")
        if mapped_target_event_ids.intersection(self.target_only_event_ids):
            raise ValueError("a target event cannot be both copied and target-only")
        mapped_target_artifact_ids = {
            item.target_id for item in self.id_map if item.kind == "artifact"
        }
        if len(self.target_only_artifact_ids) != len(set(self.target_only_artifact_ids)):
            raise ValueError("target-only artifact IDs must be unique")
        if mapped_target_artifact_ids.intersection(self.target_only_artifact_ids):
            raise ValueError("a target artifact cannot be both copied and target-only")
        return self


PACKAGING_EXCLUDED_LOGICAL_NAMES = [
    "EVENTS.jsonl",
    "PLAN.json",
    "AGENTS.json",
    "TOOLS.json",
    "ARTIFACTS.json",
    "REFERENCES.json",
    "EVIDENCE.json",
    "VALIDATION.json",
    "USAGE.json",
    "bundle_manifest.json",
    "run_bundle.zip",
]


class LedgerHeaderV1(StrictV1):
    run_id: OpaqueId
    frozen_event_seq: int = Field(ge=1)
    frozen_at: UtcDateTime
    excluded_logical_names: list[NonEmpty]

    @field_validator("excluded_logical_names")
    @classmethod
    def exact_packaging_exclusions(cls, names: list[str]):
        if names != PACKAGING_EXCLUDED_LOGICAL_NAMES:
            raise ValueError("ledger packaging exclusions must use the canonical order")
        return names


class PlanTaskExportV1(StrictModel):
    task_id: OpaqueId
    task_key: NonEmpty
    label: NonEmpty
    kind: TaskKind
    agent_path: NonEmpty | None = None
    depends_on_task_ids: list[OpaqueId] = Field(default_factory=list)
    status: Literal[
        "BLOCKED_ON_DEPENDENCIES", "READY", "LEASED", "RUNNING",
        "WAITING_TOOL", "WAITING_APPROVAL", "WAITING_INPUT", "SUCCEEDED",
        "RETRYABLE_FAILED", "FAILED", "TIMED_OUT", "CANCELLED",
    ]
    attempt: int = Field(ge=0, le=3)
    max_attempts: int = Field(ge=1, le=3)
    required: bool


class PlanExportV1(LedgerHeaderV1):
    workflow_key: NonEmpty
    workflow_version: NonEmpty
    items: list[PlanTaskExportV1] = Field(min_length=1, max_length=64)


class AgentExportItemV1(StrictModel):
    agent_id: OpaqueId
    agent_path: NonEmpty
    parent_agent_id: OpaqueId | None = None
    role: NonEmpty
    status: Literal[
        "queued", "running", "succeeded", "blocked", "failed", "cancelled",
        "skipped", "interrupted",
    ]
    task_ids: list[OpaqueId] = Field(min_length=1, max_length=2)
    model: NonEmpty | None = None
    runtime_execution_id: NonEmpty | None = None
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
    result_artifact_ids: list[OpaqueId] = Field(default_factory=list)


class AgentsExportV1(LedgerHeaderV1):
    items: list[AgentExportItemV1] = Field(min_length=9, max_length=9)


class ToolExportItemV1(StrictModel):
    tool_call_id: OpaqueId
    task_id: OpaqueId
    agent_id: OpaqueId | None = None
    name: Literal["seed_read", "artifact_publish", "evidence_record", "image_generate"]
    status: Literal["PROPOSED", "AUTHORIZED", "RUNNING", "SUCCEEDED", "FAILED", "OUTCOME_UNKNOWN"]
    arguments_sha256: Sha256
    result_artifact_id: OpaqueId | None = None
    started_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
    error_code: NonEmpty | None = None


class ToolsExportV1(LedgerHeaderV1):
    items: list[ToolExportItemV1] = Field(default_factory=list)


class ArtifactExportItemV1(StrictModel):
    artifact_id: OpaqueId
    logical_name: NonEmpty
    version: int = Field(ge=1)
    kind: NonEmpty
    mime_type: NonEmpty
    payload_schema: NonEmpty | None = None
    payload_schema_version: int | None = Field(default=None, ge=1)
    sha256: Sha256
    size_bytes: int = Field(ge=0)
    producer_agent_id: OpaqueId | None = None
    producer_tool_call_id: OpaqueId | None = None
    dependency_ids: list[OpaqueId] = Field(default_factory=list)
    created_at: UtcDateTime

    @model_validator(mode="after")
    def schema_metadata_matches_mime(self):
        is_json = self.mime_type == "application/json"
        if is_json != (self.payload_schema is not None):
            raise ValueError("JSON artifacts require payload_schema")
        if is_json != (self.payload_schema_version is not None):
            raise ValueError("JSON artifacts require payload_schema_version")
        return self


class ArtifactsExportV1(LedgerHeaderV1):
    items: list[ArtifactExportItemV1] = Field(min_length=1)


class ReferencesExportV1(LedgerHeaderV1):
    items: list[ReferenceItemV1] = Field(min_length=1, max_length=24)


class EvidenceExportItemV1(StrictModel):
    evidence_id: OpaqueId
    source_kind: Literal["artifact", "reference", "fixture_input"]
    source_id: OpaqueId
    source_sha256: Sha256
    locator_json: dict[str, object]
    observation: NonEmpty
    supports: NonEmpty
    confidence: float = Field(ge=0, le=1)
    inference: bool
    producer_agent_id: OpaqueId | None = None
    producer_tool_call_id: OpaqueId | None = None
    created_at: UtcDateTime


class EvidenceExportV1(LedgerHeaderV1):
    items: list[EvidenceExportItemV1] = Field(default_factory=list)


class ValidationExportItemV1(StrictModel):
    validation_id: OpaqueId
    check_name: NonEmpty
    status: Literal["pass", "warn", "fail", "skipped"]
    required: bool
    artifact_id: OpaqueId | None = None
    observed: NonEmpty
    evidence_ids: list[OpaqueId] = Field(default_factory=list)
    created_at: UtcDateTime


class ValidationExportV1(LedgerHeaderV1):
    items: list[ValidationExportItemV1] = Field(min_length=1)


class UsageExportItemV1(StrictModel):
    usage_id: OpaqueId
    task_id: OpaqueId
    agent_id: OpaqueId | None = None
    provider: Literal["openai", "google_gemini", "youtube", "controller"]
    call_kind: Literal["text_model", "image_provider", "tool"]
    model: NonEmpty | None = None
    provider_request_id: NonEmpty | None = None
    status: Literal["SUCCEEDED", "FAILED", "OUTCOME_UNKNOWN"]
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cache_tokens: int | None = Field(default=None, ge=0)
    latency_ms: int = Field(ge=0)
    created_at: UtcDateTime


class UsageTotalsV1(StrictModel):
    text_provider_requests: int = Field(ge=0)
    image_provider_requests: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_tokens: int = Field(ge=0)


class UsageExportV1(LedgerHeaderV1):
    items: list[UsageExportItemV1] = Field(default_factory=list)
    totals: UsageTotalsV1

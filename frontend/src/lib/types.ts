export type AgentState = "queued" | "running" | "succeeded" | "blocked" | "failed" | "cancelled" | "skipped" | "interrupted";

export interface AgentRow {
  agent_id: string; path: string; parent_path: string | null; role: string; task: string; state: AgentState;
  queued_at: string; started_at: string | null; ended_at: string | null; elapsed_ms: number | null;
  attempt: number; model: string; runtime_execution_id: string | null; artifact_count: number; summary: string | null;
}
export interface Artifact {
  artifact_id: string; logical_name: string; version: number; mime_type: string; sha256: string; size_bytes: number;
  producer_execution_id: string; source_artifact_ids: string[]; source_reference_ids: string[]; schema_key: string | null;
  created_at: string; content_url: string; validation_status: string; evidence_ids: string[];
}
export interface ReferenceItem {
  reference_id: string; tag: string; role: "identity" | "style" | "topic"; label: string; intended_use: string;
  forbidden_uses: string[]; order_index: number; mime_type: string; size_bytes: number; content_sha256: string;
  license_status: string; consent_status: string; public_demo_allowed: boolean; preview_url?: string;
}
export interface RunEvent {
  seq: number; occurred_at: string; event_type: string; source_kind: string; source_id: string; payload: Record<string, unknown>;
}
export interface Snapshot {
  run_id: string; status: string; active_phase: string | null; outcome: string; review_status: string; agent_runtime: string;
  truth_labels: string[]; created_at: string; updated_at: string; completed_at: string | null; last_event_seq: number;
  warning_codes: string[]; counts: Record<string, number>; agents: AgentRow[]; references: ReferenceItem[]; artifacts: Artifact[];
  quality: null | Record<string, unknown>; repair: { performed: boolean; kind: string; count: number }; root_summary: string | null;
  bundle: null | { verified: boolean; url: string; etag: string; size_bytes: number; entry_count: number };
  request: { image_provider?: string; style_analyzer_provider?: string; thumbnail_text_mode?: string };
}


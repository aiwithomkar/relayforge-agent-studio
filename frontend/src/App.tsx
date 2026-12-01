import { ChangeEvent, useCallback, useEffect, useRef, useState } from "react";
import { api } from "./lib/api";
import { mergeEvents } from "./lib/eventReducer";
import type { Artifact, ReferenceItem, RunEvent, Snapshot } from "./lib/types";

type ComposerMode = "golden" | "manual" | "channel";
const terminal = new Set(["COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"]);

function shortHash(value: string) { return `${value.slice(0, 7)}…${value.slice(-5)}`; }
function elapsed(from?: string, to?: string | null) {
  if (!from) return "—";
  const seconds = Math.max(0, Math.floor(((to ? new Date(to) : new Date()).getTime() - new Date(from).getTime()) / 1000));
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

export function App() {
  const [session, setSession] = useState<any>(null);
  const [meta, setMeta] = useState<any>(null);
  const [mode, setMode] = useState<ComposerMode>("golden");
  const [runtime, setRuntime] = useState("fixture");
  const [title, setTitle] = useState("10-Minute Delivery: Profit or Hype?");
  const [topic, setTopic] = useState("Can a fictional 10-minute grocery-delivery network become profitable?");
  const [channel, setChannel] = useState("");
  const [channelStatus, setChannelStatus] = useState("");
  const [importedVideos, setImportedVideos] = useState<Array<{video_id:string,title:string,thumbnail?:string}>>([]);
  const [styleProvider, setStyleProvider] = useState("auto");
  const [imageProvider, setImageProvider] = useState("auto");
  const [textMode, setTextMode] = useState("integrated_model_text");
  const [draftRefs, setDraftRefs] = useState<ReferenceItem[]>([]);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [selected, setSelected] = useState<Artifact | null>(null);
  const [preview, setPreview] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reconnecting, setReconnecting] = useState(false);
  const [cursorDisplay, setCursorDisplay] = useState(0);
  const [tick, setTick] = useState(0);
  const cursor = useRef(0);

  useEffect(() => { Promise.all([api.session(), api.meta()]).then(([s, m]) => { setSession(s); setMeta(m); const prior = localStorage.getItem("relayforge:last-run"); if (prior) api.run(prior).then(setSnapshot).catch(() => localStorage.removeItem("relayforge:last-run")); }).catch((e) => setError(e.message)); }, []);
  useEffect(() => { const id = window.setInterval(() => setTick((value) => value + 1), 1000); return () => clearInterval(id); }, []);

  const runId = snapshot?.run_id;
  const runStatus = snapshot?.status;
  const poll = useCallback(async () => {
    if (!runId) return;
    try {
      const [nextSnapshot, page] = await Promise.all([api.run(runId), api.events(runId, cursor.current)]);
      setSnapshot(nextSnapshot); setEvents((old) => mergeEvents(old, page.events));
      cursor.current = Math.max(cursor.current, page.next_after || 0); setCursorDisplay(cursor.current); setReconnecting(false);
    } catch { setReconnecting(true); }
  }, [runId]);

  useEffect(() => {
    if (!runId) return;
    poll();
    if (runStatus && terminal.has(runStatus)) return;
    const id = window.setInterval(poll, 350); return () => clearInterval(id);
  }, [runId, runStatus, poll]);

  useEffect(() => {
    if (!selected) return;
    if (selected.mime_type === "application/json" || selected.mime_type.startsWith("text/")) {
      fetch(selected.content_url, { credentials: "same-origin" }).then((r) => r.text()).then(setPreview).catch(() => setPreview("Preview unavailable"));
    }
  }, [selected]);

  const finalArtifact = snapshot?.artifacts.find((item) => item.logical_name === "thumbnail_final.png");
  const shownRefs = snapshot?.references || draftRefs;
  const displayTick = tick;
  void displayTick;

  async function startRun() {
    if (!session) return;
    setBusy(true); setError(""); setEvents([]); cursor.current = 0; setCursorDisplay(0);
    const key = `run-intent-${crypto.randomUUID()}`;
    const payload = mode === "golden" ? { schemaVersion: 1, workflow_key: "thumbgen-v1", input_mode: "golden_preset", preset_id: "preset_quick_commerce_001", agent_runtime: runtime, manual_brief: null, reference_ids: [], style_analyzer_provider: styleProvider, image_provider: imageProvider, thumbnail_text_mode: textMode }
      : { schemaVersion: 1, workflow_key: "thumbgen-v1", input_mode: "manual", preset_id: null, agent_runtime: runtime, manual_brief: { title, topic, transcript: null, channel_label: null }, reference_ids: draftRefs.map((ref) => ref.reference_id), style_analyzer_provider: styleProvider, image_provider: imageProvider, thumbnail_text_mode: textMode };
    try { const created = await api.createRun(payload, key); localStorage.setItem("relayforge:last-run", created.run_id); setSnapshot(await api.run(created.run_id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Run could not start"); }
    finally { setBusy(false); }
  }

  async function upload(role: "identity" | "style" | "topic", event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]; if (!file) return;
    const form = new FormData(); form.set("file", file); form.set("role", role); form.set("label", file.name); form.set("intended_use", role === "identity" ? "Likeness only" : role === "style" ? "Composition and palette only" : "Factual topic grounding only"); form.set("forbidden_uses_json", JSON.stringify(["logos", "unrelated text"])); form.set("license_status", "owned"); form.set("consent_status", role === "identity" ? "confirmed" : "not_required");
    try { const result = await api.upload(form); setDraftRefs((old) => [...old, result.reference]); }
    catch (e) { setError(e instanceof Error ? e.message : "Upload failed"); }
  }

  async function importChannel() {
    setChannelStatus("Importing public metadata…");
    try { const response = await fetch("/api/youtube/import", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel }) }); const body = await response.json(); if (!response.ok) throw new Error(body.message); setImportedVideos(body.videos || []); setChannelStatus(`${body.channel.title} · ${body.videos?.length || 0} public videos via ${body.collector}. Add manual role references to continue.`); }
    catch (e) { setChannelStatus(`${e instanceof Error ? e.message : "Import unavailable"} Manual upload remains available.`); }
  }

  async function cancel() { if (snapshot) await api.cancel(snapshot.run_id); }
  function newRun() { setSnapshot(null); setEvents([]); setSelected(null); cursor.current = 0; setCursorDisplay(0); localStorage.removeItem("relayforge:last-run"); }

  return <div className="app-shell" data-testid="app-shell">
    <header className="app-header" data-testid="app-header">
      <div className="brand"><span className="brand-mark" aria-hidden="true">RF</span><div><strong>RelayForge</strong><span>/ thumbgen-v1</span></div></div>
      <div className="header-run">
        {snapshot?.truth_labels.map((label) => <span key={label} className={`truth ${label.toLowerCase()}`} data-testid={label === "DEMO_FIXTURE" ? "fixture-badge" : label === "REPLAY" ? "replay-badge" : label === "CACHED" ? "cached-badge" : label === "SEQUENTIAL_DEGRADED" ? "degraded-badge" : "run-mode-badge"}>{label.replaceAll("_", " ")}</span>)}
        {snapshot && <><span className={`state-chip state-${snapshot.status.toLowerCase()}`} data-testid="run-status">{snapshot.status}</span><span className="mono" data-testid="run-elapsed">{elapsed(snapshot.created_at, snapshot.completed_at)}</span></>}
      </div>
      <div className="header-actions"><button className="quiet" onClick={newRun}>New run</button>{snapshot?.bundle?.verified && <a className="button compact" data-testid="download-bundle" href={snapshot.bundle.url}>Download bundle</a>}</div>
    </header>

    {error && <div className="error-banner" role="alert" data-testid="run-warning">{error}<button onClick={() => setError("")} aria-label="Dismiss">×</button></div>}
    {reconnecting && <div className="reconnect" data-testid="reconnect-status">Reconnecting from event {cursorDisplay}</div>}

    <main className="workspace">
      <aside className="composer panel">
        <div className="section-heading"><span>01</span><div><h2>Brief + references</h2><p>Shape the outcome and permissions.</p></div></div>
        <div className="mode-tabs" role="tablist">
          <button data-testid="demo-preset" className={mode === "golden" ? "active" : ""} onClick={() => setMode("golden")}>Golden preset</button>
          <button data-testid="manual-mode" className={mode === "manual" ? "active" : ""} onClick={() => setMode("manual")}>Manual</button>
          <button data-testid="channel-import-mode" className={mode === "channel" ? "active" : ""} onClick={() => setMode("channel")}>Channel import</button>
        </div>
        {mode === "channel" && <div className="channel-box"><label>YouTube channel<input data-testid="youtube-channel-input" value={channel} onChange={(e) => setChannel(e.target.value)} placeholder="@channel or channel URL" /></label><button data-testid="youtube-import-button" className="secondary" onClick={importChannel}>Import latest thumbnails</button><p data-testid="youtube-import-status">{channelStatus || (meta?.youtube_key_configured ? "Official YouTube API available" : "Bounded no-key collector · manual fallback ready")}</p><div className="youtube-grid" data-testid="youtube-import-grid">{importedVideos.map((video)=><article key={video.video_id}>{video.thumbnail && <img src={video.thumbnail} alt=""/>}<span>{video.title}</span></article>)}</div></div>}
        {mode !== "channel" && <div className="fields"><label>Working title<input data-testid="brief-title" value={title} disabled={!!snapshot && !terminal.has(snapshot.status)} onChange={(e) => setTitle(e.target.value)} /></label><label>Topic / transcript<textarea data-testid="brief-topic" rows={5} value={topic} disabled={!!snapshot && !terminal.has(snapshot.status)} onChange={(e) => setTopic(e.target.value)} /></label></div>}
        <div className="preset-note"><strong>{mode === "golden" ? "SIGNAL ROOM · SYNTHETIC" : "ROLE-BOUND INPUTS"}</strong><p>{mode === "golden" ? "A skeptical economics thumbnail using generated identity, style, and topic references." : "Manual runs need at least one reference in each role."}</p></div>
        {mode !== "golden" && <div className="upload-grid">
          {(["identity", "style", "topic"] as const).map((role) => <label key={role} className="upload"><span>{role}</span><small>{role === "identity" ? "likeness only" : role === "style" ? "visual language" : "facts + symbols"}</small><input data-testid={`reference-uploader-${role}`} type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => upload(role, e)} /></label>)}
        </div>}
        <div className="reference-list" data-testid="reference-list">
          {shownRefs.slice(0, 8).map((ref) => <div className="reference-item" data-testid="reference-item" data-reference-role={ref.role} key={ref.reference_id}>
            <span className={`role-dot ${ref.role}`} aria-hidden="true"/><div><code data-testid="reference-tag">{ref.tag}</code><small>{ref.role.toUpperCase()} · order {String(ref.order_index + 1).padStart(2, "0")}</small></div><span className="hash">{shortHash(ref.content_sha256)}</span>
          </div>)}
        </div>
        <div className="settings-grid">
          <label>Runtime<select data-testid="runtime-mode" value={runtime} onChange={(e) => setRuntime(e.target.value)}><option value="fixture">Fixture · no external calls</option><option value="managed" disabled={!meta?.public_selectable_agent_runtimes?.includes("managed")}>Live · managed agents</option></select></label>
          <label>Style analyzer<select data-testid="style-analyzer-provider" value={styleProvider} onChange={(e) => setStyleProvider(e.target.value)}><option value="auto">Auto · {meta?.style_analyzer_resolved || "OpenAI"}</option><option value="openai">OpenAI</option><option value="gemini" disabled={!meta?.gemini_key_configured}>Gemini</option></select></label>
          <label>Image provider<select data-testid="image-provider" value={imageProvider} onChange={(e) => setImageProvider(e.target.value)}><option value="auto">Auto · {meta?.image_provider_resolved || "OpenAI"}</option><option value="openai">OpenAI</option><option value="gemini" disabled={!meta?.gemini_key_configured}>Gemini</option><option value="fixture">Fixture</option></select></label>
          <label>Headline mode<select data-testid="thumbnail-text-mode" value={textMode} onChange={(e) => setTextMode(e.target.value)}><option value="integrated_model_text">Integrated model text</option><option value="deterministic_overlay">Deterministic overlay</option></select></label>
        </div>
        <div className="session-line" data-testid="session-status"><span className={session ? "online" : "offline"}/>{session ? "Secure fixture session ready" : "Creating secure session…"}<button data-testid="live-unlock" className="text-button" disabled={!meta?.public_live_runs_enabled}>Live unlock</button></div>
        <button className="start" data-testid="start-run" disabled={busy || (!!snapshot && !terminal.has(snapshot.status)) || mode === "channel"} onClick={startRun}>{busy ? "Allocating run…" : "Run agent team"}<span>↗</span></button>
        {snapshot && !terminal.has(snapshot.status) && <button className="cancel" data-testid="cancel-run" onClick={cancel}>Cancel run</button>}
      </aside>

      <section className="console panel">
        <div className="section-heading"><span>02</span><div><h2>Run graph + timeline</h2><p>Real state changes, ordered by the controller.</p></div>{snapshot && <code className="run-id" data-testid="run-id">{snapshot.run_id}</code>}</div>
        {!snapshot ? <div className="empty-state"><div className="dag-preview"><span>ETL</span><b>→</b><span>/root</span><b>→</b><span>3 specialists</span><b>→</b><span>creative + generation</span><b>→</b><span>verify</span></div><h3>One brief. Nine bounded agents.</h3><p>Start the synthetic preset to watch every handoff become a validated artifact.</p></div> : <>
          <div className="run-summary"><div><small>CURRENT PHASE</small><strong>{snapshot.active_phase?.replaceAll("_", " ") || "Run finalized"}</strong></div><div><small>AGENTS</small><strong>{snapshot.counts.agents_completed} / {snapshot.counts.agents_total}</strong></div><div><small>ARTIFACTS</small><strong>{snapshot.artifacts.length}</strong></div><div><small>MODE</small><strong>{snapshot.truth_labels.join(" + ").replaceAll("_", " ")}</strong></div></div>
          <div className="agent-tree" data-testid="agent-tree">
            {snapshot.agents.map((agent) => <article className={`agent-row agent-${agent.state}`} data-testid="agent-row" data-agent-path={agent.path} key={agent.path}>
              <div className="agent-line"><span className="agent-icon" aria-hidden="true">{agent.path === "/root" ? "R" : agent.role.split(" ").map((x) => x[0]).join("").slice(0,2)}</span><div className="agent-main"><div><strong>{agent.role}</strong><code data-testid="agent-path">{agent.path}</code></div><p>{agent.task}</p></div><span className={`agent-state ${agent.state}`} data-testid="agent-state">{agent.state}</span></div>
              <div className="agent-meta"><span>{agent.started_at ? elapsed(agent.started_at, agent.ended_at) : "waiting"}</span><span>attempt {agent.attempt}</span><span>{agent.artifact_count} artifact{agent.artifact_count === 1 ? "" : "s"}</span><code data-testid="agent-runtime-id">{agent.runtime_execution_id || "pending runtime"}</code></div>
            </article>)}
          </div>
          <div className="audit-title"><h3>Audit events</h3><span>{events.length} observed · cursor {cursorDisplay}</span></div>
          <div className="event-feed" data-testid="event-feed" aria-live="polite">
            {events.slice(-18).reverse().map((event) => <div className={`event-row kind-${event.source_kind}`} data-testid="event-row" data-event-seq={event.seq} key={event.seq}>
              <code data-testid="event-seq">#{String(event.seq).padStart(3, "0")}</code><span className="event-kind" data-testid={event.source_kind === "tool" ? "tool-row" : event.source_kind === "validation" ? "validation-row" : undefined}>{event.source_kind}</span><div><strong>{event.event_type.replaceAll(".", " · ")}</strong><small>{new Date(event.occurred_at).toLocaleTimeString()}</small></div>
            </div>)}
          </div>
        </>}
      </section>

      <aside className="inspector panel" data-testid="artifact-inspector">
        <div className="section-heading"><span>03</span><div><h2>Artifact inspector</h2><p>Immutable bytes and provenance.</p></div></div>
        <div className="artifact-list" data-testid="artifact-list">
          {(snapshot?.artifacts || []).map((artifact) => <button data-testid="artifact-row" data-artifact-name={artifact.logical_name} className={selected?.artifact_id === artifact.artifact_id ? "selected" : ""} key={artifact.artifact_id} onClick={() => setSelected(artifact)}><span className="file-icon">{artifact.mime_type === "image/png" ? "IMG" : artifact.logical_name.endsWith(".md") ? "MD" : "JSON"}</span><div><strong>{artifact.logical_name}</strong><small>v{artifact.version} · {(artifact.size_bytes / 1024).toFixed(1)} KB</small></div><span>›</span></button>)}
        </div>
        {!selected ? <div className="inspector-empty"><p>Select an artifact to inspect its exact bytes, dependencies, validation, and evidence.</p></div> : <div className="artifact-detail">
          <div className="artifact-preview">{selected.mime_type === "image/png" ? <img src={selected.content_url} alt={`Preview of ${selected.logical_name}`} /> : <pre>{preview}</pre>}</div>
          <h3>{selected.logical_name} <span>v{selected.version}</span></h3>
          <dl><div><dt>SHA-256</dt><dd data-testid="artifact-sha256"><code>{selected.sha256}</code></dd></div><div><dt>MIME · SIZE</dt><dd>{selected.mime_type} · {selected.size_bytes.toLocaleString()} bytes</dd></div><div><dt>SCHEMA</dt><dd>{selected.schema_key || "binary / text"}</dd></div><div data-testid="artifact-provenance"><dt>PRODUCER</dt><dd>{selected.producer_execution_id}</dd></div><div><dt>DEPENDENCIES</dt><dd>{selected.source_artifact_ids.length ? selected.source_artifact_ids.map(shortHash).join(", ") : "None"}</dd></div><div><dt>VALIDATION</dt><dd><span className="pass-dot"/> {selected.validation_status}</dd></div></dl>
        </div>}
      </aside>
    </main>

    {snapshot && finalArtifact && <section className="final-output" data-testid="final-output">
      <div className="final-head"><div><span>VERIFIED OUTPUT</span><h2>One artifact, backed by the whole run.</h2></div><span className={`decision ${snapshot.review_status}`} data-testid="quality-decision">{snapshot.review_status}</span></div>
      <div className="final-grid"><div className="image-stage"><img data-testid="final-image" src={finalArtifact.content_url} alt="Generated thumbnail: 10 MIN PROFIT?"/><div className="outside-badge" data-testid="run-mode-badge">{snapshot.truth_labels.join(" + ").replaceAll("_", " ")}</div></div>
        <div className="mobile-card"><span>MOBILE READABILITY · 320×180</span><img data-testid="mobile-image-preview" src={finalArtifact.content_url} alt="Mobile thumbnail preview"/></div>
        <div className="quality-card" data-testid="quality-report"><span>QUALITY GATE</span><strong>{String(snapshot.quality?.overall || "—")}<small>/100</small></strong><ul><li><span>Composition</span><b>{String(snapshot.quality?.composition || "—")}</b></li><li><span>Typography</span><b>{String(snapshot.quality?.typography || "—")}</b></li><li><span>Mobile readability</span><b>{String(snapshot.quality?.mobile_readability || "—")}</b></li></ul><p data-testid="repair-history">Repair: {snapshot.repair.kind} · {snapshot.repair.count}/1</p></div>
        <div className="synthesis-card"><span>ROOT SYNTHESIS</span><p data-testid="root-synthesis">{snapshot.root_summary || "Root is waiting for every required gate."}</p>{snapshot.bundle?.verified && <a className="button" href={snapshot.bundle.url}>Download verified bundle <small>{(snapshot.bundle.size_bytes / 1024).toFixed(0)} KB · {snapshot.bundle.entry_count} files</small></a>}</div>
      </div>
    </section>}
  </div>;
}

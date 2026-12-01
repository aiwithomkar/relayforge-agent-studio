import type { RunEvent, Snapshot } from "./types";

async function decode<T>(response: Response): Promise<T> {
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || data.detail?.message || `Request failed (${response.status})`);
  return data as T;
}

export const api = {
  session: () => fetch("/api/session", { method: "POST", credentials: "same-origin" }).then(decode),
  meta: () => fetch("/api/meta").then(decode),
  presets: () => fetch("/api/presets").then(decode),
  run: (id: string) => fetch(`/api/runs/${id}`, { credentials: "same-origin" }).then(decode<Snapshot>),
  events: (id: string, after: number) => fetch(`/api/runs/${id}/events?after=${after}`, { credentials: "same-origin" }).then(decode<{events: RunEvent[], next_after: number}>),
  createRun: (payload: object, key: string) => fetch("/api/runs", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "Idempotency-Key": key }, body: JSON.stringify(payload) }).then(decode<{run_id: string}>),
  cancel: (id: string) => fetch(`/api/runs/${id}/cancel`, { method: "POST", credentials: "same-origin" }).then(decode),
  upload: (form: FormData) => fetch("/api/references", { method: "POST", credentials: "same-origin", body: form }).then(decode<any>),
};


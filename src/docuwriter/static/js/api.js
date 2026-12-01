// Thin client for the DocuWriter HTTP API.

export class ApiError extends Error {
  constructor(status, body = {}) {
    super(body.message || body.detail || `Request failed (${status})`);
    this.status = status;
    this.code = body.error || "http_error";
    this.provider = body.provider || "";
    this.retryable = Boolean(body.retryable);
  }

  get isLlmUnavailable() {
    return this.code === "llm_unavailable";
  }
}

async function parseError(response) {
  let body = {};
  try {
    body = await response.json();
  } catch {
    /* non-JSON error page */
  }
  return new ApiError(response.status, body);
}

async function request(method, url, body) {
  const init = { method, headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, init);
  } catch {
    throw new ApiError(0, { message: "The DocuWriter server is unreachable.", retryable: true });
  }
  if (!response.ok) throw await parseError(response);
  return response.json();
}

function filesForm(files) {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  return form;
}

const session = (id) => `/api/sessions/${encodeURIComponent(id)}`;
const target = (id, docId) => `${session(id)}/targets/${encodeURIComponent(docId)}`;

export const api = {
  llmConfig: () => request("GET", "/api/config/llm"),
  templates: () => request("GET", "/api/templates"),
  createSession: () => request("POST", "/api/sessions"),
  createDemo: () => request("POST", "/api/sessions/demo"),
  createFromTemplate: (templateId) =>
    request("POST", `/api/templates/${encodeURIComponent(templateId)}/sessions`),
  getSession: (id) => request("GET", session(id)),
  uploadContext: (id, files) => request("POST", `${session(id)}/context-files`, filesForm(files)),
  uploadTargets: (id, files) => request("POST", `${session(id)}/target-files`, filesForm(files)),
  patchMarker: (id, docId, markerId, patch) =>
    request("PATCH", `${target(id, docId)}/markers/${encodeURIComponent(markerId)}`, patch),
  regenerateMarker: (id, docId, markerId) =>
    request("POST", `${target(id, docId)}/markers/${encodeURIComponent(markerId)}/regenerate`),
  validate: (id, docId) => request("POST", `${target(id, docId)}/validate`),
  reopen: (id, docId) => request("POST", `${target(id, docId)}/reopen`),
  preview: (id, docId) => request("GET", `${target(id, docId)}/preview`),
  downloadUrl: (id, docId) => `${target(id, docId)}/download`,

  /**
   * POST .../fill-stream and dispatch each Server-Sent Event to `onEvent`.
   * Throws ApiError for HTTP failures and for in-band {"type": "error"} events.
   */
  async fillStream(id, docId, payload, onEvent) {
    let response;
    try {
      response = await fetch(`${target(id, docId)}/fill-stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload ?? {}),
      });
    } catch {
      throw new ApiError(0, { message: "The DocuWriter server is unreachable.", retryable: true });
    }
    if (!response.ok || !response.body) throw await parseError(response);

    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const raw = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const data = raw.split("\n").filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart()).join("\n");
        if (!data) continue;
        const event = JSON.parse(data);
        if (event.type === "error") throw new ApiError(502, event);
        onEvent(event);
      }
    }
  },
};

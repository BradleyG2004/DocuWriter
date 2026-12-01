// DocuWriter UI entry point (vanilla ES modules, no build step).
import { api, ApiError } from "./js/api.js";
import { $, $$, h, icon } from "./js/dom.js";
import { showToast } from "./js/toast.js";

const SESSION_KEY = "docuwriter-session";
const STATUS_LABELS = { to_fill: "To fill", in_validation: "In review", validated: "Validated" };

const state = {
  session: null,     // last payload from the API
  activeDocId: null, // selected template
};

const activeTarget = () => state.session?.target_docs.find((doc) => doc.doc_id === state.activeDocId) ?? null;

// ---------- Errors ----------

/** Show an API error; when `retry` is given and the error is retryable, offer a Retry button. */
function reportError(error, fallbackTitle, retry) {
  const apiError = error instanceof ApiError ? error : null;
  if (!apiError) console.error(error);
  const provider = apiError?.provider ? apiError.provider[0].toUpperCase() + apiError.provider.slice(1) : "";
  const title = apiError?.isLlmUnavailable ? `${provider || "Model"} unavailable` : fallbackTitle;
  const canRetry = retry && (apiError ? apiError.retryable || apiError.status >= 500 : true);
  showToast({
    variant: "error",
    title,
    message: error?.message ?? String(error),
    actions: canRetry ? [{ label: "Retry", primary: true, onClick: retry }] : [],
  });
}

// ---------- Session lifecycle ----------

function rememberSession(sessionId) {
  const url = new URL(window.location.href);
  url.searchParams.set("s", sessionId);
  window.history.replaceState(null, "", url);
  try { localStorage.setItem(SESSION_KEY, sessionId); } catch { /* private mode */ }
}

function forgetSession() {
  const url = new URL(window.location.href);
  url.searchParams.delete("s");
  window.history.replaceState(null, "", url);
  try { localStorage.removeItem(SESSION_KEY); } catch { /* private mode */ }
}

function applySession(payload, { selectDocId } = {}) {
  state.session = payload;
  rememberSession(payload.session_id);
  const ids = payload.target_docs.map((doc) => doc.doc_id);
  if (selectDocId && ids.includes(selectDocId)) state.activeDocId = selectDocId;
  else if (!ids.includes(state.activeDocId)) state.activeDocId = ids.at(-1) ?? null;
  render();
}

async function ensureSession() {
  if (!state.session) applySession(await api.createSession());
  return state.session.session_id;
}

async function resumeSession() {
  const fromUrl = new URLSearchParams(window.location.search).get("s");
  let stored = null;
  try { stored = localStorage.getItem(SESSION_KEY); } catch { /* private mode */ }
  const sessionId = fromUrl || stored;
  if (!sessionId) return render();
  try {
    applySession(await api.getSession(sessionId), { selectDocId: state.session?.target_docs[0]?.doc_id });
  } catch (error) {
    forgetSession();
    render();
    if (!(error instanceof ApiError && error.status === 404)) reportError(error, "Could not restore your session");
  }
}

async function newSession() {
  state.session = null;
  state.activeDocId = null;
  forgetSession();
  render();
  try {
    applySession(await api.createSession());
    showToast({ variant: "success", title: "New session started" });
  } catch (error) {
    reportError(error, "Could not create a session", newSession);
  }
}

async function loadDemo() {
  const button = $("#load-demo");
  button.disabled = true;
  try {
    const payload = await api.createDemo();
    applySession(payload, { selectDocId: payload.target_docs[0]?.doc_id });
    showToast({ variant: "success", title: "Demo loaded",
      message: "DAT Cloud template + 2 reference documents. Hit “Fill with AI”." });
  } catch (error) {
    reportError(error, "Could not load the demo", loadDemo);
  } finally {
    button.disabled = false;
  }
}

// ---------- Uploads ----------

const SUPPORTED = /\.(docx|pdf)$/i;

async function upload(kind, fileList) {
  const files = [...fileList].filter((file) => SUPPORTED.test(file.name));
  const skipped = fileList.length - files.length;
  if (skipped) showToast({ variant: "info", title: `${skipped} file(s) skipped`, message: "Only .docx and .pdf are supported." });
  if (!files.length) return;
  const dropzone = $(`.dropzone[data-kind="${kind}"]`);
  dropzone.classList.add("is-dragover");
  try {
    const sessionId = await ensureSession();
    const before = new Set(state.session.target_docs.map((doc) => doc.doc_id));
    const payload = kind === "context"
      ? await api.uploadContext(sessionId, files)
      : await api.uploadTargets(sessionId, files);
    const added = payload.target_docs.find((doc) => !before.has(doc.doc_id));
    applySession(payload, { selectDocId: added?.doc_id });
    showToast({ variant: "success",
      title: kind === "context" ? `${files.length} context document(s) added` : `${files.length} template(s) added` });
  } catch (error) {
    reportError(error, "Upload failed", () => upload(kind, files));
  } finally {
    dropzone.classList.remove("is-dragover");
  }
}

function bindDropTarget(element, kind) {
  element.addEventListener("dragover", (event) => {
    event.preventDefault();
    element.classList.add("is-dragover");
  });
  element.addEventListener("dragleave", () => element.classList.remove("is-dragover"));
  element.addEventListener("drop", (event) => {
    event.preventDefault();
    event.stopPropagation();
    element.classList.remove("is-dragover");
    document.body.classList.remove("is-dragging");
    upload(kind, event.dataTransfer.files);
  });
}

function initUploads() {
  const inputs = { context: $("#context-input"), targets: $("#target-input") };
  for (const [kind, input] of Object.entries(inputs)) {
    input.addEventListener("change", () => {
      upload(kind, input.files);
      input.value = "";
    });
  }
  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-browse]");
    if (trigger) inputs[trigger.dataset.browse].click();
  });
  for (const zone of $$(".dropzone")) bindDropTarget(zone, zone.dataset.kind);
  bindDropTarget($("#empty-drop"), "targets");
}

// ---------- Rendering ----------

function renderContextList() {
  const docs = state.session?.context_docs ?? [];
  $("#context-count").textContent = docs.length;
  $("#context-list").replaceChildren(...docs.map((doc) =>
    h("li", {}, h("div", { class: "doc-item", title: doc.filename },
      icon("file", "icon doc-icon"),
      h("span", { class: "doc-text" },
        h("span", { class: "doc-name" }, doc.filename),
        h("span", { class: "doc-meta" }, `${doc.file_type.toUpperCase()} · ${doc.chunk_count} chunk${doc.chunk_count === 1 ? "" : "s"}`)),
    ))));
}

function renderTargetList() {
  const docs = state.session?.target_docs ?? [];
  $("#target-count").textContent = docs.length;
  $("#target-list").replaceChildren(...docs.map((doc) => {
    const filled = doc.markers.filter((marker) => marker.proposed_replacement).length;
    return h("li", {}, h("button", {
      class: "doc-item", type: "button", title: doc.filename,
      "aria-current": doc.doc_id === state.activeDocId ? "true" : "false",
      onclick: () => { state.activeDocId = doc.doc_id; render(); },
    },
    h("span", { class: "status-dot", dataset: { status: doc.status }, title: STATUS_LABELS[doc.status] }),
    h("span", { class: "doc-text" },
      h("span", { class: "doc-name" }, doc.filename),
      h("span", { class: "doc-meta" }, `${filled}/${doc.markers.length} zones filled · ${STATUS_LABELS[doc.status]}`)),
    ));
  }));
}

function renderStatusChip(target) {
  const chip = $("#doc-status");
  chip.textContent = STATUS_LABELS[target.status];
  chip.className = `chip ${target.status === "validated" ? "chip-success" : target.status === "in_validation" ? "chip-warning" : ""}`;
}


function render() {
  renderContextList();
  renderTargetList();
  const target = activeTarget();
  $("#empty-state").hidden = Boolean(target);
  $("#doc-view").hidden = !target;
  $("#zones-panel").hidden = !target;
  $("#workspace").classList.toggle("has-panel", Boolean(target));
  if (!target) return;
  $("#doc-name").textContent = target.filename;
  renderStatusChip(target);
}

// ---------- Sidebar sections ----------

function initCollapsibles() {
  for (const section of $$(".side-section")) {
    const header = $(".side-section-header", section);
    header.addEventListener("click", () => {
      const collapsed = section.dataset.collapsed !== "true";
      section.dataset.collapsed = String(collapsed);
      header.setAttribute("aria-expanded", String(!collapsed));
    });
  }
}

// ---------- Drag & drop affordances ----------

function initDragHints() {
  let depth = 0;
  window.addEventListener("dragenter", (event) => {
    if (!event.dataTransfer?.types.includes("Files")) return;
    depth += 1;
    document.body.classList.add("is-dragging");
  });
  window.addEventListener("dragleave", () => {
    depth = Math.max(0, depth - 1);
    if (!depth) document.body.classList.remove("is-dragging");
  });
  window.addEventListener("drop", () => {
    depth = 0;
    document.body.classList.remove("is-dragging");
  });
  // Dropping outside a drop zone must not navigate away from the app.
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => event.preventDefault());
}

// ---------- Boot ----------


initCollapsibles();
initDragHints();
initUploads();
$("#new-session").addEventListener("click", newSession);
$("#load-demo").addEventListener("click", loadDemo);
$("#empty-demo").addEventListener("click", loadDemo);
resumeSession();

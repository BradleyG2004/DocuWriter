// DocuWriter UI entry point (vanilla ES modules, no build step).
import { api, ApiError } from "./js/api.js";
import { $, $$, h, icon } from "./js/dom.js";
import { openPreview } from "./js/preview.js";
import { initThemeToggle } from "./js/theme.js";
import { showToast } from "./js/toast.js";
import { initTooltips } from "./js/tooltip.js";
import { focusZone, renderDocument } from "./js/viewer.js";
import { renderZoneList } from "./js/zones.js";

const SESSION_KEY = "docuwriter-session";
const STATUS_LABELS = { to_fill: "To fill", in_validation: "In review", validated: "Validated" };

const state = {
  session: null,          // last payload from the API
  activeDocId: null,      // selected template
  activeZoneId: null,     // selected completion zone
  zoneStates: new Map(),  // marker id -> "queued" | "pending" while the model works
  freshIds: new Set(),    // zones filled since the last render (entry animation)
  busy: false,            // a generation is running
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
  const button = $("#empty-demo");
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

// ---------- Template library ----------

async function loadTemplate(template) {
  try {
    const payload = await api.createFromTemplate(template.id);
    applySession(payload, { selectDocId: payload.target_docs[0]?.doc_id });
    showToast({ variant: "success", title: `${template.title} loaded`,
      message: `${template.context_files.length} reference document(s) attached. Hit “Fill with AI”.` });
  } catch (error) {
    reportError(error, "Could not load the template", () => loadTemplate(template));
  }
}

function initLibrary() {
  const button = $("#library-btn");
  const menu = $("#library-menu");
  const close = () => {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
  };
  button.addEventListener("click", async () => {
    if (!menu.hidden) return close();
    try {
      const templates = await api.templates();
      menu.replaceChildren(...templates.map((template) => h("li", { role: "none" },
        h("button", {
          type: "button", role: "menuitem",
          onclick: () => { close(); loadTemplate(template); },
        },
        h("span", { class: "lib-title" }, template.title),
        h("span", { class: "lib-desc" }, template.description)))));
      menu.hidden = false;
      button.setAttribute("aria-expanded", "true");
      menu.querySelector("button")?.focus();
    } catch (error) {
      reportError(error, "Could not load the template library");
    }
  });
  document.addEventListener("click", (event) => {
    if (!menu.hidden && !event.target.closest("#library")) close();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !menu.hidden) {
      close();
      button.focus();
    }
  });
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
      onclick: () => { state.activeDocId = doc.doc_id; state.activeZoneId = null; render(); },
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
  updateToolbar(target);
  renderTargetView(target);
}

// ---------- Document viewer & zones panel ----------

const zoneState = (marker) => state.zoneStates.get(marker.placeholder_id) ?? "idle";

function renderZonesPanel(target) {
  $("#zone-count").textContent = target.markers.length;
  $("#panel-legend").hidden = !target.markers.some((marker) => marker.rag_confidence && marker.proposed_replacement);
  renderZoneList($("#zone-list"), target, {
    activeId: state.activeZoneId,
    busy: state.busy,
    zoneState,
    onSelect: (id) => selectZone(id === state.activeZoneId ? null : id, { scroll: true }),
    onSaveProposal: saveProposal,
    onRegenerate: regenerateZone,
    onComment: addComment,
  });
}

async function addComment(markerId, text) {
  const { session_id: sessionId } = state.session;
  const docId = state.activeDocId;
  try {
    replaceMarker(docId, await api.patchMarker(sessionId, docId, markerId, { review_comment: text }));
    render();
    $(`#comment-${CSS.escape(markerId)}`)?.focus();
  } catch (error) {
    reportError(error, "Could not save the comment", () => addComment(markerId, text));
  }
}

function renderTargetView(target) {
  renderDocument($("#paper"), target, { zoneState, freshIds: state.freshIds, onZoneClick: (id) => selectZone(id) });
  state.freshIds = new Set();
  renderZonesPanel(target);
  if (state.activeZoneId) {
    $$("#paper .zone").forEach((zone) =>
      zone.classList.toggle("is-active", zone.dataset.markerId === state.activeZoneId));
  }
}

function selectZone(markerId, { scroll = false } = {}) {
  state.activeZoneId = markerId;
  const target = activeTarget();
  if (!target) return;
  renderZonesPanel(target);
  if (!markerId) {
    $$("#paper .zone.is-active").forEach((zone) => zone.classList.remove("is-active"));
    return;
  }
  const anchored = focusZone($("#paper"), markerId);
  if (scroll && !anchored) {
    showToast({ variant: "info", title: "This zone has no anchor in the text preview",
      message: "It will still be written at its position in the exported file." });
  }
  const item = [...$$("#zone-list .zone-item")].find((li) => li.dataset.markerId === markerId);
  item?.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function replaceMarker(docId, marker) {
  const target = state.session?.target_docs.find((doc) => doc.doc_id === docId);
  if (!target) return;
  target.markers = target.markers.map((item) => item.placeholder_id === marker.placeholder_id ? marker : item);
}

async function saveProposal(markerId, text) {
  const { session_id: sessionId } = state.session;
  const docId = state.activeDocId;
  try {
    replaceMarker(docId, await api.patchMarker(sessionId, docId, markerId, { proposed_replacement: text }));
    const target = activeTarget();
    if (target?.status === "validated") {
      target.status = "in_validation";
      renderStatusChip(target);
      updateToolbar(target);
    }
    renderTargetList();
    renderZonesPanel(target);
    renderDocument($("#paper"), activeTarget(), { zoneState, onZoneClick: (id) => selectZone(id) });
    focusZone($("#paper"), markerId);
  } catch (error) {
    reportError(error, "Could not save your edit", () => saveProposal(markerId, text));
  }
}

// ---------- Generation (streamed) ----------

function setProgress({ active = false, indeterminate = false, ratio = 0, label = "" } = {}) {
  const progress = $("#progress");
  progress.classList.toggle("is-active", active);
  progress.classList.toggle("is-indeterminate", active && indeterminate);
  $("#progress-bar").style.width = active && !indeterminate ? `${Math.round(ratio * 100)}%` : "0";
  $("#progress-label").textContent = label;
}

function updateToolbar(target) {
  const fill = $("#fill-btn");
  const filled = target.markers.some((marker) => marker.proposed_replacement);
  fill.disabled = state.busy || !target.markers.length;
  fill.replaceChildren(state.busy ? h("span", { class: "spinner" }) : icon("sparkles"),
    h("span", {}, state.busy ? "Filling…" : filled ? "Refill with AI" : "Fill with AI"));
  const download = $("#download-btn");
  download.disabled = state.busy || !filled;
  download.title = filled ? "" : "Fill at least one zone first";
  $("#download-btn span").textContent = target.status === "validated" ? "Download" : "Validate & download";
  $("#preview-btn").disabled = state.busy;
  const commented = target.markers.filter((marker) => marker.review_comments.length).length;
  const regen = $("#regen-commented");
  regen.hidden = !commented;
  regen.disabled = state.busy;
  $("#regen-commented span").textContent = `Regenerate commented (${commented})`;
}

// ---------- Preview, validation & download ----------

function triggerDownload(url) {
  const link = h("a", { href: url, download: "" });
  document.body.append(link);
  link.click();
  link.remove();
}

async function validateAndDownload() {
  const target = activeTarget();
  if (!target) return false;
  const { session_id: sessionId } = state.session;
  try {
    if (target.status !== "validated") {
      const result = await api.validate(sessionId, target.doc_id);
      target.status = result.status;
      render();
      showToast({ variant: "success", title: "Document validated",
        message: `completed_${target.filename} is downloading.` });
    }
    triggerDownload(api.downloadUrl(sessionId, target.doc_id));
    return true;
  } catch (error) {
    reportError(error, "Validation failed", validateAndDownload);
    return false;
  }
}

function openTargetPreview() {
  const target = activeTarget();
  if (!target) return;
  const { session_id: sessionId } = state.session;
  const hasProposals = target.markers.some((marker) => marker.proposed_replacement);
  openPreview({
    title: `Preview · ${target.filename}`,
    load: () => api.preview(sessionId, target.doc_id),
    actions: [
      { label: "Close", onClick: (close) => close() },
      ...(hasProposals ? [{
        label: target.status === "validated" ? "Download" : "Validate & download",
        icon: "download", primary: true,
        onClick: async (close) => { if (await validateAndDownload()) close(); },
      }] : []),
    ],
  });
}

async function fillTarget({ onlyCommented = false } = {}) {
  const target = activeTarget();
  if (!target || state.busy) return;
  const { session_id: sessionId } = state.session;
  const docId = target.doc_id;
  let total = 0;
  let done = 0;
  state.busy = true;
  setProgress({ active: true, indeterminate: true, label: "Retrieving context…" });
  render();
  try {
    await api.fillStream(sessionId, docId, { only_commented: onlyCommented }, (event) => {
      if (event.type === "started") {
        total = event.total_markers;
        event.batches.flat().forEach((id) => state.zoneStates.set(id, "queued"));
        setProgress({ active: true, ratio: 0, label: `0 of ${total} zones` });
      } else if (event.type === "batch_started") {
        event.marker_ids.forEach((id) => state.zoneStates.set(id, "pending"));
        setProgress({ active: true, ratio: done / total,
          label: `Batch ${event.batch_index}/${event.total_batches} · ${done} of ${total} zones` });
      } else if (event.type === "batch_completed") {
        for (const marker of event.markers) {
          replaceMarker(docId, marker);
          state.freshIds.add(marker.placeholder_id);
        }
        const finished = [...state.zoneStates].filter(([, value]) => value === "pending").map(([id]) => id);
        finished.forEach((id) => state.zoneStates.delete(id));
        done += finished.length;
        setProgress({ active: true, ratio: done / total, label: `${done} of ${total} zones` });
      } else if (event.type === "done") {
        const doc = state.session.target_docs.find((item) => item.doc_id === docId);
        if (doc) doc.status = event.status;
      }
      render();
    });
    showToast({ variant: "success", title: `${done} zone${done === 1 ? "" : "s"} filled`,
      message: "Review the highlighted text, then preview or download the document." });
  } catch (error) {
    reportError(error, "Generation failed", () => fillTarget({ onlyCommented }));
  } finally {
    state.busy = false;
    state.zoneStates.clear();
    setProgress();
    render();
  }
}

async function regenerateZone(markerId) {
  const { session_id: sessionId } = state.session;
  const docId = state.activeDocId;
  state.busy = true;
  state.zoneStates.set(markerId, "pending");
  render();
  try {
    const marker = await api.regenerateMarker(sessionId, docId, markerId);
    replaceMarker(docId, marker);
    state.freshIds.add(markerId);
    const target = state.session.target_docs.find((doc) => doc.doc_id === docId);
    if (target) target.status = "in_validation";
  } catch (error) {
    reportError(error, "Regeneration failed", () => regenerateZone(markerId));
  } finally {
    state.busy = false;
    state.zoneStates.delete(markerId);
    render();
  }
}

// ---------- Model badge ----------

const PROVIDERS = { ollama: { name: "Ollama", icon: "cpu", where: "runs locally" },
  openai: { name: "OpenAI", icon: "cloud", where: "cloud API" } };

async function loadModelBadge() {
  const badge = $("#model-badge");
  try {
    const config = await api.llmConfig();
    const provider = PROVIDERS[config.provider] ?? { name: config.provider, icon: "cpu", where: "" };
    $("#model-label").textContent = `${provider.name} · ${config.model}`;
    badge.querySelector("use").setAttribute("href", `#i-${provider.icon}`);
    badge.title = `${provider.name} (${provider.where}) — ${config.base_url}`;
    badge.classList.remove("is-unknown");
  } catch {
    $("#model-label").textContent = "model unavailable";
  }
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
initTooltips();
initThemeToggle($("#theme-toggle"));
initUploads();
$("#new-session").addEventListener("click", newSession);
$("#empty-demo").addEventListener("click", loadDemo);
initLibrary();
$("#fill-btn").addEventListener("click", () => fillTarget());
$("#preview-btn").addEventListener("click", openTargetPreview);
$("#regen-commented").addEventListener("click", () => fillTarget({ onlyCommented: true }));
$("#download-btn").addEventListener("click", validateAndDownload);
loadModelBadge();
resumeSession();

// DocuWriter UI entry point (vanilla ES modules, no build step).
import { $, $$ } from "./js/dom.js";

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

initCollapsibles();
initDragHints();

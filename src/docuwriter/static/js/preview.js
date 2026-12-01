// Preview modal: the document exactly as it will be downloaded.
import { h, icon } from "./dom.js";

// The HTML comes from a user-supplied .docx: render it in a fully sandboxed iframe
// (no scripts, opaque origin) with a print-like stylesheet.
const PREVIEW_CSS = `
  body { margin: 0; padding: 56px 64px; color: #0A0A0A; background: #FFFFFF;
    font: 15px/1.65 -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; }
  h1, h2, h3, h4 { letter-spacing: -0.01em; line-height: 1.3; }
  h1 { font-size: 26px; } h2 { font-size: 19px; margin-top: 28px; }
  table { border-collapse: collapse; width: 100%; margin: 12px 0; }
  td, th { border: 1px solid #D4D4D4; padding: 8px 10px; vertical-align: top; }
  mark { background: #FDE68A; padding: 0 2px; border-radius: 2px; }
  img { max-width: 100%; }
`;

function htmlFrame(html) {
  const frame = h("iframe", { title: "Document preview", sandbox: "" });
  frame.srcdoc = `<!doctype html><html><head><meta charset="utf-8"><style>${PREVIEW_CSS}</style></head>`
    + `<body>${html}</body></html>`;
  return frame;
}

function pageImages(preview) {
  const pages = preview.pages.map((src, index) => h("img", { src, alt: `Page ${index + 1}`, loading: "lazy" }));
  const truncated = preview.total_pages > preview.pages.length
    ? h("p", {}, `Showing the first ${preview.pages.length} of ${preview.total_pages} pages.`) : null;
  return h("div", { class: "preview-pages" }, pages, truncated);
}

/**
 * openPreview({ title, load: () => Promise<preview>, actions: [{ label, icon, primary, onClick }] })
 * Returns a close() function.
 */
export function openPreview({ title, load, actions = [] }) {
  const previousFocus = document.activeElement;
  const body = h("div", { class: "modal-body" },
    h("div", { class: "modal-loading" }, h("span", { class: "spinner" }), "Rendering the final document…"));
  const closeButton = h("button", { class: "btn btn-ghost btn-icon", type: "button", "aria-label": "Close preview" },
    icon("x"));
  const footer = h("div", { class: "modal-footer" },
    h("span", { class: "chip" }, icon("lock"), "Read-only preview"),
    h("span", { class: "spacer" }),
    actions.map((action) => h("button", {
      class: `btn ${action.primary ? "btn-primary" : ""}`, type: "button",
      onclick: () => action.onClick(close),
    }, action.icon ? icon(action.icon) : null, action.label)));
  const backdrop = h("div", { class: "modal-backdrop" },
    h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title },
      h("div", { class: "modal-header" }, icon("eye"), h("h2", {}, title), h("span", { class: "spacer" }), closeButton),
      body, footer));

  function onKey(event) {
    if (event.key === "Escape") close();
  }

  function close() {
    if (backdrop.classList.contains("is-leaving")) return;
    backdrop.classList.add("is-leaving");
    document.removeEventListener("keydown", onKey);
    backdrop.addEventListener("animationend", () => backdrop.remove(), { once: true });
    previousFocus?.focus?.();
  }

  closeButton.addEventListener("click", close);
  backdrop.addEventListener("click", (event) => { if (event.target === backdrop) close(); });
  document.addEventListener("keydown", onKey);
  document.body.append(backdrop);
  closeButton.focus();

  load().then((preview) => {
    body.replaceChildren(preview.format === "html" ? htmlFrame(preview.html) : pageImages(preview));
  }).catch((error) => {
    body.replaceChildren(h("div", { class: "modal-loading" }, icon("alert"),
      error?.message ?? "The preview could not be rendered."));
  });
  return close;
}

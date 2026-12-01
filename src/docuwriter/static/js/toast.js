// Toast notifications. Errors stay until dismissed; others fade after a few seconds.
import { $, h, icon } from "./dom.js";

const ICONS = { error: "alert", success: "check", info: "info" };

function dismiss(toast) {
  if (!toast.isConnected || toast.classList.contains("is-leaving")) return;
  toast.classList.add("is-leaving");
  toast.addEventListener("animationend", () => toast.remove(), { once: true });
}

/**
 * showToast({ variant: "error" | "success" | "info", title, message, actions: [{ label, onClick, primary }] })
 * Returns a function that dismisses the toast.
 */
export function showToast({ variant = "info", title, message = "", actions = [], timeout } = {}) {
  const close = h("button", { class: "btn btn-ghost btn-icon toast-close", type: "button", "aria-label": "Dismiss" },
    icon("x"));
  const toast = h("div", { class: `toast toast-${variant}`, role: variant === "error" ? "alert" : "status" },
    h("span", { class: "toast-icon" }, icon(ICONS[variant] ?? "info")),
    h("div", {},
      h("div", { class: "toast-title" }, title),
      message ? h("div", { class: "toast-message" }, message) : null,
      actions.length ? h("div", { class: "toast-actions" }, actions.map((action) =>
        h("button", {
          class: `btn btn-sm ${action.primary ? "btn-primary" : ""}`,
          type: "button",
          onclick: () => { dismiss(toast); action.onClick(); },
        }, action.label))) : null,
    ),
    close,
  );
  close.addEventListener("click", () => dismiss(toast));
  $("#toasts").append(toast);
  const delay = timeout ?? (variant === "error" ? 0 : 4500);
  if (delay) setTimeout(() => dismiss(toast), delay);
  return () => dismiss(toast);
}

// Right-hand panel: one entry per completion zone, with an inline editor for the active one.
import { h, icon } from "./dom.js";
import { zoneHint, zoneName } from "./viewer.js";

const CONFIDENCE = {
  high: { label: "High context", variant: "chip-success" },
  moderate: { label: "Moderate context", variant: "chip-warning" },
  low: { label: "Low context — review carefully", variant: "chip-danger" },
};

/** Colour badge telling how much evidence the retriever found for this zone. */
export function confidenceBadge(marker) {
  const level = CONFIDENCE[marker.rag_confidence];
  if (!level || !marker.proposed_replacement) return null;
  const source = marker.rag_source ? ` in ${marker.rag_source}` : "";
  return h("span", {
    class: `chip ${level.variant}`,
    dataset: { tooltip: `Best BM25 match${source}: ${Number(marker.rag_score ?? 0).toFixed(2)} per query term` },
  }, h("span", { class: "dot" }), level.label);
}

function sourceLine(marker) {
  if (!marker.proposed_replacement || !marker.rag_confidence) return null;
  return h("div", { class: "zone-source" },
    marker.rag_source ? ["Grounded mostly in ", h("strong", {}, marker.rag_source)]
      : "No matching passage in your context documents — the model wrote this from general knowledge.");
}

function zoneDetail(marker, handlers) {
  const proposal = h("textarea", {
    class: "textarea", rows: "5", id: `proposal-${marker.placeholder_id}`,
    placeholder: "No proposal yet. Use “Fill with AI” or write the text yourself.",
  });
  proposal.value = marker.proposed_replacement;
  proposal.addEventListener("change", () => handlers.onSaveProposal(marker.placeholder_id, proposal.value));

  const commentInput = h("input", {
    class: "input", id: `comment-${marker.placeholder_id}`, maxlength: "500",
    placeholder: "e.g. Mention the Multi-AZ setup",
  });
  const commentForm = h("form", { class: "comment-form" },
    commentInput,
    h("button", { class: "btn btn-sm", type: "submit" }, icon("message"), "Add"));
  commentForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = commentInput.value.trim();
    if (text) handlers.onComment(marker.placeholder_id, text);
  });

  return h("div", { class: "zone-detail" },
    h("div", {},
      h("label", { class: "field-label", for: proposal.id }, "Proposed text"),
      proposal),
    sourceLine(marker),
    h("div", {},
      h("label", { class: "field-label", for: commentInput.id }, "Review feedback for the model"),
      marker.review_comments.length
        ? h("ul", { class: "comment-list" }, marker.review_comments.map((comment) => h("li", {}, comment)))
        : null,
      commentForm),
    h("div", { class: "zone-detail-actions" },
      h("button", {
        class: "btn btn-sm", type: "button", disabled: handlers.busy,
        onclick: () => handlers.onRegenerate(marker.placeholder_id),
      }, icon("refresh"), "Regenerate this zone")),
  );
}

/**
 * handlers: { activeId, busy, zoneState(marker), onSelect(id), onSaveProposal(id, text), onRegenerate(id) }
 */
export function renderZoneList(list, target, handlers) {
  if (!target.markers.length) {
    list.replaceChildren(h("li", { class: "panel-empty" },
      "No zones detected in this template. Wrap the parts to fill with ",
      h("code", {}, "<here>instruction</here>"), " tags, then upload it again."));
    return;
  }
  list.replaceChildren(...target.markers.map((marker, index) => {
    const active = marker.placeholder_id === handlers.activeId;
    const zoneState = handlers.zoneState(marker);
    const state = zoneState === "pending" ? "pending" : marker.proposed_replacement ? "filled" : "empty";
    return h("li", {
      class: `zone-item${active ? " is-active" : ""}`,
      dataset: { state, markerId: marker.placeholder_id },
    },
    h("button", {
      class: "zone-head", type: "button", "aria-expanded": String(active),
      dataset: { tooltip: marker.user_instruction },
      onclick: () => handlers.onSelect(marker.placeholder_id),
    },
    h("span", { class: "zone-state", "aria-hidden": "true" }),
    h("span", { class: "zone-name" }, zoneName(marker, index)),
    h("span", { class: "zone-hint" }, zoneHint(marker)),
    h("span", { class: "zone-badges" }, confidenceBadge(marker),
      marker.review_comments.length
        ? h("span", { class: "chip chip-accent" }, icon("message"), String(marker.review_comments.length))
        : null),
    ),
    active ? zoneDetail(marker, handlers) : null);
  }));
}

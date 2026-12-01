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

  return h("div", { class: "zone-detail" },
    h("div", {},
      h("label", { class: "field-label", for: proposal.id }, "Proposed text"),
      proposal),
    sourceLine(marker),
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
    h("span", { class: "zone-badges" }, confidenceBadge(marker)),
    ),
    active ? zoneDetail(marker, handlers) : null);
  }));
}

// Right-hand panel: one entry per completion zone, with an inline editor for the active one.
import { h, icon } from "./dom.js";
import { zoneHint, zoneName } from "./viewer.js";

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
    h("span", { class: "zone-badges" }, ...(handlers.badges?.(marker) ?? [])),
    ),
    active ? zoneDetail(marker, handlers) : null);
  }));
}

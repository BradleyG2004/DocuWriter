// Read-only rendering of a parsed template, with completion zones highlighted in place.
import { h } from "./dom.js";

const HINT_LENGTH = 60;

/** Last section title without the parser's auto numbering ("1 Doc / 1.1 2. Security" -> "2. Security"). */
function sectionTitle(sectionPath) {
  const last = (sectionPath || "").split(/\s+[/>]\s+/).at(-1) ?? "";
  return last.replace(/^\d+(\.\d+)*\s+/, "").trim();
}

function truncate(text, length) {
  const clean = (text || "").replace(/\s+/g, " ").trim();
  return clean.length > length ? `${clean.slice(0, length - 1).trimEnd()}…` : clean;
}

/** Semantic zone name: section title, else the first 60 chars of the instruction, else a numbered fallback. */
export function zoneName(marker, index) {
  return sectionTitle(marker.section_path) || truncate(marker.user_instruction, HINT_LENGTH)
    || `Untitled zone #${index + 1}`;
}

export function zoneHint(marker) {
  return truncate(marker.user_instruction, HINT_LENGTH);
}

const sameCoords = (a, b) => Array.isArray(a) && a.length === 3 && a.every((value, i) => value === b[i]);

/** Character ranges of the zones that live inside `text`. */
function rangesFor(text, markers) {
  const ranges = [];
  for (const marker of markers) {
    if (marker.raw_tag) {
      let from = 0;
      let index;
      // Several zones can share the same tag text: take the first unused occurrence.
      while ((index = text.indexOf(marker.raw_tag, from)) >= 0
        && ranges.some((range) => range.start === index)) from = index + 1;
      if (index >= 0) ranges.push({ start: index, end: index + marker.raw_tag.length, marker });
    } else if (marker.mode === "selection" && Number.isInteger(marker.start_offset)
      && Number.isInteger(marker.end_offset) && marker.end_offset <= text.length) {
      ranges.push({ start: marker.start_offset, end: marker.end_offset, marker });
    }
  }
  ranges.sort((a, b) => a.start - b.start);
  return ranges.filter((range, i) => i === 0 || range.start >= ranges[i - 1].end);
}

function zoneElement(marker, ctx) {
  const state = ctx.zoneState(marker);
  const filled = Boolean(marker.proposed_replacement);
  const text = filled ? marker.proposed_replacement : (marker.user_instruction || marker.selected_text || "…");
  const element = h("span", {
    class: `zone zone--${filled ? "filled" : "empty"}${state === "pending" ? " zone--pending" : ""}${state === "queued" ? " zone--queued" : ""}`,
    role: "button",
    tabindex: "0",
    dataset: { markerId: marker.placeholder_id, confidence: filled ? marker.rag_confidence ?? "" : "" },
    "aria-label": `Zone: ${marker.user_instruction}`,
  }, text);
  if (ctx.freshIds?.has(marker.placeholder_id)) element.classList.add("is-new");
  element.addEventListener("click", () => ctx.onZoneClick(marker.placeholder_id));
  element.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      ctx.onZoneClick(marker.placeholder_id);
    }
  });
  ctx.placed.add(marker.placeholder_id);
  return element;
}

function textWithZones(text, markers, ctx) {
  const nodes = [];
  let cursor = 0;
  for (const range of rangesFor(text, markers)) {
    if (range.start > cursor) nodes.push(text.slice(cursor, range.start));
    nodes.push(zoneElement(range.marker, ctx));
    cursor = range.end;
  }
  if (cursor < text.length) nodes.push(text.slice(cursor));
  return nodes;
}

function renderTable(block, ctx) {
  const rows = (block.rows || []).map((row) => h("tr", {}, row.map((cell) => {
    const coords = [block.table_index, cell.row_idx, cell.col_idx];
    const markers = ctx.markers.filter((marker) => sameCoords(marker.table_coords, coords));
    const text = String(cell.text ?? "");
    const tagged = markers.filter((marker) => marker.raw_tag);
    const wholeCell = markers.filter((marker) => !marker.raw_tag);
    return h("td", {}, textWithZones(text, tagged, ctx), wholeCell.map((marker) => zoneElement(marker, ctx)));
  })));
  return h("table", {}, h("tbody", {}, rows));
}

function renderTextBlock(block, ctx) {
  const ids = new Set(block.marker_ids || []);
  const inline = ctx.markers.filter((marker) => ids.has(marker.placeholder_id)
    || (marker.mode === "selection" && marker.paragraph_index === block.paragraph_index && !marker.table_coords));
  const children = textWithZones(String(block.text ?? ""), inline, ctx);
  if (block.block_type === "heading") {
    const level = Math.min(Math.max(Number(block.level) || 2, 1), 4);
    return h(`h${level}`, {}, children);
  }
  return h("p", {}, children);
}

/**
 * Render `target` into `paper`. Returns the ids of zones that could not be anchored
 * in the text (e.g. free-form PDF areas), which the zone list still shows.
 *
 * ctx: { zoneState(marker) -> "idle" | "queued" | "pending", onZoneClick(id), freshIds: Set }
 */
export function renderDocument(paper, target, ctx) {
  const context = { ...ctx, markers: target.markers, placed: new Set() };
  const nodes = [];
  let page = null;
  for (const block of target.blocks) {
    if (target.file_type === "pdf" && block.page_number && block.page_number !== page) {
      page = block.page_number;
      nodes.push(h("div", { class: "page-break" }, `Page ${page}`));
    }
    nodes.push(block.block_type === "table" ? renderTable(block, context) : renderTextBlock(block, context));
    const insertions = target.markers.filter((marker) => marker.mode === "insert_after"
      && marker.paragraph_index === block.paragraph_index && block.block_type !== "table");
    if (insertions.length) nodes.push(h("p", {}, insertions.map((marker) => zoneElement(marker, context))));
  }
  paper.replaceChildren(...nodes);
  return target.markers.map((marker) => marker.placeholder_id).filter((id) => !context.placed.has(id));
}

/** Scroll the zone into view and play the 400ms pulse. */
export function focusZone(paper, markerId) {
  const zones = [...paper.querySelectorAll(".zone")].filter((zone) => zone.dataset.markerId === markerId);
  paper.querySelectorAll(".zone.is-active").forEach((zone) => zone.classList.remove("is-active"));
  if (!zones.length) return false;
  zones[0].scrollIntoView({ behavior: "smooth", block: "center" });
  for (const zone of zones) {
    zone.classList.add("is-active");
    zone.classList.remove("is-pulsing");
    void zone.offsetWidth; // restart the animation
    zone.classList.add("is-pulsing");
    zone.addEventListener("animationend", () => zone.classList.remove("is-pulsing"), { once: true });
  }
  return true;
}

// One shared tooltip for every element with a data-tooltip attribute.
import { $ } from "./dom.js";

export function initTooltips() {
  const tooltip = $("#tooltip");
  let current = null;

  const hide = () => {
    current = null;
    tooltip.classList.remove("is-visible");
  };

  document.addEventListener("mouseover", (event) => {
    const anchor = event.target.closest("[data-tooltip]");
    if (anchor === current) return;
    if (!anchor || !anchor.dataset.tooltip) return hide();
    current = anchor;
    tooltip.textContent = anchor.dataset.tooltip;
    const rect = anchor.getBoundingClientRect();
    const width = Math.min(320, tooltip.offsetWidth || 320);
    const left = Math.min(Math.max(8, rect.left), window.innerWidth - width - 8);
    const below = rect.bottom + 8;
    const top = below + tooltip.offsetHeight > window.innerHeight ? rect.top - tooltip.offsetHeight - 8 : below;
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
    tooltip.classList.add("is-visible");
  });
  document.addEventListener("scroll", hide, true);
}

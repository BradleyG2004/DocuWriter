// Light/dark theme: follows the OS until the user picks one, then remembers it.
import { setIcon } from "./dom.js";

const STORAGE_KEY = "docuwriter-theme";
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
const root = document.documentElement;

function storedTheme() {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    return value === "dark" || value === "light" ? value : null;
  } catch {
    return null;
  }
}

const effectiveTheme = () => storedTheme() ?? (systemDark.matches ? "dark" : "light");

function apply(theme, button) {
  root.classList.toggle("dark", theme === "dark");
  root.classList.toggle("light", theme === "light");
  // Show the icon of the theme the button switches to.
  setIcon(button, theme === "dark" ? "sun" : "moon");
  button.setAttribute("aria-label", theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
  button.setAttribute("aria-pressed", String(theme === "dark"));
}

export function initThemeToggle(button) {
  apply(effectiveTheme(), button);
  button.addEventListener("click", () => {
    const next = effectiveTheme() === "dark" ? "light" : "dark";
    try { localStorage.setItem(STORAGE_KEY, next); } catch { /* not persisted, still applied */ }
    apply(next, button);
  });
  systemDark.addEventListener("change", () => {
    if (!storedTheme()) apply(effectiveTheme(), button);
  });
}

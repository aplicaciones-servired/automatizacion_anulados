import { Formatters } from "./Formatters.js";

export type ThemeMode = "dark" | "light";

export class ThemeManager {
  private readonly storageKey = "bot_theme";
  private button: HTMLButtonElement | null = null;

  init(buttonId = "btn-theme"): void {
    this.button = Formatters.byId<HTMLButtonElement>(buttonId);
    const saved = localStorage.getItem(this.storageKey) === "light" ? "light" : "dark";
    this.apply(saved);

    this.button.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
      this.apply(current === "dark" ? "light" : "dark");
    });
  }

  apply(mode: ThemeMode): void {
    const resolved: ThemeMode = mode === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", resolved);
    localStorage.setItem(this.storageKey, resolved);
    if (this.button) {
      this.button.textContent = resolved === "dark" ? "☀ Claro" : "🌙 Oscuro";
    }
  }
}

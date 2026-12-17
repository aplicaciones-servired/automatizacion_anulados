export type ThemeMode = "dark" | "light";

const STORAGE_KEY = "bot_anulados_theme";

export class ThemeService {
  static getTheme(): ThemeMode {
    try {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved === "light" || saved === "dark") return saved;
    } catch {
      // ignore storage errors
    }
    return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  static apply(theme: ThemeMode): ThemeMode {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // ignore storage errors
    }
    return theme;
  }

  static toggle(): ThemeMode {
    const next: ThemeMode = ThemeService.getTheme() === "dark" ? "light" : "dark";
    return ThemeService.apply(next);
  }
}

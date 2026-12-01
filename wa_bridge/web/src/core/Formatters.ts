export class Formatters {
  static byId<T extends HTMLElement>(id: string): T {
    const el = document.getElementById(id);
    if (!el) {
      throw new Error(`Elemento DOM no encontrado: #${id}`);
    }
    return el as T;
  }

  static escapeHtml(val: unknown): string {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  static money(val: unknown): string {
    const n = Number(val || 0);
    return "$ " + (Number.isFinite(n) ? n.toLocaleString("es-CO") : "0");
  }

  static uptime(sec: unknown): string {
    const s = Math.max(0, Number(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rem = Math.floor(s % 60);
    if (h > 0) return `${h}h ${m}m`;
    if (m > 0) return `${m}m ${rem}s`;
    return `${rem}s`;
  }

  static shortTime(iso: string | null | undefined): string {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) {
      return String(iso).slice(11, 19) || String(iso);
    }
    return d.toLocaleTimeString("es-CO", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  static dateTime(iso: string | null | undefined): string {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString("es-CO");
  }

  static estadoPillHtml(estado: string | null | undefined): string {
    const e = String(estado || "").toUpperCase();
    let cls = "pill-muted";
    if (e === "ANULADO") cls = "pill-ok";
    else if (e === "REVISION_MANUAL" || e === "DRY_RUN") cls = "pill-warn";
    else if (e === "RECHAZADO" || e === "ERROR") cls = "pill-err";
    else if (e === "DUPLICADO") cls = "pill-dup";
    return `<span class="pill ${cls}">${Formatters.escapeHtml(e || "—")}</span>`;
  }

  static zonaLabel(zona: string | null | undefined): string {
    if (String(zona) === "39628") return "39628 · SERVIRED";
    if (String(zona) === "39627") return "39627 · MULTIRED";
    return zona ? String(zona) : "Ambas";
  }

  static copyText(text: string, onCopied?: (copied: string) => void): void {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard
        .writeText(text)
        .then(() => onCopied?.(text))
        .catch(() => Formatters.fallbackCopy(text, onCopied));
      return;
    }
    Formatters.fallbackCopy(text, onCopied);
  }

  private static fallbackCopy(text: string, onCopied?: (copied: string) => void): void {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      onCopied?.(text);
    } catch {
      // ignore clipboard errors
    }
    ta.remove();
  }
}

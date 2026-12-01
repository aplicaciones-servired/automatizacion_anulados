import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import type { LogItem, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class LogsView extends BaseView {
  readonly tabId: TabId = "logs";
  readonly title = "Logs en Vivo del Sistema";

  private readonly api: ApiClient;
  private logs: LogItem[] = [];

  constructor(api: ApiClient) {
    super();
    this.api = api;
  }

  mount(): void {
    Formatters.byId<HTMLInputElement>("log-search").addEventListener("input", () => this.render());
    Formatters.byId<HTMLSelectElement>("log-level").addEventListener("change", () => this.render());
    Formatters.byId<HTMLSelectElement>("log-source").addEventListener("change", () => this.render());

    Formatters.byId<HTMLButtonElement>("btn-clear-logs").addEventListener("click", () => {
      this.logs = [];
      this.render();
    });

    Formatters.byId<HTMLButtonElement>("btn-download-logs").addEventListener("click", () => {
      const txt = this.logs.map((l) => `${l.ts} [${l.level}] [${l.source}] ${l.message}`).join("\n");
      const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `bot-anulados-logs-${new Date().toISOString().slice(0, 10)}.txt`;
      a.click();
      URL.revokeObjectURL(a.href);
    });
  }

  onActivate(): void {
    this.render();
  }

  async load(): Promise<void> {
    const data = await this.api.getLogs();
    this.logs = data.items || [];
    this.render();
  }

  append(item: LogItem, isActiveTab: boolean): void {
    this.logs.push(item);
    if (this.logs.length > 600) {
      this.logs.shift();
    }
    if (isActiveTab) {
      this.render();
    } else {
      this.updateErrorBadge();
    }
  }

  private updateErrorBadge(): void {
    const errCount = this.logs.filter((l) => l.level === "ERROR").length;
    const errBadge = Formatters.byId<HTMLElement>("nav-logs-err");
    errBadge.textContent = String(errCount);
    errBadge.classList.toggle("hidden", errCount === 0);
  }

  render(): void {
    const q = Formatters.byId<HTMLInputElement>("log-search").value.trim().toLowerCase();
    const lvl = Formatters.byId<HTMLSelectElement>("log-level").value;
    const src = Formatters.byId<HTMLSelectElement>("log-source").value;

    let warnCount = 0;
    let errCount = 0;
    for (const l of this.logs) {
      if (l.level === "WARN") warnCount++;
      if (l.level === "ERROR") errCount++;
    }

    Formatters.byId<HTMLElement>("log-warn-badge").textContent = `WARN: ${warnCount}`;
    Formatters.byId<HTMLElement>("log-err-badge").textContent = `ERROR: ${errCount}`;
    this.updateErrorBadge();

    const filtered = this.logs.filter((l) => {
      if (lvl && l.level !== lvl) return false;
      if (src && l.source !== src) return false;
      if (
        q &&
        !(
          String(l.message || "").toLowerCase().includes(q) ||
          String(l.source || "").toLowerCase().includes(q)
        )
      ) {
        return false;
      }
      return true;
    });

    const el = Formatters.byId<HTMLDivElement>("log-console");
    el.innerHTML = filtered
      .slice(-400)
      .map(
        (l) => `
        <div class="log-line">
          <span class="log-ts">${Formatters.escapeHtml(Formatters.shortTime(l.ts))}</span>
          <span class="log-lvl ${Formatters.escapeHtml(l.level)}">${Formatters.escapeHtml(l.level)}</span>
          <span class="log-src">[${Formatters.escapeHtml(l.source || "SYS")}]</span>
          <span>${Formatters.escapeHtml(l.message)}</span>
        </div>`
      )
      .join("");

    if (Formatters.byId<HTMLInputElement>("log-autoscroll").checked) {
      el.scrollTop = el.scrollHeight;
    }
  }
}

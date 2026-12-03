import { ToastManager } from "../components/ToastManager.js";
import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import type { RecordItem, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class RecordsView extends BaseView {
  readonly tabId: TabId = "records";
  readonly title = "Registros de Anulaciones";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly onUnfilteredTopLoaded: (recent: RecordItem[]) => void;

  private offset = 0;
  private readonly limit = 25;
  private total = 0;
  private estado = "";
  private searchTimer: number | undefined;

  constructor(api: ApiClient, toast: ToastManager, onUnfilteredTopLoaded: (recent: RecordItem[]) => void) {
    super();
    this.api = api;
    this.toast = toast;
    this.onUnfilteredTopLoaded = onUnfilteredTopLoaded;
  }

  mount(): void {
    Formatters.byId<HTMLDivElement>("status-chips").addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const chip = target?.closest(".chip") as HTMLElement | null;
      if (!chip) return;
      document.querySelectorAll("#status-chips .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      this.estado = chip.dataset.estado || "";
      this.offset = 0;
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLInputElement>("rec-search").addEventListener("input", () => {
      window.clearTimeout(this.searchTimer);
      this.searchTimer = window.setTimeout(() => {
        this.offset = 0;
        void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
      }, 250);
    });

    Formatters.byId<HTMLSelectElement>("rec-zona").addEventListener("change", () => {
      this.offset = 0;
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLButtonElement>("btn-refresh-records").addEventListener("click", () => {
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLButtonElement>("btn-prev-page").addEventListener("click", () => {
      this.offset = Math.max(0, this.offset - this.limit);
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLButtonElement>("btn-next-page").addEventListener("click", () => {
      this.offset += this.limit;
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLButtonElement>("btn-export-csv").addEventListener("click", () => {
      const params = new URLSearchParams({
        estado: this.estado,
        zona: Formatters.byId<HTMLSelectElement>("rec-zona").value,
        search: Formatters.byId<HTMLInputElement>("rec-search").value.trim(),
      });
      window.location.href = `/api/records/export.csv?${params.toString()}`;
    });
  }

  onActivate(): Promise<void> {
    return this.load();
  }

  selectEstado(estado: string): void {
    this.estado = estado || "";
    this.offset = 0;
    document.querySelectorAll<HTMLElement>("#status-chips .chip").forEach((c) => {
      c.classList.toggle("active", (c.dataset.estado || "") === this.estado);
    });
  }

  async load(): Promise<void> {
    const search = Formatters.byId<HTMLInputElement>("rec-search").value.trim();
    const zona = Formatters.byId<HTMLSelectElement>("rec-zona").value;

    const data = await this.api.getRecords({
      estado: this.estado,
      zona,
      search,
      limit: this.limit,
      offset: this.offset,
    });

    this.total = Number(data.total || 0);
    const items = data.items || [];

    Formatters.byId<HTMLElement>("rec-count-label").textContent = `${this.total} registros`;
    const page = Math.floor(this.offset / this.limit) + 1;
    const totalPages = Math.max(1, Math.ceil(this.total / this.limit));
    Formatters.byId<HTMLElement>("page-label").textContent = `Página ${page} de ${totalPages}`;
    Formatters.byId<HTMLButtonElement>("btn-prev-page").disabled = this.offset <= 0;
    Formatters.byId<HTMLButtonElement>("btn-next-page").disabled = this.offset + this.limit >= this.total;

    Formatters.byId<HTMLElement>("records-tbody").innerHTML = items.length
      ? items
          .map(
            (r) => `
          <tr>
            <td class="mono soft">#${r.id}</td>
            <td style="white-space: nowrap;">${Formatters.escapeHtml(Formatters.dateTime(r.created_at))}</td>
            <td><div><strong>${Formatters.escapeHtml(Formatters.zonaLabel(r.zona))}</strong></div><div class="muted" style="font-size: 11.5px;">${Formatters.escapeHtml(r.grupo)}</div></td>
            <td>${Formatters.escapeHtml(r.remitente || "—")}</td>
            <td class="mono">${Formatters.escapeHtml(r.serie || "—")} · ${Formatters.escapeHtml(r.numero || "—")}</td>
            <td>${Formatters.escapeHtml(r.motivo || "—")}</td>
            <td style="white-space: nowrap;">${Formatters.money(r.valor)}</td>
            <td>${Formatters.estadoPillHtml(r.estado)}${
              r.resuelto_at
                ? `<div class="muted" style="font-size: 11px; margin-top: 3px; color: var(--ok);">✓ Resuelto</div>`
                : ""
            }</td>
            <td>${
              r.codigo_generado
                ? `<button class="btn btn-xs mono copy-code-btn" data-code="${Formatters.escapeHtml(r.codigo_generado)}" title="Copiar código">${Formatters.escapeHtml(r.codigo_generado)} ⧉</button>`
                : "—"
            }</td>
            <td class="truncate" title="${Formatters.escapeHtml(r.detalle || "")}">${Formatters.escapeHtml(r.detalle || "—")}</td>
            <td>
              <div style="display: flex; gap: 4px; flex-wrap: nowrap;">
                <button class="btn btn-xs btn-primary view-rec-btn" data-id="${r.id}">Ver</button>
                <button class="btn btn-xs edit-rec-btn" data-id="${r.id}" title="Editar registro #${r.id}">Editar</button>
              </div>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="11" class="muted" style="text-align: center; padding: 26px;">No hay solicitudes que coincidan con el filtro.</td></tr>`;

    if (!this.estado && !search && !zona && this.offset === 0) {
      this.onUnfilteredTopLoaded(items.slice(0, 8));
    }
  }
}

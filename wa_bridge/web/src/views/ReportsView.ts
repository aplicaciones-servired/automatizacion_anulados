import { ToastManager } from "../components/ToastManager.js";
import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import { ColumnPickerComponent } from "../reports/ColumnPickerComponent.js";
import { ReportRenderer } from "../reports/ReportRenderer.js";
import { ReportQueryState } from "../reports/ReportState.js";
import { ReportTemplateStore } from "../reports/ReportTemplateStore.js";
import type {
  CustomReportResponse,
  ReportDrilldownTarget,
  ReportExportFormat,
  ReportMetadataResponse,
  ReportSourceId,
  ReportTypeId,
  TabId,
} from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class ReportsView extends BaseView {
  readonly tabId: TabId = "reports";
  readonly title = "Generador de Reportes Personalizados";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly state = new ReportQueryState();
  private readonly templateStore = new ReportTemplateStore();
  private readonly renderer = new ReportRenderer();
  private readonly drilldownMap = new Map<number, ReportDrilldownTarget>();

  private columnPicker!: ColumnPickerComponent;
  private metadata: ReportMetadataResponse | null = null;
  private lastReport: CustomReportResponse | null = null;
  private loadingMeta: Promise<void> | null = null;
  private searchTimer: number | null = null;

  constructor(api: ApiClient, toast: ToastManager) {
    super();
    this.api = api;
    this.toast = toast;
  }

  mount(): void {
    this.columnPicker = new ColumnPickerComponent({
      selectedEl: Formatters.byId("rep-selected-cols"),
      catalogEl: Formatters.byId("rep-field-catalog"),
      countEl: Formatters.byId("rep-cols-count"),
      searchInput: Formatters.byId<HTMLInputElement>("rep-field-search"),
      state: this.state,
      onChanged: () => {
        if (this.lastReport) {
          void this.runReport();
        }
      },
    });
    this.columnPicker.bind();
    this.bindEvents();
    this.renderTemplates();
    this.syncInputsFromState();
  }

  async onActivate(): Promise<void> {
    await this.ensureMetadataLoaded();
    await this.runReport();
  }

  private async ensureMetadataLoaded(): Promise<void> {
    if (this.metadata) return;
    if (!this.loadingMeta) {
      this.loadingMeta = (async () => {
        const meta = await this.api.getReportMetadata();
        this.metadata = meta;
        this.state.setMetadata(meta);
        this.populateMetadataControls(meta);
        this.columnPicker.render();
        this.syncInputsFromState();
      })().finally(() => {
        this.loadingMeta = null;
      });
    }
    await this.loadingMeta;
  }

  private populateMetadataControls(meta: ReportMetadataResponse): void {
    const sourceSel = Formatters.byId<HTMLSelectElement>("rep-source");
    sourceSel.innerHTML = meta.sources
      .map(
        (s) =>
          `<option value="${Formatters.escapeHtml(s.id)}" ${!s.available ? "disabled" : ""}>${Formatters.escapeHtml(s.label)}${!s.available ? " (no disponible)" : ""}</option>`
      )
      .join("");
    sourceSel.value = this.state.source;

    const typesWrap = Formatters.byId("rep-type-cards");
    typesWrap.innerHTML = meta.report_types
      .map(
        (t) => `
          <button
            type="button"
            class="report-type-card ${t.id === this.state.reportType ? "active" : ""}"
            data-report-type="${Formatters.escapeHtml(t.id)}"
            title="${Formatters.escapeHtml(t.description)}"
          >
            <strong>${Formatters.escapeHtml(t.label)}</strong>
            <span>${Formatters.escapeHtml(t.description)}</span>
          </button>`
      )
      .join("");

    const motivoWrap = Formatters.byId("rep-motivos-chips");
    motivoWrap.innerHTML = meta.motivos
      .map(
        (m) =>
          `<button type="button" class="chip" data-rep-motivo="${Formatters.escapeHtml(m)}">${Formatters.escapeHtml(m)}</button>`
      )
      .join("");

    const notaSel = Formatters.byId<HTMLSelectElement>("rep-nota");
    notaSel.innerHTML =
      '<option value="">Todas las causales (Nota)</option>' +
      meta.notas
        .map((n) => `<option value="${Formatters.escapeHtml(n)}">${Formatters.escapeHtml(n)}</option>`)
        .join("");

    const subzonaSel = Formatters.byId<HTMLSelectElement>("rep-subzona");
    subzonaSel.innerHTML =
      '<option value="">Todas las subzonas</option>' +
      meta.subzonas
        .map((sz) => `<option value="${Formatters.escapeHtml(sz)}">${Formatters.escapeHtml(sz)}</option>`)
        .join("");

    const serieSel = Formatters.byId<HTMLSelectElement>("rep-serie");
    serieSel.innerHTML =
      '<option value="">Todas las series</option>' +
      meta.series
        .map((sr) => `<option value="${Formatters.escapeHtml(sr)}">${Formatters.escapeHtml(sr)}</option>`)
        .join("");

    this.renderEstadoChips();
    this.renderPdvDatalist();
  }

  private renderEstadoChips(): void {
    if (!this.metadata) return;
    const list = this.state.source === "mysql" ? this.metadata.estados_mysql : this.metadata.estados_bot;
    const wrap = Formatters.byId("rep-estados-chips");
    wrap.innerHTML = list
      .map(
        (st) =>
          `<button type="button" class="chip ${this.state.estados.includes(st) ? "active" : ""}" data-rep-estado="${Formatters.escapeHtml(st)}">${Formatters.escapeHtml(st)}</button>`
      )
      .join("");
  }

  private renderPdvDatalist(): void {
    if (!this.metadata) return;
    const zonaFilter = this.state.zona;
    const datalist = Formatters.byId<HTMLDataListElement>("rep-pdv-datalist");
    const items = this.metadata.pdvs.filter((pv) => !zonaFilter || pv.zona === zonaFilter);
    datalist.innerHTML = items
      .slice(0, 800)
      .map(
        (pv) =>
          `<option value="${Formatters.escapeHtml(pv.nombre_pdv)}">${Formatters.escapeHtml(pv.codigo_pdv)} · ${Formatters.escapeHtml(pv.subzona)}</option>`
      )
      .join("");
  }

  private renderTemplates(): void {
    const all = this.templateStore.getAllTemplates();
    const wrap = Formatters.byId("rep-templates-list");
    wrap.innerHTML = all
      .map(
        (tpl) => `
          <span class="report-tpl-pill">
            <button type="button" class="chip" data-tpl-id="${Formatters.escapeHtml(tpl.id)}">${Formatters.escapeHtml(tpl.name)}</button>
            ${
              tpl.builtin
                ? ""
                : `<button type="button" class="report-tpl-del" data-tpl-del="${Formatters.escapeHtml(tpl.id)}" title="Eliminar plantilla">×</button>`
            }
          </span>`
      )
      .join("");
  }

  private syncInputsFromState(): void {
    const sourceSel = Formatters.byId<HTMLSelectElement>("rep-source");
    if (sourceSel.options.length > 0) sourceSel.value = this.state.source;

    document.querySelectorAll<HTMLElement>("[data-report-type]").forEach((el) => {
      el.classList.toggle("active", el.dataset.reportType === this.state.reportType);
    });
    document.querySelectorAll<HTMLElement>("#rep-date-presets [data-rep-preset]").forEach((el) => {
      el.classList.toggle("active", el.dataset.repPreset === this.state.datePreset);
    });
    document.querySelectorAll<HTMLElement>("#rep-motivos-chips [data-rep-motivo]").forEach((el) => {
      el.classList.toggle("active", this.state.motivos.includes(el.dataset.repMotivo || ""));
    });
    document.querySelectorAll<HTMLElement>("#rep-estados-chips [data-rep-estado]").forEach((el) => {
      el.classList.toggle("active", this.state.estados.includes(el.dataset.repEstado || ""));
    });

    Formatters.byId<HTMLInputElement>("rep-date-from").value = this.state.dateFrom;
    Formatters.byId<HTMLInputElement>("rep-date-to").value = this.state.dateTo;
    Formatters.byId<HTMLSelectElement>("rep-zona").value = this.state.zona;
    Formatters.byId<HTMLSelectElement>("rep-nota").value = this.state.notas[0] || "";
    Formatters.byId<HTMLInputElement>("rep-pdv").value = this.state.pdv;
    Formatters.byId<HTMLSelectElement>("rep-subzona").value = this.state.subzona;
    Formatters.byId<HTMLInputElement>("rep-cedula").value = this.state.cedulaAsesora;
    Formatters.byId<HTMLInputElement>("rep-asesora").value = this.state.nombreAsesora;
    Formatters.byId<HTMLInputElement>("rep-loteria").value = this.state.loteria;
    Formatters.byId<HTMLSelectElement>("rep-serie").value = this.state.serie;
    Formatters.byId<HTMLInputElement>("rep-creador").value = this.state.creador;
    Formatters.byId<HTMLInputElement>("rep-search").value = this.state.search;
    Formatters.byId<HTMLInputElement>("rep-valor-min").value =
      this.state.valorMin !== null ? String(this.state.valorMin) : "";
    Formatters.byId<HTMLInputElement>("rep-valor-max").value =
      this.state.valorMax !== null ? String(this.state.valorMax) : "";
    Formatters.byId<HTMLSelectElement>("rep-limit").value = String(this.state.limit);

    Formatters.byId<HTMLElement>("rep-cols-title").textContent = this.state.isGroupedMode()
      ? "Métricas a mostrar en este reporte agrupado"
      : "Campos (columnas) que quieres incluir en el informe";
    Formatters.byId<HTMLButtonElement>("btn-rep-back-drill").classList.toggle(
      "hidden",
      !this.state.hasDrilldownReturn()
    );
  }

  private readInputsIntoState(): void {
    this.state.dateFrom = Formatters.byId<HTMLInputElement>("rep-date-from").value;
    this.state.dateTo = Formatters.byId<HTMLInputElement>("rep-date-to").value;
    this.state.zona = Formatters.byId<HTMLSelectElement>("rep-zona").value;
    const notaVal = Formatters.byId<HTMLSelectElement>("rep-nota").value.trim();
    this.state.notas = notaVal ? [notaVal] : [];
    this.state.pdv = Formatters.byId<HTMLInputElement>("rep-pdv").value.trim();
    this.state.subzona = Formatters.byId<HTMLSelectElement>("rep-subzona").value;
    this.state.cedulaAsesora = Formatters.byId<HTMLInputElement>("rep-cedula").value.trim();
    this.state.nombreAsesora = Formatters.byId<HTMLInputElement>("rep-asesora").value.trim();
    this.state.loteria = Formatters.byId<HTMLInputElement>("rep-loteria").value.trim();
    this.state.serie = Formatters.byId<HTMLSelectElement>("rep-serie").value;
    this.state.creador = Formatters.byId<HTMLInputElement>("rep-creador").value.trim();
    this.state.search = Formatters.byId<HTMLInputElement>("rep-search").value.trim();
    const minStr = Formatters.byId<HTMLInputElement>("rep-valor-min").value.trim();
    const maxStr = Formatters.byId<HTMLInputElement>("rep-valor-max").value.trim();
    this.state.valorMin = minStr !== "" && Number.isFinite(Number(minStr)) ? Number(minStr) : null;
    this.state.valorMax = maxStr !== "" && Number.isFinite(Number(maxStr)) ? Number(maxStr) : null;
    this.state.limit = Number(Formatters.byId<HTMLSelectElement>("rep-limit").value || 100);
  }

  private bindEvents(): void {
    Formatters.byId("rep-source").addEventListener("change", (e) => {
      const val = (e.target as HTMLSelectElement).value as ReportSourceId;
      this.state.source = val === "mysql" ? "mysql" : "bot";
      this.state.estados = [];
      this.state.offset = 0;
      this.state.ensureValidColumns();
      this.renderEstadoChips();
      this.columnPicker.render();
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("rep-type-cards").addEventListener("click", (e) => {
      const btn = (e.target as HTMLElement | null)?.closest("[data-report-type]") as HTMLElement | null;
      if (!btn) return;
      const rt = btn.dataset.reportType as ReportTypeId;
      if (!rt) return;
      this.state.reportType = rt;
      this.state.sortBy = "";
      this.state.offset = 0;
      this.state.ensureValidColumns();
      this.columnPicker.render();
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("rep-date-presets").addEventListener("click", (e) => {
      const chip = (e.target as HTMLElement | null)?.closest("[data-rep-preset]") as HTMLElement | null;
      if (!chip) return;
      this.state.applyDatePreset(chip.dataset.repPreset || "today");
      this.syncInputsFromState();
      void this.runReport();
    });

    for (const dateId of ["rep-date-from", "rep-date-to"]) {
      Formatters.byId(dateId).addEventListener("change", () => {
        this.state.datePreset = "";
        this.state.offset = 0;
        this.readInputsIntoState();
        this.syncInputsFromState();
        void this.runReport();
      });
    }

    Formatters.byId("rep-zona").addEventListener("change", () => {
      this.state.offset = 0;
      this.readInputsIntoState();
      this.renderPdvDatalist();
      void this.runReport();
    });

    for (const selId of ["rep-nota", "rep-subzona", "rep-serie", "rep-limit"]) {
      Formatters.byId(selId).addEventListener("change", () => {
        this.state.offset = 0;
        this.readInputsIntoState();
        void this.runReport();
      });
    }

    Formatters.byId("rep-motivos-chips").addEventListener("click", (e) => {
      const chip = (e.target as HTMLElement | null)?.closest("[data-rep-motivo]") as HTMLElement | null;
      if (!chip) return;
      this.state.toggleMultiFilter("motivos", chip.dataset.repMotivo || "");
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("rep-estados-chips").addEventListener("click", (e) => {
      const chip = (e.target as HTMLElement | null)?.closest("[data-rep-estado]") as HTMLElement | null;
      if (!chip) return;
      this.state.toggleMultiFilter("estados", chip.dataset.repEstado || "");
      this.syncInputsFromState();
      void this.runReport();
    });

    for (const txtId of [
      "rep-pdv",
      "rep-cedula",
      "rep-asesora",
      "rep-loteria",
      "rep-creador",
      "rep-search",
      "rep-valor-min",
      "rep-valor-max",
    ]) {
      Formatters.byId(txtId).addEventListener("input", () => {
        if (this.searchTimer !== null) window.clearTimeout(this.searchTimer);
        this.searchTimer = window.setTimeout(() => {
          this.state.offset = 0;
          this.readInputsIntoState();
          void this.runReport();
        }, 320);
      });
    }

    Formatters.byId("btn-rep-run").addEventListener("click", () => {
      this.state.offset = 0;
      this.readInputsIntoState();
      void this.runReport();
    });

    Formatters.byId("btn-rep-reset").addEventListener("click", () => {
      this.state.resetFilters();
      this.renderEstadoChips();
      this.renderPdvDatalist();
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("btn-rep-cols-default").addEventListener("click", () => {
      this.state.selectDefaultColumns();
      this.columnPicker.render();
      void this.runReport();
    });

    Formatters.byId("btn-rep-cols-all").addEventListener("click", () => {
      this.state.selectAllColumns();
      this.columnPicker.render();
      void this.runReport();
    });

    Formatters.byId("btn-rep-cols-clear").addEventListener("click", () => {
      this.state.clearColumns();
      this.columnPicker.render();
    });

    Formatters.byId("rep-active-badges").addEventListener("click", (e) => {
      const btn = (e.target as HTMLElement | null)?.closest("[data-badge-key]") as HTMLElement | null;
      if (!btn) return;
      this.state.removeBadge(btn.dataset.badgeKey || "", btn.dataset.badgeVal || undefined);
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("rep-thead").addEventListener("click", (e) => {
      const th = (e.target as HTMLElement | null)?.closest("[data-sort-key]") as HTMLElement | null;
      const sortKey = th?.dataset.sortKey || "";
      if (!sortKey) return;
      this.state.toggleSort(sortKey);
      void this.runReport();
    });

    Formatters.byId("rep-tbody").addEventListener("click", (e) => {
      const btn = (e.target as HTMLElement | null)?.closest("[data-drill-idx]") as HTMLElement | null;
      if (!btn) return;
      const target = this.drilldownMap.get(Number(btn.dataset.drillIdx));
      if (!target) return;
      this.state.pushDrilldown(target);
      this.columnPicker.render();
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("rep-chart-box").addEventListener("click", (e) => {
      const row = (e.target as HTMLElement | null)?.closest("[data-drill-key]") as HTMLElement | null;
      if (!row) return;
      this.state.pushDrilldown({
        filter_key: row.dataset.drillKey || "",
        value: row.dataset.drillVal || "",
      });
      this.columnPicker.render();
      this.syncInputsFromState();
      void this.runReport();
    });

    Formatters.byId("btn-rep-back-drill").addEventListener("click", () => {
      if (this.state.popDrilldown()) {
        this.renderEstadoChips();
        this.renderPdvDatalist();
        this.columnPicker.render();
        this.syncInputsFromState();
        void this.runReport();
      }
    });

    Formatters.byId("btn-rep-prev").addEventListener("click", () => {
      if (this.state.offset <= 0) return;
      this.state.offset = Math.max(0, this.state.offset - this.state.limit);
      void this.runReport();
    });

    Formatters.byId("btn-rep-next").addEventListener("click", () => {
      if (!this.lastReport) return;
      if (this.state.offset + this.state.limit >= this.lastReport.total_matching) return;
      this.state.offset += this.state.limit;
      void this.runReport();
    });

    Formatters.byId("btn-rep-export-xlsx").addEventListener("click", () => void this.downloadExport("xlsx"));
    Formatters.byId("btn-rep-export-csv").addEventListener("click", () => void this.downloadExport("csv"));
    Formatters.byId("btn-rep-export-json").addEventListener("click", () => void this.downloadExport("json"));
    Formatters.byId("btn-rep-print").addEventListener("click", () => {
      if (!this.lastReport) {
        this.toast.show("Genera primero el reporte antes de imprimir.", "warn");
        return;
      }
      try {
        this.renderer.openPrintView(this.lastReport, this.state.activeBadges());
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      }
    });

    Formatters.byId("rep-templates-list").addEventListener("click", (e) => {
      const delBtn = (e.target as HTMLElement | null)?.closest("[data-tpl-del]") as HTMLElement | null;
      if (delBtn) {
        this.templateStore.deleteCustomTemplate(delBtn.dataset.tplDel || "");
        this.renderTemplates();
        this.toast.show("Plantilla eliminada.", "ok");
        return;
      }
      const btn = (e.target as HTMLElement | null)?.closest("[data-tpl-id]") as HTMLElement | null;
      if (!btn) return;
      const tpl = this.templateStore.getAllTemplates().find((t) => t.id === btn.dataset.tplId);
      if (!tpl) return;
      this.state.applyTemplate(tpl.query);
      this.renderEstadoChips();
      this.renderPdvDatalist();
      this.columnPicker.render();
      this.syncInputsFromState();
      void this.runReport();
      this.toast.show(`Plantilla aplicada: ${tpl.name}`, "ok");
    });

    Formatters.byId("btn-rep-save-tpl").addEventListener("click", () => {
      const name = window.prompt("Nombre para guardar esta configuración de reporte:");
      if (!name) return;
      try {
        this.readInputsIntoState();
        this.templateStore.saveCustomTemplate(name, this.state.toQuery());
        this.renderTemplates();
        this.toast.show(`Plantilla guardada: ${name.trim()}`, "ok");
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      }
    });
  }

  async runReport(): Promise<void> {
    const statusEl = Formatters.byId("rep-status-label");
    statusEl.textContent = "Consultando...";
    try {
      const report = await this.api.runCustomReport(this.state.toQuery());
      this.lastReport = report;
      this.renderer.renderActiveBadges(Formatters.byId("rep-active-badges"), this.state.activeBadges());
      this.renderer.renderSummaryKpis(report);
      this.renderer.renderChart(Formatters.byId("rep-chart-box"), report);
      this.renderer.renderTable({
        thead: Formatters.byId("rep-thead"),
        tbody: Formatters.byId("rep-tbody"),
        report,
        state: this.state,
        drilldownMap: this.drilldownMap,
      });

      const fromRow = report.total_matching > 0 ? report.offset + 1 : 0;
      const toRow = report.offset + report.returned_rows;
      statusEl.textContent = `${report.report_label} · ${report.total_matching.toLocaleString("es-CO")} filas`;
      Formatters.byId("rep-page-info").textContent = `Mostrando ${fromRow}–${toRow} de ${report.total_matching}`;
      Formatters.byId<HTMLButtonElement>("btn-rep-prev").disabled = report.offset <= 0;
      Formatters.byId<HTMLButtonElement>("btn-rep-next").disabled =
        report.offset + report.limit >= report.total_matching;
      Formatters.byId<HTMLButtonElement>("btn-rep-back-drill").classList.toggle(
        "hidden",
        !this.state.hasDrilldownReturn()
      );
    } catch (err) {
      statusEl.textContent = "Error consultando";
      this.toast.show(err instanceof Error ? err.message : String(err), "err");
    }
  }

  private async downloadExport(format: ReportExportFormat): Promise<void> {
    this.readInputsIntoState();
    try {
      const { blob, filename } = await this.api.exportCustomReport(this.state.toQuery(), format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      this.toast.show(`Descargado: ${filename}`, "ok");
    } catch (err) {
      this.toast.show(err instanceof Error ? err.message : String(err), "err");
    }
  }
}

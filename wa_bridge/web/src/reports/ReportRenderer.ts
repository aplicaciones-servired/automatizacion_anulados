import { Formatters } from "../core/Formatters.js";
import type {
  CustomReportColumn,
  CustomReportResponse,
  CustomReportRow,
  ReportDrilldownTarget,
} from "../types/api.js";
import { ActiveFilterBadge, ReportQueryState } from "./ReportState.js";

export class ReportRenderer {
  formatCellHtml(row: CustomReportRow, col: CustomReportColumn): string {
    const raw = row[col.key];
    if (raw === null || raw === undefined || raw === "") {
      return '<span class="muted">—</span>';
    }
    if (col.data_type === "money") {
      return `<strong style="white-space: nowrap;">${Formatters.money(raw)}</strong>`;
    }
    if (col.data_type === "number") {
      const n = Number(raw);
      if (col.key === "porcentaje" && Number.isFinite(n)) {
        return `<span class="mono">${n.toFixed(1)}%</span>`;
      }
      return `<span class="mono">${Number.isFinite(n) ? n.toLocaleString("es-CO") : Formatters.escapeHtml(raw)}</span>`;
    }
    if (col.data_type === "status") {
      const st = String(raw).toUpperCase();
      if (st === "REGISTRADO" || st === "APROBADO") {
        return `<span class="pill pill-ok">${Formatters.escapeHtml(st)}</span>`;
      }
      if (st === "PENDIENTE") {
        return `<span class="pill pill-warn">${Formatters.escapeHtml(st)}</span>`;
      }
      return Formatters.estadoPillHtml(st);
    }
    if (col.data_type === "code") {
      const code = String(raw);
      return `<button type="button" class="btn btn-xs mono copy-code-btn" data-code="${Formatters.escapeHtml(code)}" title="Copiar">${Formatters.escapeHtml(code)} ⧉</button>`;
    }
    if (col.data_type === "date") {
      return `<span class="mono" style="white-space: nowrap;">${Formatters.escapeHtml(raw)}</span>`;
    }
    return Formatters.escapeHtml(raw);
  }

  formatCellText(row: CustomReportRow, col: CustomReportColumn): string {
    const raw = row[col.key];
    if (raw === null || raw === undefined || raw === "") return "—";
    if (col.data_type === "money") return Formatters.money(raw);
    if (col.data_type === "number") {
      const n = Number(raw);
      if (col.key === "porcentaje" && Number.isFinite(n)) return `${n.toFixed(1)}%`;
      return Number.isFinite(n) ? n.toLocaleString("es-CO") : String(raw);
    }
    return String(raw);
  }

  renderActiveBadges(container: HTMLElement, badges: ActiveFilterBadge[]): void {
    if (badges.length === 0) {
      container.innerHTML = '<span class="muted" style="font-size: 12px;">Sin filtros adicionales (solo fecha).</span>';
      return;
    }
    container.innerHTML = badges
      .map(
        (b) => `
          <span class="report-filter-badge">
            <span>${Formatters.escapeHtml(b.label)}</span>
            <button type="button" data-badge-key="${Formatters.escapeHtml(b.key)}" data-badge-val="${Formatters.escapeHtml(b.value || "")}" title="Quitar filtro">×</button>
          </span>`
      )
      .join("");
  }

  renderSummaryKpis(report: CustomReportResponse): void {
    const s = report.summary;
    Formatters.byId<HTMLElement>("rep-kpi-total").textContent = Number(s.total_records || 0).toLocaleString("es-CO");
    Formatters.byId<HTMLElement>("rep-kpi-anulados").textContent = Number(s.anulados || 0).toLocaleString("es-CO");
    Formatters.byId<HTMLElement>("rep-kpi-anulados-sub").textContent =
      report.source === "mysql" ? "Registros en BD oficial" : `${s.fallos || 0} fallos / revisión`;
    Formatters.byId<HTMLElement>("rep-kpi-valor").textContent = Formatters.money(s.valor_total || 0);
    Formatters.byId<HTMLElement>("rep-kpi-valor-sub").textContent =
      `Anulado: ${Formatters.money(s.valor_anulado || 0)}`;
    Formatters.byId<HTMLElement>("rep-kpi-pdvs").textContent = Number(s.unique_pdvs || 0).toLocaleString("es-CO");
    Formatters.byId<HTMLElement>("rep-kpi-asesoras").textContent = Number(s.unique_asesoras || 0).toLocaleString("es-CO");
  }

  renderChart(container: HTMLElement, report: CustomReportResponse): void {
    const items = report.chart || [];
    if (items.length === 0) {
      container.innerHTML = '<div class="muted" style="font-size: 12.5px; padding: 12px 0;">Sin datos para graficar con los filtros actuales.</div>';
      return;
    }
    const maxVal = Math.max(...items.map((i) => Number(i.value || 0)), 1);
    container.innerHTML = items
      .map((item) => {
        const pct = Math.max(4, Math.round((Number(item.value || 0) / maxVal) * 100));
        return `
          <button
            type="button"
            class="report-chart-row"
            data-drill-key="${Formatters.escapeHtml(item.filter_key)}"
            data-drill-val="${Formatters.escapeHtml(item.filter_value)}"
            title="Clic para ver detalle filtrado por ${Formatters.escapeHtml(item.label)}"
          >
            <div class="report-chart-meta">
              <span class="report-chart-label">${Formatters.escapeHtml(item.label)}</span>
              <span class="report-chart-val">${Formatters.money(item.value)} <span class="muted">(${item.count})</span></span>
            </div>
            <div class="progress-track">
              <div class="progress-fill" style="width: ${pct}%;"></div>
            </div>
          </button>`;
      })
      .join("");
  }

  renderTable(params: {
    thead: HTMLElement;
    tbody: HTMLElement;
    report: CustomReportResponse;
    state: ReportQueryState;
    drilldownMap: Map<number, ReportDrilldownTarget>;
  }): void {
    const { thead, tbody, report, state, drilldownMap } = params;
    drilldownMap.clear();
    const cols = report.columns || [];
    const hasActions = report.rows.some((r) => Boolean(r._record_id) || Boolean(r._drilldown));

    thead.innerHTML = `
      <tr>
        ${cols
          .map((col) => {
            const isSorted = state.sortBy === col.key;
            const arrow = isSorted ? (state.sortDir === "asc" ? " ▲" : " ▼") : "";
            return `
              <th
                class="${col.sortable ? "report-th-sort" : ""}"
                data-sort-key="${col.sortable ? Formatters.escapeHtml(col.key) : ""}"
                title="${col.sortable ? "Ordenar por " + Formatters.escapeHtml(col.label) : ""}"
              >${Formatters.escapeHtml(col.label)}${arrow}</th>`;
          })
          .join("")}
        ${hasActions ? "<th>Acción</th>" : ""}
      </tr>`;

    if (!report.rows || report.rows.length === 0) {
      const span = cols.length + (hasActions ? 1 : 0);
      tbody.innerHTML = `<tr><td colspan="${Math.max(1, span)}" class="muted" style="text-align: center; padding: 28px;">No se encontraron registros con los filtros seleccionados.</td></tr>`;
      return;
    }

    tbody.innerHTML = report.rows
      .map((row, idx) => {
        const tds = cols.map((col) => `<td>${this.formatCellHtml(row, col)}</td>`).join("");
        let actionTd = "";
        if (hasActions) {
          if (row._record_id) {
            actionTd = `<td><button type="button" class="btn btn-xs btn-primary view-rec-btn" data-id="${Number(row._record_id)}">Ver</button></td>`;
          } else if (row._drilldown) {
            drilldownMap.set(idx, row._drilldown);
            actionTd = `<td><button type="button" class="btn btn-xs report-drill-btn" data-drill-idx="${idx}">Detalle →</button></td>`;
          } else {
            actionTd = "<td>—</td>";
          }
        }
        return `<tr>${tds}${actionTd}</tr>`;
      })
      .join("");
  }

  openPrintView(report: CustomReportResponse, badges: ActiveFilterBadge[]): void {
    const win = window.open("", "_blank", "width=1100,height=780");
    if (!win) {
      throw new Error("El navegador bloqueó la ventana de impresión. Permite pop-ups para este sitio.");
    }
    const filterText = badges.length ? badges.map((b) => b.label).join(" · ") : "Sin filtros adicionales";
    const s = report.summary;
    const cols = report.columns || [];
    const headersHtml = cols.map((c) => `<th>${Formatters.escapeHtml(c.label)}</th>`).join("");
    const rowsHtml = (report.rows || [])
      .map(
        (r) =>
          `<tr>${cols.map((c) => `<td>${Formatters.escapeHtml(this.formatCellText(r, c))}</td>`).join("")}</tr>`
      )
      .join("");

    win.document.write(`<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <title>${Formatters.escapeHtml(report.report_label)} · Bot Anulados</title>
  <style>
    body { font-family: Arial, sans-serif; color: #0f172a; margin: 24px; font-size: 12px; }
    h1 { margin: 0 0 4px; font-size: 18px; }
    .meta { color: #475569; margin-bottom: 12px; }
    .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 16px; }
    .kpi { border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px 10px; }
    .kpi span { display: block; color: #64748b; font-size: 11px; }
    .kpi strong { font-size: 15px; }
    table { width: 100%; border-collapse: collapse; }
    th, td { border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }
    th { background: #0f172a; color: #ffffff; font-size: 11px; }
    tr:nth-child(even) td { background: #f8fafc; }
    @media print { .no-print { display: none; } }
  </style>
</head>
<body>
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
    <div>
      <h1>${Formatters.escapeHtml(report.report_label)}</h1>
      <div class="meta">Fuente: ${report.source === "mysql" ? "BD Producción (MySQL)" : "Bitácora Bot"} · Periodo: ${Formatters.escapeHtml(report.date_from || "Inicio")} a ${Formatters.escapeHtml(report.date_to || "Hoy")} · Generado: ${Formatters.escapeHtml(report.generated_at)}</div>
      <div class="meta">Filtros: ${Formatters.escapeHtml(filterText)}</div>
    </div>
    <button class="no-print" onclick="window.print()" style="padding:8px 14px;cursor:pointer;">Imprimir / Guardar PDF</button>
  </div>
  <div class="kpis">
    <div class="kpi"><span>Registros filtrados</span><strong>${Number(s.total_records || 0).toLocaleString("es-CO")}</strong></div>
    <div class="kpi"><span>Anulados</span><strong>${Number(s.anulados || 0).toLocaleString("es-CO")}</strong></div>
    <div class="kpi"><span>Valor total</span><strong>${Formatters.escapeHtml(Formatters.money(s.valor_total || 0))}</strong></div>
    <div class="kpi"><span>PDVs / Asesoras</span><strong>${s.unique_pdvs} PDVs · ${s.unique_asesoras} asesoras</strong></div>
  </div>
  <table>
    <thead><tr>${headersHtml}</tr></thead>
    <tbody>${rowsHtml}</tbody>
  </table>
</body>
</html>`);
    win.document.close();
  }
}

import type { CustomReportColumn, CustomReportResponse, CustomReportRow } from "../types/api";
import { FormatService } from "./FormatService";
import type { ActiveFilterBadge } from "./ReportQueryModel";

export class ReportPrintService {
  static formatCellText(row: CustomReportRow, col: CustomReportColumn): string {
    const raw = row[col.key];
    if (raw === null || raw === undefined || raw === "") return "—";
    if (col.data_type === "money") return FormatService.money(raw);
    if (col.data_type === "number") {
      const n = Number(raw);
      if (col.key === "porcentaje" && Number.isFinite(n)) return `${n.toFixed(1)}%`;
      return Number.isFinite(n) ? n.toLocaleString("es-CO") : String(raw);
    }
    return String(raw);
  }

  static openPrintWindow(report: CustomReportResponse, badges: ActiveFilterBadge[]): void {
    const win = window.open("", "_blank", "width=1100,height=780");
    if (!win) {
      throw new Error("El navegador bloqueó la ventana de impresión. Permite pop-ups para este sitio.");
    }
    const filterText = badges.length ? badges.map((b) => b.label).join(" · ") : "Sin filtros adicionales";
    const s = report.summary;
    const cols = report.columns || [];
    const headersHtml = cols.map((c) => `<th>${FormatService.escapeHtml(c.label)}</th>`).join("");
    const rowsHtml = (report.rows || [])
      .map(
        (r) =>
          `<tr>${cols.map((c) => `<td>${FormatService.escapeHtml(ReportPrintService.formatCellText(r, c))}</td>`).join("")}</tr>`
      )
      .join("");

    win.document.write(`<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <title>${FormatService.escapeHtml(report.report_label)} · Bot Anulados</title>
  <style>
    body { font-family: Arial, sans-serif; color: #0f172a; margin: 24px; font-size: 12px; }
    h1 { margin: 0 0 4px; font-size: 18px; }
    .meta { color: #475569; margin-bottom: 10px; }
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
      <h1>${FormatService.escapeHtml(report.report_label)}</h1>
      <div class="meta">Fuente: ${report.source === "mysql" ? "BD Producción (MySQL)" : "Bitácora Bot"} · Periodo: ${FormatService.escapeHtml(report.date_from || "Inicio")} a ${FormatService.escapeHtml(report.date_to || "Hoy")} · Generado: ${FormatService.escapeHtml(report.generated_at)}</div>
      <div class="meta">Filtros: ${FormatService.escapeHtml(filterText)}</div>
    </div>
    <button class="no-print" onclick="window.print()" style="padding:8px 14px;cursor:pointer;">Imprimir / Guardar PDF</button>
  </div>
  <div class="kpis">
    <div class="kpi"><span>Registros filtrados</span><strong>${Number(s.total_records || 0).toLocaleString("es-CO")}</strong></div>
    <div class="kpi"><span>Anulados</span><strong>${Number(s.anulados || 0).toLocaleString("es-CO")}</strong></div>
    <div class="kpi"><span>Valor total</span><strong>${FormatService.escapeHtml(FormatService.money(s.valor_total || 0))}</strong></div>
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

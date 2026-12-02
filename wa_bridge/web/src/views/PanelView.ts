import { Formatters } from "../core/Formatters.js";
import type { BotStatus, RecordItem, StatsResponse, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class PanelView extends BaseView {
  readonly tabId: TabId = "panel";
  readonly title = "Panel y Conexión WhatsApp";

  private readonly onNavigateRecords: () => void;
  private readonly onNavigatePending: () => void;

  constructor(onNavigateRecords: () => void, onNavigatePending: () => void) {
    super();
    this.onNavigateRecords = onNavigateRecords;
    this.onNavigatePending = onNavigatePending;
  }

  mount(): void {
    Formatters.byId<HTMLButtonElement>("btn-go-records").addEventListener("click", () => {
      this.onNavigateRecords();
    });
    Formatters.byId<HTMLButtonElement>("btn-go-pending").addEventListener("click", () => {
      this.onNavigatePending();
    });
  }

  renderStatus(st: BotStatus): void {
    const s = String(st.status || "starting").toLowerCase();
    const banner = Formatters.byId<HTMLDivElement>("processing-banner");
    if (st.current_item || (st.queue_length || 0) > 0) {
      banner.classList.remove("hidden");
      const cur = st.current_item || {};
      Formatters.byId<HTMLElement>("processing-title").textContent = cur.grupo
        ? `Procesando foto de ${cur.grupo}`
        : "Procesando cola de mensajes...";
      Formatters.byId<HTMLElement>("processing-sub").textContent = [
        cur.zona ? Formatters.zonaLabel(cur.zona) : "",
        cur.remitente || "",
      ]
        .filter(Boolean)
        .join(" · ");
      Formatters.byId<HTMLElement>("queue-pill").textContent = `Cola: ${st.queue_length || 0}`;
    } else {
      banner.classList.add("hidden");
    }

    const qrStage = Formatters.byId<HTMLDivElement>("qr-stage");
    Formatters.byId<HTMLElement>("qr-updated-label").textContent = st.qr_updated_at
      ? `Actualizado: ${Formatters.shortTime(st.qr_updated_at)}`
      : "—";

    if (st.qr_svg) {
      qrStage.innerHTML = st.qr_svg;
    } else if (s === "ready" || s === "authenticated") {
      qrStage.innerHTML = `
        <div class="qr-connected">
          <div class="qr-connected-badge">
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="20 6 9 17 4 12"/></svg>
          </div>
          <div style="font-weight: 700; font-size: 15px;">Sesión vinculada</div>
          <div style="font-size: 12.5px; color: #475569; margin-top: 4px;">WhatsApp Web conectado y escuchando grupos</div>
        </div>`;
    } else {
      qrStage.innerHTML = `<span class="muted">Estado actual: ${Formatters.escapeHtml(s)}. Esperando código QR...</span>`;
    }

    const errBox = Formatters.byId<HTMLDivElement>("wa-error-box");
    if (st.last_error) {
      errBox.classList.remove("hidden");
      errBox.textContent = `Último error: ${st.last_error}`;
    } else {
      errBox.classList.add("hidden");
    }

    const groupsEl = Formatters.byId<HTMLDivElement>("groups-list");
    const groups = Array.isArray(st.monitored_groups) ? st.monitored_groups : [];
    groupsEl.innerHTML = groups.length
      ? groups
          .map(
            (g) => `
          <div class="group-item">
            <span style="font-weight: 600;">${Formatters.escapeHtml(g.name)}</span>
            <span class="pill pill-info">${Formatters.escapeHtml(Formatters.zonaLabel(g.zona))}</span>
          </div>`
          )
          .join("")
      : `<div class="muted" style="font-size: 12.5px;">Sin grupos resueltos todavía</div>`;
  }

  renderKpis(stats: StatsResponse): void {
    const tBy = stats.today_by_estado || {};
    const todayAnulados = Number(tBy.ANULADO || 0);
    const todayRev = Number(tBy.REVISION_MANUAL || 0);
    const todayRech = Number(tBy.RECHAZADO || 0);
    const todayErr = Number(tBy.ERROR || 0);
    const todayTotal = Number(stats.today_total || 0);
    const rate = todayTotal > 0 ? Math.round((todayAnulados / todayTotal) * 100) : 0;

    Formatters.byId<HTMLElement>("kpi-today-anulados").textContent = String(todayAnulados);
    Formatters.byId<HTMLElement>("kpi-today-valor").textContent = `Tasa éxito: ${rate}% · ${todayTotal} recibidas`;
    Formatters.byId<HTMLElement>("kpi-today-fallos").textContent = String(todayRev + todayRech + todayErr);
    Formatters.byId<HTMLElement>("kpi-today-rev").textContent = `${todayRev} revisión · ${todayRech} rechazados · ${todayErr} error`;
    Formatters.byId<HTMLElement>("kpi-total").textContent = Number(stats.total || 0).toLocaleString("es-CO");

    const totalAnulados = Number((stats.by_estado || {}).ANULADO || 0);
    Formatters.byId<HTMLElement>("kpi-total-anulados").textContent = `${totalAnulados.toLocaleString("es-CO")} anulados acumulados`;
    const todayByZona = stats.today_by_zona || {};
    const today39628 = Number((todayByZona["39628"] || {}).valor_anulado || 0);
    const today39627 = Number((todayByZona["39627"] || {}).valor_anulado || 0);
    Formatters.byId<HTMLElement>("kpi-valor-hoy").textContent = Formatters.money(stats.valor_anulado_hoy);
    Formatters.byId<HTMLElement>("kpi-valor-hoy-zona").textContent = `SERVIRED: ${Formatters.money(today39628)} · MULTIRED: ${Formatters.money(today39627)}`;
    Formatters.byId<HTMLElement>("kpi-valor-total").textContent = Formatters.money(stats.valor_anulado_total);

    const pendingCount = Number(stats.pending_count || 0);
    const pendingBtn = Formatters.byId<HTMLButtonElement>("btn-go-pending");
    pendingBtn.textContent = `Pendientes (${pendingCount})`;
    pendingBtn.classList.toggle("hidden", pendingCount <= 0);
  }

  renderRecent(items: RecordItem[]): void {
    Formatters.byId<HTMLElement>("recent-tbody").innerHTML = items.length
      ? items
          .map(
            (r) => `
          <tr>
            <td style="white-space: nowrap;">${Formatters.escapeHtml(Formatters.shortTime(r.created_at))}</td>
            <td><div style="font-weight: 600;">${Formatters.escapeHtml(r.zona || "—")}</div><div class="muted truncate" style="max-width: 130px; font-size: 11.5px;">${Formatters.escapeHtml(r.grupo)}</div></td>
            <td class="mono">${Formatters.escapeHtml(r.serie || "—")} · ${Formatters.escapeHtml(r.numero || "—")}</td>
            <td class="truncate" style="max-width: 140px;">${Formatters.escapeHtml(r.motivo || "—")}</td>
            <td style="white-space: nowrap;">${Formatters.money(r.valor)}</td>
            <td>${Formatters.estadoPillHtml(r.estado)}</td>
            <td>${
              r.codigo_generado
                ? `<button class="btn btn-xs mono copy-code-btn" data-code="${Formatters.escapeHtml(r.codigo_generado)}">${Formatters.escapeHtml(r.codigo_generado)} ⧉</button>`
                : "—"
            }</td>
            <td><button class="btn btn-xs view-rec-btn" data-id="${r.id}">Ver</button></td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="8" class="muted" style="text-align: center; padding: 20px;">Sin solicitudes recientes.</td></tr>`;
  }
}

import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import { ToastManager } from "../components/ToastManager.js";
import type { DailyStat, StatsResponse, TabId, ZoneStat } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class ChartsView extends BaseView {
  readonly tabId: TabId = "charts";
  readonly title = "Gráficas y Estadísticas";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;

  constructor(api: ApiClient, toast: ToastManager) {
    super();
    this.api = api;
    this.toast = toast;
  }

  mount(): void {
    Formatters.byId<HTMLButtonElement>("btn-refresh-charts").addEventListener("click", () => {
      void this.refresh().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });
  }

  onActivate(): Promise<void> {
    return this.refresh();
  }

  async refresh(): Promise<void> {
    const stats = await this.api.getStats();
    this.render(stats);
  }

  render(stats: StatsResponse): void {
    this.renderDonut(stats.by_estado || {}, Number(stats.total || 0));
    this.renderBarChart7d(stats.daily_7d || []);
    this.renderZoneBreakdown(stats.by_zona || {}, stats.today_by_zona || {});
  }

  private renderDonut(byEstado: Record<string, number>, total: number): void {
    const segments = [
      { key: "ANULADO", label: "Anulados", color: "#10b981" },
      { key: "REVISION_MANUAL", label: "Revisión", color: "#f59e0b" },
      { key: "RECHAZADO", label: "Rechazados", color: "#ef4444" },
      { key: "DUPLICADO", label: "Duplicados", color: "#8b5cf6" },
      { key: "ERROR", label: "Error", color: "#f43f5e" },
    ];
    const sum = segments.reduce((acc, s) => acc + Number(byEstado[s.key] || 0), 0);
    const r = 46;
    const c = 2 * Math.PI * r;
    let offset = 0;

    const circles =
      sum > 0
        ? segments
            .map((s) => {
              const val = Number(byEstado[s.key] || 0);
              if (!val) return "";
              const len = (val / sum) * c;
              const el = `<circle cx="60" cy="60" r="${r}" fill="transparent" stroke="${s.color}" stroke-width="15" stroke-dasharray="${len.toFixed(2)} ${c.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 60 60)"/>`;
              offset += len;
              return el;
            })
            .join("")
        : `<circle cx="60" cy="60" r="${r}" fill="transparent" stroke="rgba(148,163,184,0.22)" stroke-width="15"/>`;

    const legend = segments
      .map(
        (s) => `
        <div class="legend-row">
          <span class="legend-left"><span class="legend-swatch" style="background:${s.color}"></span>${s.label}</span>
          <strong>${Number(byEstado[s.key] || 0)}</strong>
        </div>`
      )
      .join("");

    Formatters.byId<HTMLDivElement>("donut-container").innerHTML = `
      <svg width="124" height="124" viewBox="0 0 120 120" aria-label="Distribución por estado">
        ${circles}
        <text x="60" y="57" text-anchor="middle" fill="currentColor" font-size="18" font-weight="800">${total}</text>
        <text x="60" y="72" text-anchor="middle" fill="#94a3b8" font-size="10">total</text>
      </svg>
      <div class="donut-legend">${legend}</div>`;
  }

  private renderBarChart7d(days: DailyStat[]): void {
    const container = Formatters.byId<HTMLDivElement>("barchart-container");
    if (!days.length) {
      container.innerHTML = `<div class="muted" style="font-size: 12.5px; padding: 28px 0;">Sin actividad registrada en los últimos 7 días.</div>`;
      return;
    }
    const maxVal = Math.max(1, ...days.map((d) => Number(d.total || 0)));
    const w = 420;
    const h = 152;
    const padB = 26;
    const padT = 12;
    const plotH = h - padB - padT;
    const slotW = w / days.length;
    const barW = Math.min(28, slotW * 0.56);

    const bars = days
      .map((d, i) => {
        const anul = Number(d.anulados || 0);
        const fail = Number(d.fallos || 0);
        const anulH = (anul / maxVal) * plotH;
        const failH = (fail / maxVal) * plotH;
        const x = i * slotW + (slotW - barW) / 2;
        const yAnul = padT + plotH - anulH;
        const yFail = yAnul - failH;
        const dayLbl = String(d.day || "").slice(5);
        return `
          <g>
            <title>${Formatters.escapeHtml(d.day)}: ${anul} anulados (${Formatters.money(d.valor_anulado)}), ${fail} fallos</title>
            ${failH > 0 ? `<rect x="${x.toFixed(1)}" y="${yFail.toFixed(1)}" width="${barW.toFixed(1)}" height="${failH.toFixed(1)}" rx="3" fill="#f59e0b"/>` : ""}
            ${anulH > 0 ? `<rect x="${x.toFixed(1)}" y="${yAnul.toFixed(1)}" width="${barW.toFixed(1)}" height="${anulH.toFixed(1)}" rx="3" fill="#10b981"/>` : ""}
            <text x="${(x + barW / 2).toFixed(1)}" y="${h - 8}" text-anchor="middle" fill="#94a3b8" font-size="10">${Formatters.escapeHtml(dayLbl)}</text>
          </g>`;
      })
      .join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" style="min-width: 280px; max-height: 210px;">
        <line x1="8" y1="${padT + plotH}" x2="${w - 8}" y2="${padT + plotH}" stroke="rgba(148,163,184,0.25)"/>
        ${bars}
      </svg>`;
  }

  private renderZoneBreakdown(byZona: Record<string, ZoneStat>, todayByZona: Record<string, ZoneStat>): void {
    const zones = [
      { id: "39628", name: "SERVIRED (39628)" },
      { id: "39627", name: "MULTIRED (39627)" },
    ];
    const totalAll = zones.reduce((acc, z) => acc + Number((byZona[z.id] || {}).total || 0), 0) || 1;
    Formatters.byId<HTMLDivElement>("zone-breakdown").innerHTML = zones
      .map((z) => {
        const info: ZoneStat = byZona[z.id] || { total: 0, anulados: 0, valor_anulado: 0 };
        const todayInfo: ZoneStat = todayByZona[z.id] || { total: 0, anulados: 0, valor_anulado: 0 };
        const pct = Math.round((Number(info.total || 0) / totalAll) * 100);
        return `
          <div class="zone-box">
            <div style="display: flex; justify-content: space-between; font-size: 12.5px; font-weight: 700;">
              <span>${z.name}</span>
              <span>Hoy: ${todayInfo.anulados || 0} · ${Formatters.money(todayInfo.valor_anulado)}</span>
            </div>
            <div class="muted" style="font-size: 12px; margin-top: 2px;">Histórico: ${info.anulados || 0} / ${info.total || 0} · ${Formatters.money(info.valor_anulado)} (${pct}%)</div>
            <div class="progress-track"><div class="progress-fill" style="width: ${pct}%;"></div></div>
          </div>`;
      })
      .join("");
  }
}

import { ToastManager } from "../components/ToastManager.js";
import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import type { DailyReportResponse, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

function toLocalIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function addDays(base: Date, delta: number): Date {
  const copy = new Date(base.getFullYear(), base.getMonth(), base.getDate());
  copy.setDate(copy.getDate() + delta);
  return copy;
}

export class DailyView extends BaseView {
  readonly tabId: TabId = "daily";
  readonly title = "Resumen Diario y por Fechas";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private initialized = false;

  constructor(api: ApiClient, toast: ToastManager) {
    super();
    this.api = api;
    this.toast = toast;
  }

  mount(): void {
    this.applyPreset("today", false);

    Formatters.byId<HTMLDivElement>("daily-presets").addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const chip = target?.closest("[data-daily-preset]") as HTMLElement | null;
      if (!chip) return;
      const preset = chip.dataset.dailyPreset || "today";
      this.applyPreset(preset, true);
    });

    Formatters.byId<HTMLButtonElement>("btn-daily-apply").addEventListener("click", () => {
      this.clearActivePreset();
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLSelectElement>("daily-zona").addEventListener("change", () => {
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLButtonElement>("btn-daily-export-csv").addEventListener("click", () => {
      const params = new URLSearchParams({
        from: Formatters.byId<HTMLInputElement>("daily-from").value,
        to: Formatters.byId<HTMLInputElement>("daily-to").value,
        zona: Formatters.byId<HTMLSelectElement>("daily-zona").value,
      });
      window.location.href = `/api/reports/daily.csv?${params.toString()}`;
    });

    Formatters.byId<HTMLElement>("daily-days-tbody").addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const btn = target?.closest(".daily-zoom-btn") as HTMLElement | null;
      if (!btn) return;
      const day = btn.dataset.day || "";
      if (!day) return;
      this.clearActivePreset();
      Formatters.byId<HTMLInputElement>("daily-from").value = day;
      Formatters.byId<HTMLInputElement>("daily-to").value = day;
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });
  }

  onActivate(): Promise<void> {
    if (!this.initialized) {
      this.initialized = true;
    }
    return this.load();
  }

  private clearActivePreset(): void {
    document.querySelectorAll<HTMLElement>("#daily-presets .chip").forEach((c) => c.classList.remove("active"));
  }

  private applyPreset(preset: string, reload: boolean): void {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    let from = today;
    let to = today;

    if (preset === "yesterday") {
      from = addDays(today, -1);
      to = addDays(today, -1);
    } else if (preset === "7d") {
      from = addDays(today, -6);
      to = today;
    } else if (preset === "30d") {
      from = addDays(today, -29);
      to = today;
    } else if (preset === "month") {
      from = new Date(today.getFullYear(), today.getMonth(), 1);
      to = today;
    }

    document.querySelectorAll<HTMLElement>("#daily-presets .chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.dailyPreset === preset);
    });
    Formatters.byId<HTMLInputElement>("daily-from").value = toLocalIsoDate(from);
    Formatters.byId<HTMLInputElement>("daily-to").value = toLocalIsoDate(to);

    if (reload) {
      void this.load().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    }
  }

  async load(): Promise<void> {
    const from = Formatters.byId<HTMLInputElement>("daily-from").value;
    const to = Formatters.byId<HTMLInputElement>("daily-to").value;
    const zona = Formatters.byId<HTMLSelectElement>("daily-zona").value;
    const report = await this.api.getDailyReport({ from, to, zona });
    this.render(report);
  }

  private render(report: DailyReportResponse): void {
    const s = report.summary || {
      total: 0,
      anulados: 0,
      revision: 0,
      rechazados: 0,
      duplicados: 0,
      errores: 0,
      ignorados: 0,
      valor_anulado: 0,
      by_zona: {},
    };

    const label =
      report.date_from === report.date_to
        ? `Fecha: ${report.date_from}`
        : `Periodo: ${report.date_from} a ${report.date_to}`;
    Formatters.byId<HTMLElement>("daily-range-label").textContent = label;

    const avg = s.anulados > 0 ? s.valor_anulado / s.anulados : 0;
    const rate = s.total > 0 ? Math.round((s.anulados / s.total) * 100) : 0;
    const fallos = Number(s.revision || 0) + Number(s.rechazados || 0) + Number(s.errores || 0);
    const zServ = (s.by_zona && s.by_zona["39628"]) || { total: 0, anulados: 0, valor_anulado: 0 };
    const zMult = (s.by_zona && s.by_zona["39627"]) || { total: 0, anulados: 0, valor_anulado: 0 };

    Formatters.byId<HTMLElement>("daily-kpi-valor").textContent = Formatters.money(s.valor_anulado);
    Formatters.byId<HTMLElement>("daily-kpi-avg").textContent = `Promedio por formulario: ${Formatters.money(Math.round(avg))}`;
    Formatters.byId<HTMLElement>("daily-kpi-anulados").textContent = String(s.anulados || 0);
    Formatters.byId<HTMLElement>("daily-kpi-rate").textContent = `${s.total || 0} recibidas · Éxito: ${rate}%`;
    Formatters.byId<HTMLElement>("daily-kpi-fallos").textContent = String(fallos);
    Formatters.byId<HTMLElement>("daily-kpi-fallos-sub").textContent =
      `${s.revision || 0} revisión · ${s.rechazados || 0} rechazados · ${s.errores || 0} error`;
    Formatters.byId<HTMLElement>("daily-kpi-empresas-val").textContent =
      `SERVIRED: ${Formatters.money(zServ.valor_anulado)} (${zServ.anulados || 0})`;
    Formatters.byId<HTMLElement>("daily-kpi-empresas-sub").textContent =
      `MULTIRED: ${Formatters.money(zMult.valor_anulado)} (${zMult.anulados || 0})`;

    const days = report.days || [];
    Formatters.byId<HTMLElement>("daily-days-tbody").innerHTML = days.length
      ? days
          .map((d) => {
            const dFallos = Number(d.revision || 0) + Number(d.rechazados || 0) + Number(d.errores || 0);
            return `
              <tr>
                <td class="mono"><strong>${Formatters.escapeHtml(d.day)}</strong></td>
                <td>${d.anulados} / ${d.total}</td>
                <td style="white-space: nowrap;"><strong>${Formatters.money(d.valor_anulado)}</strong></td>
                <td style="white-space: nowrap;">${Formatters.money(d.servired_valor)} <span class="muted">(${d.servired_anulados})</span></td>
                <td style="white-space: nowrap;">${Formatters.money(d.multired_valor)} <span class="muted">(${d.multired_anulados})</span></td>
                <td>${dFallos}</td>
                <td><button class="btn btn-xs daily-zoom-btn" data-day="${Formatters.escapeHtml(d.day)}">Ver día</button></td>
              </tr>`;
          })
          .join("")
      : `<tr><td colspan="7" class="muted" style="text-align: center; padding: 24px;">Sin solicitudes en el periodo seleccionado.</td></tr>`;

    const motivos = report.by_motivo || [];
    Formatters.byId<HTMLElement>("daily-motivos-tbody").innerHTML = motivos.length
      ? motivos
          .map(
            (m) => `
              <tr>
                <td><strong>${Formatters.escapeHtml(m.motivo)}</strong></td>
                <td>${m.anulados}</td>
                <td style="white-space: nowrap;"><strong>${Formatters.money(m.valor_anulado)}</strong></td>
              </tr>`
          )
          .join("")
      : `<tr><td colspan="3" class="muted" style="text-align: center; padding: 24px;">Sin anulaciones registradas en el periodo.</td></tr>`;

    const recs = report.records || [];
    Formatters.byId<HTMLElement>("daily-records-count").textContent =
      recs.length >= 200 ? `Mostrando últimas 200 solicitudes` : `${recs.length} registros`;
    Formatters.byId<HTMLElement>("daily-records-tbody").innerHTML = recs.length
      ? recs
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
                <td>${Formatters.estadoPillHtml(r.estado)}</td>
                <td>${
                  r.codigo_generado
                    ? `<button class="btn btn-xs mono copy-code-btn" data-code="${Formatters.escapeHtml(r.codigo_generado)}" title="Copiar código">${Formatters.escapeHtml(r.codigo_generado)} ⧉</button>`
                    : "—"
                }</td>
                <td><button class="btn btn-xs btn-primary view-rec-btn" data-id="${r.id}">Ver</button></td>
              </tr>`
          )
          .join("")
      : `<tr><td colspan="10" class="muted" style="text-align: center; padding: 24px;">No hay solicitudes en este periodo.</td></tr>`;
  }
}

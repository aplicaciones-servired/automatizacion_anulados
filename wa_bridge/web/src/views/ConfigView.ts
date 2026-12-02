import { ToastManager } from "../components/ToastManager.js";
import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import type { AlertSettings, BotStatus, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class ConfigView extends BaseView {
  readonly tabId: TabId = "config";
  readonly title = "Configuración y Catálogo PDV";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly getStatus: () => BotStatus | null;
  private searchTimer: number | undefined;

  constructor(api: ApiClient, toast: ToastManager, getStatus: () => BotStatus | null) {
    super();
    this.api = api;
    this.toast = toast;
    this.getStatus = getStatus;
  }

  mount(): void {
    Formatters.byId<HTMLInputElement>("cat-search").addEventListener("input", () => {
      window.clearTimeout(this.searchTimer);
      this.searchTimer = window.setTimeout(() => void this.loadCatalog(), 250);
    });
    Formatters.byId<HTMLSelectElement>("cat-zona").addEventListener("change", () => void this.loadCatalog());

    Formatters.byId<HTMLFormElement>("alert-settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const saveBtn = Formatters.byId<HTMLButtonElement>("btn-save-alerts");
      saveBtn.disabled = true;
      try {
        const res = await this.api.saveAlertSettings({
          primary: Formatters.byId<HTMLInputElement>("alert-primary").value.trim(),
          offhours_39628: Formatters.byId<HTMLInputElement>("alert-39628").value.trim(),
          offhours_39627: Formatters.byId<HTMLInputElement>("alert-39627").value.trim(),
        });
        this.renderAlertSettings(res.settings);
        this.toast.show("Números de alerta guardados correctamente", "ok");
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      } finally {
        saveBtn.disabled = false;
      }
    });
  }

  onActivate(): Promise<void> {
    this.renderConfig();
    return Promise.all([this.loadAlertSettings(), this.loadCatalog()]).then(() => undefined);
  }

  async loadAlertSettings(): Promise<void> {
    const res = await this.api.getAlertSettings();
    this.renderAlertSettings(res.settings);
  }

  private renderAlertSettings(settings: AlertSettings): void {
    Formatters.byId<HTMLInputElement>("alert-primary").value = settings.primary || "";
    Formatters.byId<HTMLInputElement>("alert-39628").value = settings.offhours_39628 || "";
    Formatters.byId<HTMLInputElement>("alert-39627").value = settings.offhours_39627 || "";

    const pill = Formatters.byId<HTMLElement>("alert-schedule-pill");
    const isPrimary = Boolean(settings.primary_schedule_active);
    pill.className = `pill ${isPrimary ? "pill-ok" : "pill-warn"}`;
    pill.innerHTML = `<span class="dot"></span><span>${
      isPrimary ? "Horario principal activo" : "Fuera de horario / Domingo (por zona)"
    }</span>`;
  }

  renderConfig(): void {
    const status = this.getStatus();
    const cfg = status?.config || {};
    const entries: Array<[string, unknown]> = [
      ["Modo backend", cfg.backend_mode],
      ["Usuario BD", cfg.bot_db_user_label],
      ["Dry Run", cfg.dry_run ? "Sí (simulación)" : "No (producción real)"],
      ["Modelo Gemini", cfg.gemini_model],
      ["Grupos configurados", cfg.wa_groups],
      ["Procesar fotos propias", cfg.wa_process_own_photos ? "Sí" : "No"],
      ["Responder en Dry Run", cfg.wa_reply_in_dry_run ? "Sí" : "No"],
      ["Alerta principal (L-S)", cfg.wa_alert_phone || "Deshabilitado"],
      ["Alerta fuera horario Jamundí", cfg.wa_alert_phone_offhours_39628 || "Deshabilitado"],
      ["Alerta fuera horario Yumbo", cfg.wa_alert_phone_offhours_39627 || "Deshabilitado"],
      ["Barrido al iniciar", cfg.wa_process_last_on_start ? "Sí" : "No"],
      ["Espera texto aclaratorio WA", `${cfg.wa_followup_text_seconds ?? 6} s`],
      ["Confianza mínima Gemini", cfg.min_confidence],
      ["Validar precio BD", cfg.require_price_match ? `Sí (±${cfg.price_tolerance_cop} COP)` : "No"],
      ["Exigir palabra ANULADO en foto", cfg.require_anulado_mark !== false ? "Sí" : "No"],
      ["Dashboard", `${cfg.dashboard_host || "0.0.0.0"}:${cfg.dashboard_port || 8080} (Auth: ${cfg.auth_enabled ? "Sí" : "No"})`],
    ];
    Formatters.byId<HTMLElement>("config-dl").innerHTML = entries
      .map(
        ([k, v]) => `
        <div class="kv-item">
          <dt>${Formatters.escapeHtml(k)}</dt>
          <dd>${Formatters.escapeHtml(v == null || v === "" ? "—" : v)}</dd>
        </div>`
      )
      .join("");
  }

  async loadCatalog(): Promise<void> {
    const search = Formatters.byId<HTMLInputElement>("cat-search").value.trim();
    const zona = Formatters.byId<HTMLSelectElement>("cat-zona").value;
    const data = await this.api.getCatalog({ zona, search, limit: 200 });
    const items = data.items || [];
    Formatters.byId<HTMLElement>("catalog-tbody").innerHTML = items.length
      ? items
          .map(
            (c) => `
          <tr>
            <td>${Formatters.escapeHtml(Formatters.zonaLabel(c.zona))}</td>
            <td class="mono"><strong>${Formatters.escapeHtml(c.codigo_pdv)}</strong></td>
            <td>${Formatters.escapeHtml(c.nombre_pdv)}</td>
            <td>${Formatters.escapeHtml(c.subzona || "—")}</td>
            <td class="muted">${Formatters.escapeHtml(c.direccion || "—")}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="muted" style="text-align: center; padding: 24px;">Sin coincidencias en el catálogo.</td></tr>`;
  }
}

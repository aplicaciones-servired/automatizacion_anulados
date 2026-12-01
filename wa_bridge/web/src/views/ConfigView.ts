import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import type { BotStatus, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class ConfigView extends BaseView {
  readonly tabId: TabId = "config";
  readonly title = "Configuración y Catálogo PDV";

  private readonly api: ApiClient;
  private readonly getStatus: () => BotStatus | null;
  private searchTimer: number | undefined;

  constructor(api: ApiClient, getStatus: () => BotStatus | null) {
    super();
    this.api = api;
    this.getStatus = getStatus;
  }

  mount(): void {
    Formatters.byId<HTMLInputElement>("cat-search").addEventListener("input", () => {
      window.clearTimeout(this.searchTimer);
      this.searchTimer = window.setTimeout(() => void this.loadCatalog(), 250);
    });
    Formatters.byId<HTMLSelectElement>("cat-zona").addEventListener("change", () => void this.loadCatalog());
  }

  onActivate(): Promise<void> {
    this.renderConfig();
    return this.loadCatalog();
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
      ["Teléfono alertas", cfg.wa_alert_phone || "Deshabilitado"],
      ["Barrido al iniciar", cfg.wa_process_last_on_start ? "Sí" : "No"],
      ["Confianza mínima Gemini", cfg.min_confidence],
      ["Validar precio BD", cfg.require_price_match ? `Sí (±${cfg.price_tolerance_cop} COP)` : "No"],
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

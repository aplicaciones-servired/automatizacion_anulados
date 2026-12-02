import { ToastManager } from "../components/ToastManager.js";
import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import type { AlertSettings, BotConfig, BotStatus, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

const DEFAULT_GEMINI_MODELS = [
  "gemini-4-hydrogen",
  "gemini-3.5-flash-lite",
  "gemini-3.8-flash",
  "gemini-3.6-flash",
  "gemini-3.1-flash-lite",
];

export class ConfigView extends BaseView {
  readonly tabId: TabId = "config";
  readonly title = "Configuración y Catálogo PDV";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly getStatus: () => BotStatus | null;
  private readonly onConfigSaved: () => Promise<void>;
  private readonly onCatalogChanged: () => void;
  private searchTimer: number | undefined;

  constructor(options: {
    api: ApiClient;
    toast: ToastManager;
    getStatus: () => BotStatus | null;
    onConfigSaved: () => Promise<void>;
    onCatalogChanged: () => void;
  }) {
    super();
    this.api = options.api;
    this.toast = options.toast;
    this.getStatus = options.getStatus;
    this.onConfigSaved = options.onConfigSaved;
    this.onCatalogChanged = options.onCatalogChanged;
  }

  mount(): void {
    Formatters.byId<HTMLInputElement>("cat-search").addEventListener("input", () => {
      window.clearTimeout(this.searchTimer);
      this.searchTimer = window.setTimeout(() => {
        void this.loadCatalog().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
      }, 250);
    });
    Formatters.byId<HTMLSelectElement>("cat-zona").addEventListener("change", () => {
      void this.loadCatalog().catch((err) => this.toast.show(err instanceof Error ? err.message : String(err), "err"));
    });

    Formatters.byId<HTMLFormElement>("bot-settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const saveBtn = Formatters.byId<HTMLButtonElement>("btn-save-bot-settings");
      saveBtn.disabled = true;
      try {
        const payload = {
          dry_run: Formatters.byId<HTMLSelectElement>("cfg-dry-run").value === "true",
          gemini_model: Formatters.byId<HTMLSelectElement>("cfg-gemini-model").value,
          gemini_api_key: Formatters.byId<HTMLInputElement>("cfg-gemini-key").value.trim(),
          bot_db_user_label: Formatters.byId<HTMLInputElement>("cfg-db-user-label").value.trim(),
          min_confidence: Number(Formatters.byId<HTMLInputElement>("cfg-min-confidence").value),
          price_tolerance_cop: Number(Formatters.byId<HTMLInputElement>("cfg-price-tol").value),
          wa_followup_text_seconds: Number(Formatters.byId<HTMLInputElement>("cfg-followup-sec").value),
          wa_process_last_on_start: Number(Formatters.byId<HTMLInputElement>("cfg-last-on-start").value),
          wa_group_servired: Formatters.byId<HTMLInputElement>("cfg-group-servired").value.trim(),
          wa_group_multired: Formatters.byId<HTMLInputElement>("cfg-group-multired").value.trim(),
          require_anulado_mark: Formatters.byId<HTMLInputElement>("cfg-require-anulado").checked,
          require_price_match: Formatters.byId<HTMLInputElement>("cfg-require-price").checked,
          wa_process_own_photos: Formatters.byId<HTMLInputElement>("cfg-own-photos").checked,
          wa_reply_in_dry_run: Formatters.byId<HTMLInputElement>("cfg-reply-dry").checked,
          dashboard_password: Formatters.byId<HTMLInputElement>("cfg-dash-pass").value,
          clear_dashboard_password: Formatters.byId<HTMLInputElement>("cfg-dash-pass-clear").checked,
        };
        const res = await this.api.saveBotSettings(payload);
        Formatters.byId<HTMLInputElement>("cfg-gemini-key").value = "";
        Formatters.byId<HTMLInputElement>("cfg-dash-pass").value = "";
        Formatters.byId<HTMLInputElement>("cfg-dash-pass-clear").checked = false;
        this.populateBotSettingsForm(res.config);
        this.renderConfig(res.config);
        await this.onConfigSaved();
        this.toast.show("Configuración guardada y aplicada en vivo", "ok");
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      } finally {
        saveBtn.disabled = false;
      }
    });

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
        await this.onConfigSaved();
        this.toast.show("Números de alerta guardados correctamente", "ok");
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      } finally {
        saveBtn.disabled = false;
      }
    });

    Formatters.byId<HTMLFormElement>("pdv-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const saveBtn = Formatters.byId<HTMLButtonElement>("btn-save-pdv");
      saveBtn.disabled = true;
      try {
        await this.api.upsertCatalogPdv({
          zona: Formatters.byId<HTMLSelectElement>("pdv-zona").value,
          codigo_pdv: Formatters.byId<HTMLInputElement>("pdv-codigo").value.trim(),
          nombre_pdv: Formatters.byId<HTMLInputElement>("pdv-nombre").value.trim(),
          subzona: Formatters.byId<HTMLInputElement>("pdv-subzona").value.trim(),
          direccion: Formatters.byId<HTMLInputElement>("pdv-direccion").value.trim(),
        });
        Formatters.byId<HTMLInputElement>("pdv-codigo").value = "";
        Formatters.byId<HTMLInputElement>("pdv-nombre").value = "";
        Formatters.byId<HTMLInputElement>("pdv-subzona").value = "";
        Formatters.byId<HTMLInputElement>("pdv-direccion").value = "";
        this.onCatalogChanged();
        await this.loadCatalog();
        this.toast.show("Punto de venta guardado en el catálogo", "ok");
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      } finally {
        saveBtn.disabled = false;
      }
    });

    Formatters.byId<HTMLElement>("catalog-tbody").addEventListener("click", async (e) => {
      const target = e.target as HTMLElement | null;
      const delBtn = target?.closest(".pdv-del-btn") as HTMLElement | null;
      if (!delBtn) return;
      const zona = delBtn.dataset.zona || "";
      const codigo = delBtn.dataset.codigo || "";
      const nombre = delBtn.dataset.nombre || codigo;
      if (!window.confirm(`¿Eliminar el PDV ${codigo} (${nombre}) del catálogo?`)) return;
      try {
        await this.api.deleteCatalogPdv(zona, codigo);
        this.onCatalogChanged();
        await this.loadCatalog();
        this.toast.show("Punto de venta eliminado del catálogo", "ok");
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      }
    });
  }

  onActivate(): Promise<void> {
    this.renderConfig();
    return Promise.all([this.loadBotSettings(), this.loadAlertSettings(), this.loadCatalog()]).then(() => undefined);
  }

  async loadBotSettings(): Promise<void> {
    const res = await this.api.getBotSettings();
    this.populateBotSettingsForm(res.config);
    this.renderConfig(res.config);
  }

  private populateBotSettingsForm(cfg: BotConfig): void {
    const models = Array.isArray(cfg.available_gemini_models) && cfg.available_gemini_models.length
      ? cfg.available_gemini_models
      : DEFAULT_GEMINI_MODELS;
    const modelSelect = Formatters.byId<HTMLSelectElement>("cfg-gemini-model");
    const orderedModels = cfg.gemini_model && !models.includes(cfg.gemini_model)
      ? [cfg.gemini_model, ...models]
      : models;
    modelSelect.innerHTML = orderedModels
      .map((m) => `<option value="${Formatters.escapeHtml(m)}">${Formatters.escapeHtml(m)}</option>`)
      .join("");
    if (cfg.gemini_model) {
      modelSelect.value = cfg.gemini_model;
    }

    Formatters.byId<HTMLSelectElement>("cfg-dry-run").value = cfg.dry_run ? "true" : "false";
    Formatters.byId<HTMLInputElement>("cfg-db-user-label").value = cfg.bot_db_user_label || "BOT_ANULADOS";
    Formatters.byId<HTMLInputElement>("cfg-min-confidence").value = String(cfg.min_confidence ?? 0.75);
    Formatters.byId<HTMLInputElement>("cfg-price-tol").value = String(cfg.price_tolerance_cop ?? 0);
    Formatters.byId<HTMLInputElement>("cfg-followup-sec").value = String(cfg.wa_followup_text_seconds ?? 6);
    Formatters.byId<HTMLInputElement>("cfg-last-on-start").value = String(cfg.wa_process_last_on_start ?? 2);

    const groups = cfg.wa_groups || {};
    const groupServired =
      cfg.wa_group_servired || Object.entries(groups).find(([, z]) => String(z) === "39628")?.[0] || "";
    const groupMultired =
      cfg.wa_group_multired || Object.entries(groups).find(([, z]) => String(z) === "39627")?.[0] || "";
    Formatters.byId<HTMLInputElement>("cfg-group-servired").value = groupServired;
    Formatters.byId<HTMLInputElement>("cfg-group-multired").value = groupMultired;

    Formatters.byId<HTMLInputElement>("cfg-require-anulado").checked = cfg.require_anulado_mark !== false;
    Formatters.byId<HTMLInputElement>("cfg-require-price").checked = Boolean(cfg.require_price_match);
    Formatters.byId<HTMLInputElement>("cfg-own-photos").checked = Boolean(cfg.wa_process_own_photos);
    Formatters.byId<HTMLInputElement>("cfg-reply-dry").checked = Boolean(cfg.wa_reply_in_dry_run);

    const keyPill = Formatters.byId<HTMLElement>("cfg-gemini-key-status");
    if (cfg.gemini_api_key_configured) {
      keyPill.className = "pill pill-ok";
      keyPill.innerHTML = `<span class="dot"></span><span>API Key activa (${Formatters.escapeHtml(cfg.gemini_api_key_hint || "***")})</span>`;
    } else {
      keyPill.className = "pill pill-err";
      keyPill.innerHTML = `<span class="dot"></span><span>Sin API Key Gemini</span>`;
    }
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

  private static formatGroupsSummary(waGroups: Record<string, string> | undefined): string {
    if (!waGroups || typeof waGroups !== "object") return "—";
    const entries = Object.entries(waGroups);
    if (!entries.length) return "—";
    return entries.map(([name, zona]) => `${name} (${zona})`).join(" · ");
  }

  renderConfig(overrideCfg?: BotConfig): void {
    const status = this.getStatus();
    const cfg = overrideCfg || status?.config || {};
    const entries: Array<[string, unknown]> = [
      ["Modo backend", cfg.backend_mode],
      ["Usuario BD", cfg.bot_db_user_label],
      ["Dry Run", cfg.dry_run ? "Sí (simulación)" : "No (producción real)"],
      ["Modelo Gemini", cfg.gemini_model],
      ["API Key Gemini", cfg.gemini_api_key_configured ? `Configurada (${cfg.gemini_api_key_hint || "***"})` : "No configurada"],
      ["Grupos configurados", ConfigView.formatGroupsSummary(cfg.wa_groups)],
      ["Procesar fotos propias", cfg.wa_process_own_photos ? "Sí" : "No"],
      ["Responder en Dry Run", cfg.wa_reply_in_dry_run ? "Sí" : "No"],
      ["Alerta principal (L-S)", cfg.wa_alert_phone || "Deshabilitado"],
      ["Alerta fuera horario Jamundí", cfg.wa_alert_phone_offhours_39628 || "Deshabilitado"],
      ["Alerta fuera horario Yumbo", cfg.wa_alert_phone_offhours_39627 || "Deshabilitado"],
      ["Barrido al iniciar", `${Number(cfg.wa_process_last_on_start || 0)} foto(s) por grupo`],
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
            <td>
              <button class="btn btn-xs btn-err pdv-del-btn" data-zona="${Formatters.escapeHtml(c.zona)}" data-codigo="${Formatters.escapeHtml(c.codigo_pdv)}" data-nombre="${Formatters.escapeHtml(c.nombre_pdv)}">Eliminar</button>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted" style="text-align: center; padding: 24px;">Sin coincidencias en el catálogo.</td></tr>`;
  }
}

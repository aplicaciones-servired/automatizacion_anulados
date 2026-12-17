import { DashboardConfig } from "../types/DashboardTypes";

export class ConfigSanitizer {
  static sanitize(config: DashboardConfig): Record<string, unknown> {
    const waGroups = config.wa_groups || {};
    const waGroupServired =
      config.wa_group_servired ||
      Object.entries(waGroups).find(([, z]) => String(z) === "39628")?.[0] ||
      "";
    const waGroupMultired =
      config.wa_group_multired ||
      Object.entries(waGroups).find(([, z]) => String(z) === "39627")?.[0] ||
      "";

    return {
      backend_mode: config.backend_mode,
      bot_db_user_label: config.bot_db_user_label,
      dry_run: Boolean(config.dry_run),
      gemini_model: config.gemini_model,
      gemini_api_key_configured: Boolean(config.gemini_api_key_configured),
      gemini_api_key_hint: config.gemini_api_key_hint || "",
      available_gemini_models: Array.isArray(config.available_gemini_models) ? config.available_gemini_models : [],
      wa_groups: waGroups,
      wa_group_servired: waGroupServired,
      wa_group_multired: waGroupMultired,
      wa_process_own_photos: Boolean(config.wa_process_own_photos),
      wa_reply_in_dry_run: Boolean(config.wa_reply_in_dry_run),
      wa_alert_phone: config.wa_alert_phone || "",
      wa_alert_phone_offhours_39628: config.wa_alert_phone_offhours_39628 || "",
      wa_alert_phone_offhours_39627: config.wa_alert_phone_offhours_39627 || "",
      wa_process_last_on_start: Number(config.wa_process_last_on_start || 0),
      wa_followup_text_seconds: Number(config.wa_followup_text_seconds ?? 6),
      min_confidence: Number(config.min_confidence || 0.75),
      require_price_match: Boolean(config.require_price_match),
      price_tolerance_cop: Number(config.price_tolerance_cop || 0),
      require_anulado_mark: config.require_anulado_mark !== false,
      dashboard_host: config.dashboard_host || "0.0.0.0",
      dashboard_port: Number(config.dashboard_port || 8080),
      auth_enabled: Boolean(config.dashboard_password && String(config.dashboard_password).length > 0),
    };
  }

  static csvEscape(value: unknown): string {
    const str = String(value === null || value === undefined ? "" : value);
    if (/[",\r\n]/.test(str)) {
      return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
  }
}

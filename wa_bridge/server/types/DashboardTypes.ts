export interface MonitoredGroup {
  name: string;
  zona: string;
}

export interface CurrentQueueItem {
  grupo?: string;
  zona?: string;
  remitente?: string;
  wa_message_id?: string;
}

export interface DashboardConfig {
  backend_mode?: string;
  bot_db_user_label?: string;
  dry_run?: boolean;
  gemini_model?: string;
  gemini_api_key_configured?: boolean;
  gemini_api_key_hint?: string;
  available_gemini_models?: string[];
  wa_groups?: Record<string, string>;
  wa_group_servired?: string;
  wa_group_multired?: string;
  wa_process_own_photos?: boolean;
  wa_reply_in_dry_run?: boolean;
  wa_alert_phone?: string;
  wa_alert_phone_offhours_39628?: string;
  wa_alert_phone_offhours_39627?: string;
  wa_process_last_on_start?: number;
  wa_followup_text_seconds?: number;
  min_confidence?: number;
  require_price_match?: boolean;
  price_tolerance_cop?: number;
  require_anulado_mark?: boolean;
  dashboard_host?: string;
  dashboard_port?: number;
  dashboard_password?: string;
  auth_enabled?: boolean;
  fotos_dir: string;
}

export interface BotState {
  status?: string;
  qr_raw?: string;
  qr_updated_at?: string | null;
  paused?: boolean;
  queue_length?: number;
  current_item?: CurrentQueueItem | null;
  monitored_groups?: MonitoredGroup[];
  last_error?: string;
}

export interface WorkerClient {
  sendCommand(payload: Record<string, unknown>): Promise<Record<string, any>>;
}

export interface SendGroupReplyParams {
  grupo: string;
  zona: string;
  replyText: string;
  originalWaMessageId: string;
}

export interface BotActions {
  pause?: () => Promise<unknown> | unknown;
  resume?: () => Promise<unknown> | unknown;
  catchup?: () => Promise<unknown> | unknown;
  restart?: () => Promise<unknown> | unknown;
  logout?: () => Promise<unknown> | unknown;
  sendGroupReply?: (params: SendGroupReplyParams) => Promise<unknown>;
  applyRuntimeConfig?: (updated: Partial<DashboardConfig>) => Promise<void> | void;
  [key: string]: ((...args: any[]) => any) | undefined;
}

export interface LogEntry {
  id: number;
  ts: string;
  level: string;
  source: string;
  message: string;
}

export interface DashboardServerOptions {
  config: DashboardConfig;
  worker: WorkerClient;
  getBotState?: () => BotState;
  actions?: BotActions;
}

export interface StartResult {
  port: number;
  urls: string[];
}

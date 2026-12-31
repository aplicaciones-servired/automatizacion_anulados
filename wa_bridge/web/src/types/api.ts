export const VALID_SERIES: readonly string[] = ["G1S", "G1M", "100", "200"];

export const VALID_ESTADOS: readonly string[] = [
  "ANULADO",
  "DRY_RUN",
  "RECHAZADO",
  "REVISION_MANUAL",
  "ERROR",
  "DUPLICADO",
  "IGNORADO",
];

export const VALID_MOTIVOS: readonly string[] = [
  "NO IMPRESO",
  "MAL IMPRESO",
  "BIEN IMPRESO",
  "EN BLANCO",
  "PROMOCIONAL",
];

export const VALID_NOTAS: readonly string[] = [
  "No imprimio la serie",
  "Impresion incompleta (termino de rollo)",
  "Informacion remontada",
  "Informacion incompleta",
  "Error en el valor del formulario",
  "Error en el numero de serie",
  "Error en la loteria",
  "Formulario impreso en papel blanco",
  "Serie ilegible",
  "Serie duplicada",
  "Formulario cortado o danado",
  "Formulario no llego fisico",
  "Impreso en lapiz",
  "Otros",
];

export type TabId = "panel" | "daily" | "reports" | "charts" | "records" | "photo" | "direct" | "logs" | "learning" | "config";
export type ControlAction = "pause" | "resume" | "catchup" | "restart" | "logout";
export type ToastKind = "info" | "ok" | "warn" | "err";
export type LearningTipo = "instruccion" | "motivo_patron" | "pdv_alias" | "ignorar_patron";

export interface AuthMeResponse {
  auth_required: boolean;
  authenticated: boolean;
}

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

export interface BotConfig {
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
  auth_enabled?: boolean;
}

export interface SaveBotSettingsPayload {
  dry_run: boolean;
  gemini_model: string;
  gemini_api_key?: string;
  bot_db_user_label: string;
  min_confidence: number;
  price_tolerance_cop: number;
  wa_followup_text_seconds: number;
  wa_process_last_on_start: number;
  wa_group_servired: string;
  wa_group_multired: string;
  require_anulado_mark: boolean;
  require_price_match: boolean;
  wa_process_own_photos: boolean;
  wa_reply_in_dry_run: boolean;
  dashboard_password?: string;
  clear_dashboard_password?: boolean;
}

export interface UpsertCatalogPayload {
  zona: string;
  codigo_pdv: string;
  nombre_pdv: string;
  subzona?: string;
  direccion?: string;
}

export interface BotStatus {
  status: string;
  qr_svg?: string;
  qr_updated_at?: string | null;
  paused?: boolean;
  queue_length?: number;
  current_item?: CurrentQueueItem | null;
  monitored_groups?: MonitoredGroup[];
  last_error?: string;
  started_at?: string;
  uptime_sec?: number;
  config?: BotConfig;
}

export interface ZoneStat {
  total: number;
  anulados: number;
  valor_anulado: number;
}

export interface DailyStat {
  day: string;
  total: number;
  anulados: number;
  fallos: number;
  valor_anulado?: number;
}

export interface StatsResponse {
  total: number;
  today_total: number;
  by_estado: Record<string, number>;
  today_by_estado: Record<string, number>;
  pending_count?: number;
  today_pending_count?: number;
  by_zona: Record<string, ZoneStat>;
  today_by_zona?: Record<string, ZoneStat>;
  valor_anulado_total: number;
  valor_anulado_hoy: number;
  daily_7d: DailyStat[];
}

export interface RecordItem {
  id: number;
  created_at: string;
  wa_message_id?: string;
  grupo: string;
  zona: string;
  remitente?: string;
  foto_path?: string;
  foto_name?: string;
  texto_mensaje?: string;
  serie?: string;
  numero?: string;
  motivo?: string;
  nota?: string;
  observaciones?: string;
  valor?: number;
  estado: string;
  codigo_generado?: string;
  detalle?: string;
  resuelto_at?: string | null;
  resuelto_nota?: string;
  resuelto_por_id?: number | null;
}

export interface WaReplyResult {
  sent: boolean;
  mode?: string;
  reason?: string;
}

export interface ProcessOutcomeItem {
  record_id?: number | null;
  estado: string;
  zona?: string;
  empresa?: string;
  serie?: string;
  numero?: string;
  motivo?: string;
  nota?: string;
  observaciones?: string;
  valor?: number | null;
  codigo_generado?: string | null;
  detalle?: string;
  reply_text?: string;
  payload_simulado?: {
    fecha?: string;
    hora?: string;
    hora_consulta?: string;
    fechasys?: string;
    [key: string]: unknown;
  } | null;
}

export interface ProcessWebPhotoPayload {
  zona: string;
  texto_mensaje?: string;
  image_data_url: string;
  simulate?: boolean;
}

export interface ProcessWebPhotoResponse {
  ok: boolean;
  simulate: boolean;
  foto_name?: string;
  reply_text?: string;
  outcomes: ProcessOutcomeItem[];
}

export interface ReprocessRecordPayload {
  texto_mensaje?: string;
  send_wa_reply?: boolean;
}

export interface ManualAnnulPayload {
  serie: string;
  numero: string;
  motivo: string;
  nota: string;
  observaciones?: string;
  valor_foto?: number | null;
  send_wa_reply?: boolean;
}

export interface ResolveRecordPayload {
  resolved: boolean;
  nota?: string;
}

export interface UpdateRecordPayload {
  zona?: string;
  estado?: string;
  serie?: string;
  numero?: string;
  motivo?: string;
  nota?: string;
  observaciones?: string;
  valor?: number | null;
  codigo_generado?: string;
  detalle?: string;
  texto_mensaje?: string;
  remitente?: string;
  sync_db?: boolean;
}

export interface UpdateRecordResponse {
  ok: boolean;
  record?: RecordItem | null;
  db_synced?: boolean;
  db_message?: string;
}

export interface DailyReportRow {
  day: string;
  total: number;
  anulados: number;
  revision: number;
  rechazados: number;
  errores: number;
  duplicados: number;
  valor_anulado: number;
  servired_anulados: number;
  servired_valor: number;
  multired_anulados: number;
  multired_valor: number;
}

export interface DailyMotivoStat {
  motivo: string;
  anulados: number;
  valor_anulado: number;
}

export interface DailyReportSummary {
  total: number;
  anulados: number;
  revision: number;
  rechazados: number;
  duplicados: number;
  errores: number;
  ignorados: number;
  valor_anulado: number;
  by_zona: Record<string, ZoneStat>;
}

export interface DailyReportResponse {
  date_from: string;
  date_to: string;
  zona: string;
  summary: DailyReportSummary;
  days: DailyReportRow[];
  by_motivo: DailyMotivoStat[];
  records: RecordItem[];
}

export interface RecordActionResponse {
  ok: boolean;
  record_id?: number;
  record?: RecordItem;
  reply_text?: string;
  wa_reply?: WaReplyResult | null;
  outcomes?: ProcessOutcomeItem[];
  outcome?: ProcessOutcomeItem;
}

export interface RecordsResponse {
  total: number;
  items: RecordItem[];
}

export interface CatalogItem {
  zona: string;
  codigo_pdv: string;
  nombre_pdv: string;
  subzona?: string;
  direccion?: string;
}

export interface CatalogResponse {
  total: number;
  items: CatalogItem[];
}

export interface LearningRule {
  id: number;
  created_at?: string;
  updated_at?: string;
  tipo: LearningTipo | string;
  origen: string;
  zona: string;
  patron: string;
  valor_objetivo: string;
  etiqueta?: string;
  solicitud_id?: number | null;
  hits: number;
  activo: number | boolean;
}

export interface LearningSummary {
  total: number;
  active: number;
  total_hits: number;
  by_tipo?: Record<string, number>;
  by_origen?: Record<string, number>;
}

export interface LearningResponse {
  summary: LearningSummary;
  items: LearningRule[];
}

export interface CreateLearningPayload {
  tipo: LearningTipo | string;
  zona: string;
  patron: string;
  valor_objetivo: string;
  etiqueta?: string;
  solicitud_id?: number | null;
}

export interface LogItem {
  id?: number;
  ts: string;
  level: string;
  source: string;
  message: string;
}

export interface LogsResponse {
  items: LogItem[];
}

export interface AlertSettings {
  primary: string;
  offhours_39628: string;
  offhours_39627: string;
  primary_schedule_active?: boolean;
  schedule_label?: string;
}

export interface SaveAlertSettingsPayload {
  primary: string;
  offhours_39628: string;
  offhours_39627: string;
}

export interface DirectLookupInfo {
  found: boolean;
  can_annul: boolean;
  already_annulled: boolean;
  existing_codigo?: string | null;
  closed: boolean;
  not_found: boolean;
  zona: string;
  serie: string;
  numero: string;
  serie_completa: string;
  loteria: string;
  fecha_sorteo: string;
  hora_final: string;
  valor?: number | null;
  vendedor: string;
  documento: string;
  estado_badge: string;
  alert_message: string;
  ubcneg_trtrio_codigo: string;
}

export interface DirectExtractedCandidate {
  serie: string;
  numero: string;
  motivo: string;
  nota: string;
  observaciones: string;
  valor_foto?: number | null;
  confianza: number;
  tiene_marca_anulado: boolean;
  explicacion: string;
  punto_venta_foto: string;
  loteria_foto: string;
  cedula_foto: string;
  suggested_zona: string;
}

export interface DirectAnalyzeResponse {
  ok: boolean;
  foto_name: string;
  es_anulacion: boolean;
  explicacion: string;
  motor: string;
  suggested_zona: string;
  extracted: DirectExtractedCandidate | null;
  candidates: DirectExtractedCandidate[];
  lookup: DirectLookupInfo | null;
  lookup_error?: string;
  suggested_observaciones?: string;
}

export interface DirectLookupResponse {
  ok: boolean;
  lookup: DirectLookupInfo | null;
  pdv_label?: string;
}

export interface DirectInsertPayload {
  zona: string;
  serie: string;
  numero: string;
  motivo: string;
  nota: string;
  observaciones?: string;
  texto_mensaje?: string;
  foto_name?: string;
  image_data_url?: string;
  remitente?: string;
  fecha_insercion?: string;
  hora_insercion?: string;
}

export interface DirectInsertResponse {
  ok: boolean;
  foto_name?: string;
  outcome: ProcessOutcomeItem | null;
}

export type ReportSourceId = "bot" | "mysql";
export type ReportTypeId =
  | "detail"
  | "by_motivo"
  | "by_motivo_nota"
  | "by_pdv"
  | "by_asesora"
  | "by_day"
  | "by_zona"
  | "by_loteria"
  | "by_estado";

export type ReportExportFormat = "xlsx" | "csv" | "json";

export interface ReportFieldMeta {
  key: string;
  label: string;
  category: string;
  data_type: "text" | "money" | "number" | "date" | "status" | "code";
  default_selected: boolean;
  sortable: boolean;
  export_width: number;
  sources: string[];
}

export interface ReportTypeMeta {
  id: ReportTypeId;
  label: string;
  description: string;
  mode: "detail" | "grouped";
}

export interface ReportSourceMeta {
  id: ReportSourceId;
  label: string;
  description: string;
  available: boolean;
}

export interface ReportPdvOption {
  zona: string;
  codigo_pdv: string;
  nombre_pdv: string;
  subzona: string;
}

export interface ReportMetadataResponse {
  sources: ReportSourceMeta[];
  report_types: ReportTypeMeta[];
  detail_fields: ReportFieldMeta[];
  metric_fields: ReportFieldMeta[];
  motivos: string[];
  notas: string[];
  estados_bot: string[];
  estados_mysql: string[];
  series: string[];
  subzonas: string[];
  pdvs: ReportPdvOption[];
}

export interface CustomReportQuery {
  source: ReportSourceId;
  report_type: ReportTypeId;
  date_from: string;
  date_to: string;
  zona: string;
  motivos: string[];
  notas: string[];
  estados: string[];
  pdv: string;
  subzona: string;
  cedula_asesora: string;
  nombre_asesora: string;
  loteria: string;
  serie: string;
  creador: string;
  search: string;
  valor_min: number | null;
  valor_max: number | null;
  fields: string[];
  metrics: string[];
  sort_by: string;
  sort_dir: "asc" | "desc";
  limit: number;
  offset: number;
}

export interface CustomReportColumn {
  key: string;
  label: string;
  category: string;
  data_type: "text" | "money" | "number" | "date" | "status" | "code";
  default_selected: boolean;
  sortable: boolean;
  export_width: number;
  sources?: string[];
}

export interface CustomReportSummary {
  total_records: number;
  anulados: number;
  fallos: number;
  valor_total: number;
  valor_anulado: number;
  unique_pdvs: number;
  unique_asesoras: number;
}

export interface CustomReportChartItem {
  label: string;
  value: number;
  count: number;
  filter_key: string;
  filter_value: string;
}

export interface ReportDrilldownTarget {
  filter_key: string;
  value: string;
  nota?: string;
}

export type CustomReportRow = Record<string, unknown> & {
  _record_id?: number;
  _drilldown?: ReportDrilldownTarget;
};

export interface CustomReportResponse {
  source: ReportSourceId;
  report_type: ReportTypeId;
  report_label: string;
  date_from: string;
  date_to: string;
  total_matching: number;
  returned_rows: number;
  offset: number;
  limit: number;
  columns: CustomReportColumn[];
  rows: CustomReportRow[];
  summary: CustomReportSummary;
  chart: CustomReportChartItem[];
  generated_at: string;
}

export interface SavedReportTemplate {
  id: string;
  name: string;
  builtin?: boolean;
  query: Partial<CustomReportQuery>;
}

export interface MysqlHealthResponse {
  configured: boolean;
  connected: boolean;
  engine: string;
  jamundi_count: number;
  yumbo_count: number;
  error?: string;
}

export interface ToastMessage {
  id: number;
  message: string;
  kind: ToastKind;
}

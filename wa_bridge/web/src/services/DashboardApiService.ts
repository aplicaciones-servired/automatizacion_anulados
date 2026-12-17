import type {
  AlertSettings,
  AuthMeResponse,
  BotConfig,
  BotStatus,
  CatalogItem,
  CatalogResponse,
  ControlAction,
  CreateLearningPayload,
  CustomReportQuery,
  CustomReportResponse,
  DailyReportResponse,
  DirectAnalyzeResponse,
  DirectInsertPayload,
  DirectInsertResponse,
  DirectLookupResponse,
  LearningResponse,
  LearningRule,
  LogsResponse,
  ManualAnnulPayload,
  MysqlHealthResponse,
  ProcessWebPhotoPayload,
  ProcessWebPhotoResponse,
  RecordActionResponse,
  RecordItem,
  RecordsResponse,
  ReportExportFormat,
  ReportMetadataResponse,
  ReprocessRecordPayload,
  ResolveRecordPayload,
  SaveAlertSettingsPayload,
  SaveBotSettingsPayload,
  StatsResponse,
  UpdateRecordPayload,
  UpdateRecordResponse,
  UpsertCatalogPayload,
} from "../types/api";
import { HttpClient } from "./HttpClient";

export class DashboardApiService {
  private readonly http: HttpClient;

  constructor(onUnauthorized: () => void) {
    this.http = new HttpClient(onUnauthorized);
  }

  getAuthMe(): Promise<AuthMeResponse> {
    return this.http.get("/api/auth/me");
  }

  login(password: string): Promise<{ ok: boolean }> {
    return this.http.post("/api/login", { password });
  }

  logout(): Promise<{ ok: boolean }> {
    return this.http.post("/api/logout");
  }

  getStatus(): Promise<BotStatus> {
    return this.http.get("/api/status");
  }

  getStats(): Promise<StatsResponse> {
    return this.http.get("/api/stats");
  }

  getDailyReport(params: { from?: string; to?: string; zona?: string }): Promise<DailyReportResponse> {
    return this.http.get("/api/reports/daily", {
      from: params.from || "",
      to: params.to || "",
      zona: params.zona || "",
    });
  }

  getReportMetadata(): Promise<ReportMetadataResponse> {
    return this.http.get("/api/reports/meta");
  }

  runCustomReport(query: CustomReportQuery): Promise<CustomReportResponse> {
    return this.http.post("/api/reports/query", query);
  }

  exportCustomReport(
    query: CustomReportQuery,
    format: ReportExportFormat
  ): Promise<{ blob: Blob; filename: string }> {
    return this.http.downloadBlob("/api/reports/export", { format, query }, `reporte_anulados.${format}`);
  }

  getMysqlHealth(): Promise<MysqlHealthResponse> {
    return this.http.get("/api/reports/mysql-health");
  }

  getLogs(): Promise<LogsResponse> {
    return this.http.get("/api/logs");
  }

  getRecords(params: {
    estado?: string;
    zona?: string;
    search?: string;
    limit?: number;
    offset?: number;
  }): Promise<RecordsResponse> {
    return this.http.get("/api/records", {
      estado: params.estado || "",
      zona: params.zona || "",
      search: params.search || "",
      limit: params.limit ?? 25,
      offset: params.offset ?? 0,
    });
  }

  getRecord(id: number | string): Promise<RecordItem> {
    return this.http.get(`/api/records/${encodeURIComponent(String(id))}`);
  }

  reprocessRecord(id: number | string, payload: ReprocessRecordPayload): Promise<RecordActionResponse> {
    return this.http.post(`/api/records/${encodeURIComponent(String(id))}/reprocess`, payload);
  }

  manualAnnulRecord(id: number | string, payload: ManualAnnulPayload): Promise<RecordActionResponse> {
    return this.http.post(`/api/records/${encodeURIComponent(String(id))}/manual-annul`, payload);
  }

  resolveRecord(
    id: number | string,
    payload: ResolveRecordPayload
  ): Promise<{ ok: boolean; record?: RecordItem | null }> {
    return this.http.post(`/api/records/${encodeURIComponent(String(id))}/resolve`, payload);
  }

  updateRecord(id: number | string, payload: UpdateRecordPayload): Promise<UpdateRecordResponse> {
    return this.http.put(`/api/records/${encodeURIComponent(String(id))}`, payload);
  }

  getCatalog(params: { zona?: string; search?: string; limit?: number }): Promise<CatalogResponse> {
    return this.http.get("/api/catalog", {
      zona: params.zona || "",
      search: params.search || "",
      limit: params.limit ?? 200,
    });
  }

  upsertCatalogPdv(payload: UpsertCatalogPayload): Promise<{ ok: boolean; item: CatalogItem | null }> {
    return this.http.post("/api/catalog", payload);
  }

  deleteCatalogPdv(zona: string, codigoPdv: string): Promise<{ ok: boolean }> {
    return this.http.delete("/api/catalog", { zona, codigo_pdv: codigoPdv });
  }

  getLearning(params: { tipo?: string; zona?: string; limit?: number }): Promise<LearningResponse> {
    return this.http.get("/api/learning", {
      tipo: params.tipo || "",
      zona: params.zona || "",
      limit: params.limit ?? 250,
    });
  }

  createLearning(payload: CreateLearningPayload): Promise<{ ok: boolean; item: LearningRule }> {
    return this.http.post("/api/learning", payload);
  }

  toggleLearning(id: number | string, activo: boolean): Promise<{ ok: boolean }> {
    return this.http.post(`/api/learning/${encodeURIComponent(String(id))}/toggle`, { activo });
  }

  deleteLearning(id: number | string): Promise<{ ok: boolean }> {
    return this.http.delete(`/api/learning/${encodeURIComponent(String(id))}`);
  }

  sendControl(action: ControlAction): Promise<{ ok: boolean; result?: unknown; status?: BotStatus }> {
    return this.http.post(`/api/control/${action}`);
  }

  getAlertSettings(): Promise<{ settings: AlertSettings }> {
    return this.http.get("/api/settings/alerts");
  }

  saveAlertSettings(payload: SaveAlertSettingsPayload): Promise<{ ok: boolean; settings: AlertSettings }> {
    return this.http.post("/api/settings/alerts", payload);
  }

  getBotSettings(): Promise<{ config: BotConfig }> {
    return this.http.get("/api/settings/bot");
  }

  saveBotSettings(payload: SaveBotSettingsPayload): Promise<{ ok: boolean; config: BotConfig }> {
    return this.http.post("/api/settings/bot", payload);
  }

  processWebPhoto(payload: ProcessWebPhotoPayload): Promise<ProcessWebPhotoResponse> {
    return this.http.post("/api/tools/process-photo", payload);
  }

  directAnalyzePhoto(payload: {
    zona: string;
    image_data_url: string;
    texto_mensaje?: string;
  }): Promise<DirectAnalyzeResponse> {
    return this.http.post("/api/tools/direct-analyze", payload);
  }

  directLookup(payload: { zona: string; serie: string; numero: string }): Promise<DirectLookupResponse> {
    return this.http.post("/api/tools/direct-lookup", payload);
  }

  directInsert(payload: DirectInsertPayload): Promise<DirectInsertResponse> {
    return this.http.post("/api/tools/direct-insert", payload);
  }
}

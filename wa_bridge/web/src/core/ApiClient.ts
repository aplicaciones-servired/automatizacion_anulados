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
} from "../types/api.js";

export class ApiClient {
  private readonly onUnauthorized: () => void;

  constructor(onUnauthorized: () => void) {
    this.onUnauthorized = onUnauthorized;
  }

  private async request<T>(url: string, init: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      ...((init.headers as Record<string, string> | undefined) || {}),
    };
    const res = await fetch(url, {
      credentials: "same-origin",
      ...init,
      headers,
    });
    if (res.status === 401) {
      this.onUnauthorized();
      throw new Error("Sesión expirada");
    }
    const data = (await res.json().catch(() => ({}))) as T & { error?: string };
    if (!res.ok) {
      throw new Error(data.error || `Error HTTP ${res.status}`);
    }
    return data;
  }

  async getAuthMe(): Promise<AuthMeResponse> {
    const res = await fetch("/api/auth/me", { credentials: "same-origin" });
    return (await res.json()) as AuthMeResponse;
  }

  async login(password: string): Promise<{ ok: boolean }> {
    const res = await fetch("/api/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    const data = (await res.json().catch(() => ({}))) as { ok?: boolean; error?: string };
    if (!res.ok) {
      throw new Error(data.error || `Error HTTP ${res.status}`);
    }
    return { ok: Boolean(data.ok) };
  }

  logout(): Promise<{ ok: boolean }> {
    return this.request("/api/logout", { method: "POST" });
  }

  getStatus(): Promise<BotStatus> {
    return this.request("/api/status");
  }

  getStats(): Promise<StatsResponse> {
    return this.request("/api/stats");
  }

  getDailyReport(params: { from?: string; to?: string; zona?: string }): Promise<DailyReportResponse> {
    const qs = new URLSearchParams({
      from: params.from || "",
      to: params.to || "",
      zona: params.zona || "",
    });
    return this.request(`/api/reports/daily?${qs.toString()}`);
  }

  getLogs(): Promise<LogsResponse> {
    return this.request("/api/logs");
  }

  getRecords(params: {
    estado?: string;
    zona?: string;
    search?: string;
    limit?: number;
    offset?: number;
  }): Promise<RecordsResponse> {
    const qs = new URLSearchParams({
      estado: params.estado || "",
      zona: params.zona || "",
      search: params.search || "",
      limit: String(params.limit ?? 25),
      offset: String(params.offset ?? 0),
    });
    return this.request(`/api/records?${qs.toString()}`);
  }

  getRecord(id: number | string): Promise<RecordItem> {
    return this.request(`/api/records/${encodeURIComponent(String(id))}`);
  }

  reprocessRecord(id: number | string, payload: ReprocessRecordPayload): Promise<RecordActionResponse> {
    return this.request(`/api/records/${encodeURIComponent(String(id))}/reprocess`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  manualAnnulRecord(id: number | string, payload: ManualAnnulPayload): Promise<RecordActionResponse> {
    return this.request(`/api/records/${encodeURIComponent(String(id))}/manual-annul`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  resolveRecord(id: number | string, payload: ResolveRecordPayload): Promise<{ ok: boolean; record?: RecordItem | null }> {
    return this.request(`/api/records/${encodeURIComponent(String(id))}/resolve`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  updateRecord(id: number | string, payload: UpdateRecordPayload): Promise<UpdateRecordResponse> {
    return this.request(`/api/records/${encodeURIComponent(String(id))}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  }

  getCatalog(params: { zona?: string; search?: string; limit?: number }): Promise<CatalogResponse> {
    const qs = new URLSearchParams({
      zona: params.zona || "",
      search: params.search || "",
      limit: String(params.limit ?? 200),
    });
    return this.request(`/api/catalog?${qs.toString()}`);
  }

  upsertCatalogPdv(payload: UpsertCatalogPayload): Promise<{ ok: boolean; item: CatalogItem | null }> {
    return this.request("/api/catalog", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  deleteCatalogPdv(zona: string, codigoPdv: string): Promise<{ ok: boolean }> {
    const qs = new URLSearchParams({
      zona,
      codigo_pdv: codigoPdv,
    });
    return this.request(`/api/catalog?${qs.toString()}`, {
      method: "DELETE",
    });
  }

  getLearning(params: { tipo?: string; zona?: string; limit?: number }): Promise<LearningResponse> {
    const qs = new URLSearchParams({
      tipo: params.tipo || "",
      zona: params.zona || "",
      limit: String(params.limit ?? 250),
    });
    return this.request(`/api/learning?${qs.toString()}`);
  }

  createLearning(payload: CreateLearningPayload): Promise<{ ok: boolean; item: LearningRule }> {
    return this.request("/api/learning", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  toggleLearning(id: number | string, activo: boolean): Promise<{ ok: boolean }> {
    return this.request(`/api/learning/${encodeURIComponent(String(id))}/toggle`, {
      method: "POST",
      body: JSON.stringify({ activo }),
    });
  }

  deleteLearning(id: number | string): Promise<{ ok: boolean }> {
    return this.request(`/api/learning/${encodeURIComponent(String(id))}`, {
      method: "DELETE",
    });
  }

  sendControl(action: ControlAction): Promise<{ ok: boolean; result?: unknown; status?: BotStatus }> {
    return this.request(`/api/control/${action}`, { method: "POST" });
  }

  getAlertSettings(): Promise<{ settings: AlertSettings }> {
    return this.request("/api/settings/alerts");
  }

  saveAlertSettings(payload: SaveAlertSettingsPayload): Promise<{ ok: boolean; settings: AlertSettings }> {
    return this.request("/api/settings/alerts", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  getBotSettings(): Promise<{ config: BotConfig }> {
    return this.request("/api/settings/bot");
  }

  saveBotSettings(payload: SaveBotSettingsPayload): Promise<{ ok: boolean; config: BotConfig }> {
    return this.request("/api/settings/bot", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  processWebPhoto(payload: ProcessWebPhotoPayload): Promise<ProcessWebPhotoResponse> {
    return this.request("/api/tools/process-photo", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  directAnalyzePhoto(payload: {
    zona: string;
    image_data_url: string;
    texto_mensaje?: string;
  }): Promise<DirectAnalyzeResponse> {
    return this.request("/api/tools/direct-analyze", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  directLookup(payload: { zona: string; serie: string; numero: string }): Promise<DirectLookupResponse> {
    return this.request("/api/tools/direct-lookup", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  directInsert(payload: DirectInsertPayload): Promise<DirectInsertResponse> {
    return this.request("/api/tools/direct-insert", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  getReportMetadata(): Promise<ReportMetadataResponse> {
    return this.request("/api/reports/meta");
  }

  runCustomReport(query: CustomReportQuery): Promise<CustomReportResponse> {
    return this.request("/api/reports/query", {
      method: "POST",
      body: JSON.stringify(query),
    });
  }

  async exportCustomReport(
    query: CustomReportQuery,
    format: ReportExportFormat
  ): Promise<{ blob: Blob; filename: string }> {
    const res = await fetch("/api/reports/export", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ format, query }),
    });
    if (res.status === 401) {
      this.onUnauthorized();
      throw new Error("Sesión expirada");
    }
    if (!res.ok) {
      const errData = (await res.json().catch(() => ({}))) as { error?: string };
      throw new Error(errData.error || `Error exportando reporte (${res.status})`);
    }
    const cd = res.headers.get("Content-Disposition") || "";
    const match = /filename="?([^";\r\n]+)"?/i.exec(cd);
    const filename = match ? match[1] : `reporte_anulados.${format}`;
    const blob = await res.blob();
    return { blob, filename };
  }
}

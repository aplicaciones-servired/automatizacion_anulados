import { WorkerClient } from "../types/DashboardTypes";

export class PythonWorkerRepository {
  private readonly worker: WorkerClient;

  constructor(worker: WorkerClient) {
    this.worker = worker;
  }

  getStats(): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "get_stats" });
  }

  getDailyReport(params: { date_from: string; date_to: string; zona: string }): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "get_daily_report", ...params });
  }

  getReportMetadata(): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "get_report_metadata" });
  }

  runCustomReport(query: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "run_custom_report", query });
  }

  exportCustomReport(format: string, query: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "export_custom_report", format, query });
  }

  listRecords(params: {
    estado: string;
    zona: string;
    search: string;
    limit: number;
    offset: number;
  }): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "list_records", ...params });
  }

  getRecord(recordId: number): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "get_record", record_id: recordId });
  }

  updateRecord(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "update_record", ...payload });
  }

  reprocessRecord(recordId: number, textoMensaje?: string): Promise<Record<string, any>> {
    const cmd: Record<string, unknown> = { cmd: "reprocess_record", record_id: recordId };
    if (textoMensaje !== undefined) cmd.texto_mensaje = textoMensaje;
    return this.worker.sendCommand(cmd);
  }

  manualAnnulRecord(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "manual_annul_record", ...payload });
  }

  resolveRecord(recordId: number, resolved: boolean, nota: string): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "resolve_record", record_id: recordId, resolved, nota });
  }

  listCatalog(params: { zona: string; search: string; limit: number }): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "list_catalog", ...params });
  }

  upsertCatalogPdv(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "upsert_catalog_pdv", ...payload });
  }

  deleteCatalogPdv(zona: string, codigoPdv: string): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "delete_catalog_pdv", zona, codigo_pdv: codigoPdv });
  }

  listLearning(params: { tipo: string; zona: string; limit: number }): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "list_learning", ...params });
  }

  addLearning(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "add_learning", ...payload });
  }

  toggleLearning(ruleId: number, activo: boolean): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "toggle_learning", rule_id: ruleId, activo });
  }

  deleteLearning(ruleId: number): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "delete_learning", rule_id: ruleId });
  }

  getAlertSettings(): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "get_alert_settings" });
  }

  saveAlertSettings(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "save_alert_settings", ...payload });
  }

  getBotSettings(): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "get_bot_settings" });
  }

  saveBotSettings(settings: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "save_bot_settings", settings });
  }

  processPhoto(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "process_photo", ...payload });
  }

  directAnalyzePhoto(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "direct_analyze_photo", ...payload });
  }

  directLookup(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "direct_lookup", ...payload });
  }

  directInsert(payload: Record<string, unknown>): Promise<Record<string, any>> {
    return this.worker.sendCommand({ cmd: "direct_insert", ...payload });
  }
}

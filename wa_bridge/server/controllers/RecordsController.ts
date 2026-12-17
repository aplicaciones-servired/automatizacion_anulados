import { Request, Response } from "express";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { ConfigSanitizer } from "../services/ConfigSanitizer";
import { PhotoStorageService } from "../services/PhotoStorageService";
import { SseHubService } from "../services/SseHubService";
import { BotActions } from "../types/DashboardTypes";
import { BaseController } from "./BaseController";

const EDITABLE_FIELDS = [
  "zona",
  "serie",
  "numero",
  "motivo",
  "nota",
  "observaciones",
  "valor",
  "estado",
  "codigo_generado",
  "detalle",
  "texto_mensaje",
  "remitente",
] as const;

export class RecordsController extends BaseController {
  private readonly workerRepo: PythonWorkerRepository;
  private readonly photoService: PhotoStorageService;
  private readonly sseHub: SseHubService;
  private readonly actions?: BotActions;

  constructor(options: {
    workerRepo: PythonWorkerRepository;
    photoService: PhotoStorageService;
    sseHub: SseHubService;
    actions?: BotActions;
  }) {
    super();
    this.workerRepo = options.workerRepo;
    this.photoService = options.photoService;
    this.sseHub = options.sseHub;
    this.actions = options.actions;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.get("/records", this.handle(this.list.bind(this)));
    this.router.get("/records/export.csv", this.handle(this.exportCsv.bind(this)));
    this.router.post("/records/:id/reprocess", this.handle(this.reprocess.bind(this)));
    this.router.post("/records/:id/manual-annul", this.handle(this.manualAnnul.bind(this)));
    this.router.post("/records/:id/resolve", this.handle(this.resolve.bind(this)));
    this.router.put("/records/:id", this.handle(this.update.bind(this)));
    this.router.patch("/records/:id", this.handle(this.update.bind(this)));
    this.router.get("/records/:id", this.handle(this.getById.bind(this)));
    this.router.get("/photo/:name", this.handle(this.getPhoto.bind(this)));
  }

  private async list(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.listRecords({
      estado: String(req.query.estado || ""),
      zona: String(req.query.zona || ""),
      search: String(req.query.search || ""),
      limit: Number(req.query.limit || 50),
      offset: Number(req.query.offset || 0),
    });
    res.json({ total: resp.total || 0, items: resp.items || [] });
  }

  private async exportCsv(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.listRecords({
      estado: String(req.query.estado || ""),
      zona: String(req.query.zona || ""),
      search: String(req.query.search || ""),
      limit: 2000,
      offset: 0,
    });
    const cols = [
      "id",
      "created_at",
      "grupo",
      "zona",
      "remitente",
      "serie",
      "numero",
      "motivo",
      "nota",
      "observaciones",
      "valor",
      "estado",
      "codigo_generado",
      "detalle",
      "resuelto_at",
      "resuelto_nota",
      "foto_name",
    ];
    const lines = [cols.join(",")];
    for (const item of resp.items || []) {
      lines.push(cols.map((col) => ConfigSanitizer.csvEscape(item[col])).join(","));
    }
    const csvContent = `\uFEFF${lines.join("\r\n")}\r\n`;
    res.setHeader("Content-Type", "text/csv; charset=utf-8");
    res.setHeader("Content-Disposition", 'attachment; filename="anulados_registros.csv"');
    res.setHeader("Cache-Control", "no-store");
    res.send(csvContent);
  }

  private async getById(req: Request, res: Response): Promise<void> {
    const idStr = String(req.params.id || "");
    if (!/^\d+$/.test(idStr)) {
      res.status(400).json({ error: "ID de registro inválido." });
      return;
    }
    const resp = await this.workerRepo.getRecord(Number(idStr));
    if (!resp.record) {
      res.status(404).json({ error: "Registro no encontrado." });
      return;
    }
    res.json(resp.record);
  }

  private async reprocess(req: Request, res: Response): Promise<void> {
    const recordId = Number(req.params.id);
    const body = req.body || {};
    const texto = body.texto_mensaje !== undefined && body.texto_mensaje !== null ? String(body.texto_mensaje) : undefined;
    const resp = await this.workerRepo.reprocessRecord(recordId, texto);
    let waReply: unknown = null;
    if (body.send_wa_reply !== false && resp.reply_text && this.actions?.sendGroupReply) {
      waReply = await this.actions.sendGroupReply({
        grupo: resp.grupo || "",
        zona: resp.zona || "",
        replyText: resp.reply_text,
        originalWaMessageId: resp.original_wa_message_id || "",
      });
    }
    this.sseHub.broadcast("record_processed", {
      record_id: recordId,
      grupo: resp.grupo || "",
      outcomes: resp.outcomes || [],
    });
    res.json({ ok: true, ...resp, wa_reply: waReply });
  }

  private async manualAnnul(req: Request, res: Response): Promise<void> {
    const recordId = Number(req.params.id);
    const body = req.body || {};
    const resp = await this.workerRepo.manualAnnulRecord({
      record_id: recordId,
      serie: body.serie || "",
      numero: body.numero || "",
      motivo: body.motivo || "",
      nota: body.nota || "",
      observaciones: body.observaciones || "",
      valor_foto: body.valor_foto ?? null,
    });
    let waReply: unknown = null;
    if (body.send_wa_reply !== false && resp.reply_text && this.actions?.sendGroupReply) {
      waReply = await this.actions.sendGroupReply({
        grupo: resp.grupo || "",
        zona: resp.zona || "",
        replyText: resp.reply_text,
        originalWaMessageId: resp.original_wa_message_id || "",
      });
    }
    this.sseHub.broadcast("record_processed", {
      record_id: recordId,
      grupo: resp.grupo || "",
      outcomes: resp.outcome ? [resp.outcome] : [],
    });
    res.json({ ok: true, ...resp, wa_reply: waReply });
  }

  private async resolve(req: Request, res: Response): Promise<void> {
    const recordId = Number(req.params.id);
    const body = req.body || {};
    const resp = await this.workerRepo.resolveRecord(recordId, body.resolved !== false, String(body.nota || ""));
    if (!resp.ok) {
      res.status(404).json({ error: "Registro no encontrado." });
      return;
    }
    this.sseHub.broadcast("record_processed", { record_id: recordId });
    res.json({ ok: true, record: resp.record || null });
  }

  private async update(req: Request, res: Response): Promise<void> {
    const recordId = Number(req.params.id);
    const body = req.body || {};
    const payload: Record<string, unknown> = {
      record_id: recordId,
      sync_db: Boolean(body.sync_db),
    };
    for (const field of EDITABLE_FIELDS) {
      if (Object.prototype.hasOwnProperty.call(body, field) && body[field] !== undefined) {
        payload[field] = body[field];
      }
    }
    const resp = await this.workerRepo.updateRecord(payload);
    this.sseHub.broadcast("record_processed", { record_id: recordId });
    res.json({
      ok: true,
      record: resp.record || null,
      db_synced: Boolean(resp.db_synced),
      db_message: resp.db_message || "",
    });
  }

  private getPhoto(req: Request, res: Response): void {
    const resolved = this.photoService.resolveExistingPhoto(String(req.params.name || ""));
    if (!resolved) {
      res.status(404).json({ error: "Imagen no encontrada." });
      return;
    }
    res.setHeader("Content-Type", resolved.mimeType);
    res.setHeader("Cache-Control", "private, max-age=3600");
    res.sendFile(resolved.fullPath);
  }
}

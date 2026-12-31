import fs from "fs";
import { Request, Response } from "express";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { PhotoStorageService } from "../services/PhotoStorageService";
import { SseHubService } from "../services/SseHubService";
import { BaseController } from "./BaseController";

export class ToolsController extends BaseController {
  private readonly workerRepo: PythonWorkerRepository;
  private readonly photoService: PhotoStorageService;
  private readonly sseHub: SseHubService;

  constructor(options: {
    workerRepo: PythonWorkerRepository;
    photoService: PhotoStorageService;
    sseHub: SseHubService;
  }) {
    super();
    this.workerRepo = options.workerRepo;
    this.photoService = options.photoService;
    this.sseHub = options.sseHub;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.post("/tools/process-photo", this.handle(this.processPhoto.bind(this)));
    this.router.post("/tools/direct-analyze", this.handle(this.directAnalyze.bind(this)));
    this.router.post("/tools/direct-lookup", this.handle(this.directLookup.bind(this)));
    this.router.post("/tools/direct-insert", this.handle(this.directInsert.bind(this)));
  }

  private static isValidZona(zona: string): boolean {
    return zona === "39628" || zona === "39627";
  }

  private async processPhoto(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const zona = String(body.zona || "").trim();
    if (!ToolsController.isValidZona(zona)) {
      res.status(400).json({ error: "Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED)." });
      return;
    }
    const simulate = Boolean(body.simulate);
    const { fileName, fullPath, uniqueId } = this.photoService.saveTempOrPersistent("web", body.image_data_url);

    let resp: Record<string, any>;
    try {
      resp = await this.workerRepo.processPhoto({
        zona,
        grupo: simulate ? "PRUEBA WEB" : "PANEL WEB",
        remitente: "Panel Web",
        texto_mensaje: String(body.texto_mensaje || ""),
        foto_path: fullPath,
        wa_message_id: simulate ? null : `web:${uniqueId}`,
        persist: !simulate,
        dry_run_override: simulate ? true : null,
      });
    } finally {
      if (simulate && fs.existsSync(fullPath)) {
        fs.unlinkSync(fullPath);
      }
    }

    if (!simulate) {
      this.sseHub.broadcast("record_processed", {
        grupo: "PANEL WEB",
        zona,
        outcomes: resp.outcomes || [],
      });
    }

    res.json({
      ok: true,
      simulate,
      foto_name: simulate ? "" : fileName,
      reply_text: resp.reply_text || "",
      outcomes: resp.outcomes || [],
    });
  }

  private async directAnalyze(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const zona = String(body.zona || "").trim();
    if (!ToolsController.isValidZona(zona)) {
      res.status(400).json({ error: "Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED)." });
      return;
    }
    const { fileName, fullPath } = this.photoService.saveTempOrPersistent("direct", body.image_data_url);
    const resp = await this.workerRepo.directAnalyzePhoto({
      zona,
      foto_path: fullPath,
      texto_mensaje: String(body.texto_mensaje || ""),
    });
    res.json({
      ok: true,
      foto_name: fileName,
      es_anulacion: Boolean(resp.es_anulacion),
      explicacion: resp.explicacion || "",
      motor: resp.motor || "",
      suggested_zona: resp.suggested_zona || zona,
      extracted: resp.extracted || null,
      candidates: resp.candidates || [],
      lookup: resp.lookup || null,
      lookup_error: resp.lookup_error || "",
      suggested_observaciones: resp.suggested_observaciones || "",
    });
  }

  private async directLookup(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const zona = String(body.zona || "").trim();
    const serie = String(body.serie || "").trim();
    const numero = String(body.numero || "").trim();
    if (!ToolsController.isValidZona(zona)) {
      res.status(400).json({ error: "Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED)." });
      return;
    }
    if (!serie || !numero) {
      res.status(400).json({ error: "Ingresa serie y número para consultar Oracle." });
      return;
    }
    const resp = await this.workerRepo.directLookup({ zona, serie, numero });
    res.json({
      ok: true,
      lookup: resp.lookup || null,
      pdv_label: resp.pdv_label || "",
    });
  }

  private async directInsert(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const zona = String(body.zona || "").trim();
    if (!ToolsController.isValidZona(zona)) {
      res.status(400).json({ error: "Zona inválida. Seleccione 39628 (SERVIRED) o 39627 (MULTIRED)." });
      return;
    }
    const serie = String(body.serie || "").trim();
    const numero = String(body.numero || "").trim();
    const motivo = String(body.motivo || "").trim();
    const nota = String(body.nota || "").trim();
    if (!serie || !numero || !motivo || !nota) {
      res.status(400).json({ error: "Se requieren serie, número, motivo y causal para insertar en BD." });
      return;
    }

    let finalFotoName = "";
    let savedPath = "";
    const rawFotoName = String(body.foto_name || "").trim();
    if (rawFotoName) {
      const existing = this.photoService.resolveExistingPhoto(rawFotoName);
      if (!existing) {
        res.status(400).json({ error: "Foto referenciada no encontrada o nombre inválido." });
        return;
      }
      finalFotoName = rawFotoName;
      savedPath = existing.fullPath;
    } else if (body.image_data_url) {
      const saved = this.photoService.saveTempOrPersistent("direct", body.image_data_url);
      finalFotoName = saved.fileName;
      savedPath = saved.fullPath;
    }

    const resp = await this.workerRepo.directInsert({
      zona,
      serie,
      numero,
      motivo,
      nota,
      observaciones: String(body.observaciones || ""),
      texto_mensaje: String(body.texto_mensaje || ""),
      foto_path: savedPath,
      remitente: String(body.remitente || "Panel Web (Directo)"),
      fecha_insercion: String(body.fecha_insercion || "").trim(),
      hora_insercion: String(body.hora_insercion || "").trim(),
    });

    this.sseHub.broadcast("record_processed", {
      grupo: "INSERCION DIRECTA WEB",
      zona,
      outcomes: resp.outcome ? [resp.outcome] : [],
    });

    res.json({
      ok: true,
      foto_name: finalFotoName,
      outcome: resp.outcome || null,
    });
  }
}

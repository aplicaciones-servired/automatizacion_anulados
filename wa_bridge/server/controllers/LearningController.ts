import { Request, Response } from "express";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { BaseController } from "./BaseController";

export class LearningController extends BaseController {
  private readonly workerRepo: PythonWorkerRepository;

  constructor(workerRepo: PythonWorkerRepository) {
    super();
    this.workerRepo = workerRepo;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.get("/learning", this.handle(this.list.bind(this)));
    this.router.post("/learning", this.handle(this.create.bind(this)));
    this.router.post("/learning/:id/toggle", this.handle(this.toggle.bind(this)));
    this.router.delete("/learning/:id", this.handle(this.remove.bind(this)));
  }

  private async list(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.listLearning({
      tipo: String(req.query.tipo || ""),
      zona: String(req.query.zona || ""),
      limit: Number(req.query.limit || 300),
    });
    res.json({ summary: resp.summary || {}, items: resp.items || [] });
  }

  private async create(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const resp = await this.workerRepo.addLearning({
      tipo: body.tipo || "",
      origen: "manual",
      zona: body.zona || "",
      patron: body.patron || "",
      valor_objetivo: body.valor_objetivo || "",
      etiqueta: body.etiqueta || "",
      solicitud_id: body.solicitud_id ?? null,
    });
    res.json({ ok: true, item: resp.item || null });
  }

  private async toggle(req: Request, res: Response): Promise<void> {
    const ruleId = Number(req.params.id);
    const resp = await this.workerRepo.toggleLearning(ruleId, Boolean(req.body?.activo));
    if (!resp.ok) {
      res.status(404).json({ error: "Regla no encontrada." });
      return;
    }
    res.json({ ok: true });
  }

  private async remove(req: Request, res: Response): Promise<void> {
    const ruleId = Number(req.params.id);
    const resp = await this.workerRepo.deleteLearning(ruleId);
    if (!resp.ok) {
      res.status(404).json({ error: "Regla no encontrada." });
      return;
    }
    res.json({ ok: true });
  }
}

import { Request, Response } from "express";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { BaseController } from "./BaseController";

export class CatalogController extends BaseController {
  private readonly workerRepo: PythonWorkerRepository;

  constructor(workerRepo: PythonWorkerRepository) {
    super();
    this.workerRepo = workerRepo;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.get("/catalog", this.handle(this.list.bind(this)));
    this.router.post("/catalog", this.handle(this.upsert.bind(this)));
    this.router.delete("/catalog", this.handle(this.remove.bind(this)));
  }

  private async list(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.listCatalog({
      zona: String(req.query.zona || ""),
      search: String(req.query.search || ""),
      limit: Number(req.query.limit || 300),
    });
    res.json({ total: resp.total || 0, items: resp.items || [] });
  }

  private async upsert(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const resp = await this.workerRepo.upsertCatalogPdv({
      zona: body.zona || "",
      codigo_pdv: body.codigo_pdv || "",
      nombre_pdv: body.nombre_pdv || "",
      subzona: body.subzona || "",
      direccion: body.direccion || "",
    });
    res.json({ ok: true, item: resp.item || null });
  }

  private async remove(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.deleteCatalogPdv(
      String(req.query.zona || ""),
      String(req.query.codigo_pdv || "")
    );
    if (!resp.ok) {
      res.status(404).json({ error: "Punto de venta no encontrado." });
      return;
    }
    res.json({ ok: true });
  }
}

import { Request, Response } from "express";
import { MysqlAnuladosRepository } from "../repositories/MysqlAnuladosRepository";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { ConfigSanitizer } from "../services/ConfigSanitizer";
import { BaseController } from "./BaseController";

export class ReportsController extends BaseController {
  private readonly workerRepo: PythonWorkerRepository;
  private readonly mysqlRepo: MysqlAnuladosRepository;

  constructor(workerRepo: PythonWorkerRepository, mysqlRepo: MysqlAnuladosRepository) {
    super();
    this.workerRepo = workerRepo;
    this.mysqlRepo = mysqlRepo;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.get("/reports/daily", this.handle(this.daily.bind(this)));
    this.router.get("/reports/daily.csv", this.handle(this.dailyCsv.bind(this)));
    this.router.get("/reports/meta", this.handle(this.meta.bind(this)));
    this.router.post("/reports/query", this.handle(this.query.bind(this)));
    this.router.post("/reports/export", this.handle(this.exportCustom.bind(this)));
    this.router.get("/reports/mysql-health", this.handle(this.mysqlHealth.bind(this)));
  }

  private async daily(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.getDailyReport({
      date_from: String(req.query.from || ""),
      date_to: String(req.query.to || ""),
      zona: String(req.query.zona || ""),
    });
    res.json(resp.report || {});
  }

  private async dailyCsv(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.getDailyReport({
      date_from: String(req.query.from || ""),
      date_to: String(req.query.to || ""),
      zona: String(req.query.zona || ""),
    });
    const report = resp.report || {};
    const cols = [
      "day",
      "total",
      "anulados",
      "valor_anulado",
      "servired_anulados",
      "servired_valor",
      "multired_anulados",
      "multired_valor",
      "revision",
      "rechazados",
      "errores",
      "duplicados",
    ];
    const lines = [cols.join(",")];
    for (const item of report.days || []) {
      lines.push(cols.map((col) => ConfigSanitizer.csvEscape(item[col])).join(","));
    }
    const csvContent = `\uFEFF${lines.join("\r\n")}\r\n`;
    const fileLabel =
      report.date_from && report.date_to ? `${report.date_from}_a_${report.date_to}` : "resumen_diario";
    res.setHeader("Content-Type", "text/csv; charset=utf-8");
    res.setHeader("Content-Disposition", `attachment; filename="resumen_anulados_${fileLabel}.csv"`);
    res.setHeader("Cache-Control", "no-store");
    res.send(csvContent);
  }

  private async meta(_req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.getReportMetadata();
    res.json(resp.metadata || {});
  }

  private async query(req: Request, res: Response): Promise<void> {
    const body = req.body && typeof req.body === "object" ? req.body : {};
    const resp = await this.workerRepo.runCustomReport(body);
    res.json(resp.report || {});
  }

  private async exportCustom(req: Request, res: Response): Promise<void> {
    const body = req.body && typeof req.body === "object" ? req.body : {};
    const format = String(body.format || "csv").toLowerCase();
    const query = body.query && typeof body.query === "object" ? body.query : body;
    const resp = await this.workerRepo.exportCustomReport(format, query);
    const buffer = Buffer.from(String(resp.data_base64 || ""), "base64");
    const safeFilename = String(resp.filename || `reporte.${format}`).replace(/["\r\n]/g, "");
    res.setHeader("Content-Type", String(resp.content_type || "application/octet-stream"));
    res.setHeader("Content-Disposition", `attachment; filename="${safeFilename}"`);
    res.setHeader("Cache-Control", "no-store");
    res.send(buffer);
  }

  private async mysqlHealth(_req: Request, res: Response): Promise<void> {
    const summary = await this.mysqlRepo.healthSummary();
    res.json(summary);
  }
}

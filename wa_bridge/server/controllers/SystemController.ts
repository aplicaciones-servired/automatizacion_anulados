import { Request, Response } from "express";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { SseHubService } from "../services/SseHubService";
import { BotActions, BotState } from "../types/DashboardTypes";
import { BaseController } from "./BaseController";

export class SystemController extends BaseController {
  private readonly workerRepo: PythonWorkerRepository;
  private readonly sseHub: SseHubService;
  private readonly getBotState?: () => BotState;
  private readonly actions?: BotActions;
  private readonly startedAtMs: number;
  private readonly buildStatusPayload: () => Record<string, unknown>;

  constructor(options: {
    workerRepo: PythonWorkerRepository;
    sseHub: SseHubService;
    getBotState?: () => BotState;
    actions?: BotActions;
    startedAtMs: number;
    buildStatusPayload: () => Record<string, unknown>;
    registerPublicHealthOnly?: boolean;
  }) {
    super();
    this.workerRepo = options.workerRepo;
    this.sseHub = options.sseHub;
    this.getBotState = options.getBotState;
    this.actions = options.actions;
    this.startedAtMs = options.startedAtMs;
    this.buildStatusPayload = options.buildStatusPayload;
    if (!options.registerPublicHealthOnly) {
      this.registerProtectedRoutes();
    }
  }

  registerPublicRoutes(router = this.router): void {
    router.get("/health", this.handle(this.health.bind(this)));
  }

  private registerProtectedRoutes(): void {
    this.router.get("/status", this.handle(this.status.bind(this)));
    this.router.get("/events", this.handle(this.events.bind(this)));
    this.router.get("/logs", this.handle(this.logs.bind(this)));
    this.router.get("/stats", this.handle(this.stats.bind(this)));
    this.router.post("/control/:action", this.handle(this.control.bind(this)));
  }

  private health(_req: Request, res: Response): void {
    const state = this.getBotState ? this.getBotState() : {};
    res.json({
      ok: true,
      status: state.status || "starting",
      uptime_sec: Math.floor((Date.now() - this.startedAtMs) / 1000),
    });
  }

  private status(_req: Request, res: Response): void {
    res.json(this.buildStatusPayload());
  }

  private events(_req: Request, res: Response): void {
    res.writeHead(200, {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    });
    if (typeof (res as Response & { flushHeaders?: () => void }).flushHeaders === "function") {
      (res as Response & { flushHeaders: () => void }).flushHeaders();
    }
    this.sseHub.addClient(res, this.buildStatusPayload());
  }

  private logs(_req: Request, res: Response): void {
    res.json({ items: this.sseHub.getRecentLogs() });
  }

  private async stats(_req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.getStats();
    res.json(resp.stats || {});
  }

  private async control(req: Request, res: Response): Promise<void> {
    const actionName = String(req.params.action || "");
    const fn = this.actions && this.actions[actionName];
    if (typeof fn !== "function") {
      res.status(404).json({ error: `Acción desconocida: ${actionName}` });
      return;
    }
    const result = await fn();
    const status = this.buildStatusPayload();
    this.sseHub.broadcast("status", status);
    res.json({ ok: true, result: result || null, status });
  }
}

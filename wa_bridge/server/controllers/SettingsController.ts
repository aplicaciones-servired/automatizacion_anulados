import { Request, Response } from "express";
import { PythonWorkerRepository } from "../repositories/PythonWorkerRepository";
import { ConfigSanitizer } from "../services/ConfigSanitizer";
import { SseHubService } from "../services/SseHubService";
import { BotActions, DashboardConfig } from "../types/DashboardTypes";
import { BaseController } from "./BaseController";

export class SettingsController extends BaseController {
  private readonly config: DashboardConfig;
  private readonly workerRepo: PythonWorkerRepository;
  private readonly sseHub: SseHubService;
  private readonly actions?: BotActions;
  private readonly buildStatusPayload: () => Record<string, unknown>;

  constructor(options: {
    config: DashboardConfig;
    workerRepo: PythonWorkerRepository;
    sseHub: SseHubService;
    actions?: BotActions;
    buildStatusPayload: () => Record<string, unknown>;
  }) {
    super();
    this.config = options.config;
    this.workerRepo = options.workerRepo;
    this.sseHub = options.sseHub;
    this.actions = options.actions;
    this.buildStatusPayload = options.buildStatusPayload;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.get("/settings/alerts", this.handle(this.getAlerts.bind(this)));
    this.router.post("/settings/alerts", this.handle(this.saveAlerts.bind(this)));
    this.router.get("/settings/bot", this.handle(this.getBot.bind(this)));
    this.router.post("/settings/bot", this.handle(this.saveBot.bind(this)));
  }

  private async getAlerts(_req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.getAlertSettings();
    res.json({ settings: resp.settings || {} });
  }

  private async saveAlerts(req: Request, res: Response): Promise<void> {
    const body = req.body || {};
    const resp = await this.workerRepo.saveAlertSettings({
      primary: body.primary || "",
      offhours_39628: body.offhours_39628 || "",
      offhours_39627: body.offhours_39627 || "",
    });
    if (resp.settings) {
      this.config.wa_alert_phone = resp.settings.primary || "";
      this.config.wa_alert_phone_offhours_39628 = resp.settings.offhours_39628 || "";
      this.config.wa_alert_phone_offhours_39627 = resp.settings.offhours_39627 || "";
      this.sseHub.broadcast("status", this.buildStatusPayload());
    }
    res.json({ ok: true, settings: resp.settings || {} });
  }

  private async getBot(_req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.getBotSettings();
    res.json({ config: ConfigSanitizer.sanitize(resp.config || this.config) });
  }

  private async saveBot(req: Request, res: Response): Promise<void> {
    const resp = await this.workerRepo.saveBotSettings(req.body || {});
    if (resp.config) {
      if (this.actions?.applyRuntimeConfig) {
        await this.actions.applyRuntimeConfig(resp.config);
      } else {
        Object.assign(this.config, resp.config);
      }
      this.sseHub.broadcast("status", this.buildStatusPayload());
    }
    res.json({ ok: true, config: ConfigSanitizer.sanitize(resp.config || this.config) });
  }
}

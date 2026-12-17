import cookieParser from "cookie-parser";
import express, { Express, NextFunction, Request, Response, Router } from "express";
import fs from "fs";
import http from "http";
import path from "path";
import { DatabaseManager } from "./config/DatabaseManager";
import { AuthController } from "./controllers/AuthController";
import { CatalogController } from "./controllers/CatalogController";
import { LearningController } from "./controllers/LearningController";
import { RecordsController } from "./controllers/RecordsController";
import { ReportsController } from "./controllers/ReportsController";
import { SettingsController } from "./controllers/SettingsController";
import { SystemController } from "./controllers/SystemController";
import { ToolsController } from "./controllers/ToolsController";
import { MysqlAnuladosRepository } from "./repositories/MysqlAnuladosRepository";
import { PythonWorkerRepository } from "./repositories/PythonWorkerRepository";
import { AuthService } from "./services/AuthService";
import { ConfigSanitizer } from "./services/ConfigSanitizer";
import { PhotoStorageService } from "./services/PhotoStorageService";
import { QrCodeService } from "./services/QrCodeService";
import { SseHubService } from "./services/SseHubService";
import { DashboardServerOptions, LogEntry, StartResult } from "./types/DashboardTypes";

const WEB_DIST_DIR = path.resolve(__dirname, "..", "web_dist");

export class DashboardServer {
  private readonly options: DashboardServerOptions;
  private readonly app: Express;
  private readonly server: http.Server;
  private readonly startedAtMs = Date.now();

  private readonly dbManager: DatabaseManager;
  private readonly mysqlRepo: MysqlAnuladosRepository;
  private readonly workerRepo: PythonWorkerRepository;
  private readonly authService: AuthService;
  private readonly qrService = new QrCodeService();
  private readonly sseHub = new SseHubService();
  private readonly photoService: PhotoStorageService;

  constructor(options: DashboardServerOptions) {
    this.options = options;
    this.dbManager = new DatabaseManager();
    this.mysqlRepo = new MysqlAnuladosRepository(this.dbManager);
    this.workerRepo = new PythonWorkerRepository(options.worker);
    this.authService = new AuthService(options.config);
    this.photoService = new PhotoStorageService(() => this.options.config.fotos_dir);

    this.app = express();
    this.server = http.createServer(this.app);

    this.sseHub.startHeartbeat();
    this.configureMiddlewares();
    this.configureRoutes();
    this.configureErrorHandler();
  }

  private configureMiddlewares(): void {
    this.app.disable("x-powered-by");
    this.app.use(express.json({ limit: "20mb" }));
    this.app.use(cookieParser());
    this.app.use("/api", (_req: Request, res: Response, next: NextFunction) => {
      res.setHeader("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0");
      res.setHeader("Pragma", "no-cache");
      next();
    });
  }

  private configureRoutes(): void {
    const publicApiRouter = Router();
    const publicSystem = new SystemController({
      workerRepo: this.workerRepo,
      sseHub: this.sseHub,
      getBotState: this.options.getBotState,
      actions: this.options.actions,
      startedAtMs: this.startedAtMs,
      buildStatusPayload: () => this.buildStatusPayload(),
      registerPublicHealthOnly: true,
    });
    publicSystem.registerPublicRoutes(publicApiRouter);

    const authController = new AuthController(this.authService);
    this.app.use("/api", publicApiRouter);
    this.app.use("/api", authController.router);

    const protectedApiRouter = Router();
    protectedApiRouter.use(this.authService.requireAuth());

    const systemController = new SystemController({
      workerRepo: this.workerRepo,
      sseHub: this.sseHub,
      getBotState: this.options.getBotState,
      actions: this.options.actions,
      startedAtMs: this.startedAtMs,
      buildStatusPayload: () => this.buildStatusPayload(),
    });
    const recordsController = new RecordsController({
      workerRepo: this.workerRepo,
      photoService: this.photoService,
      sseHub: this.sseHub,
      actions: this.options.actions,
    });
    const reportsController = new ReportsController(this.workerRepo, this.mysqlRepo);
    const toolsController = new ToolsController({
      workerRepo: this.workerRepo,
      photoService: this.photoService,
      sseHub: this.sseHub,
    });
    const catalogController = new CatalogController(this.workerRepo);
    const learningController = new LearningController(this.workerRepo);
    const settingsController = new SettingsController({
      config: this.options.config,
      workerRepo: this.workerRepo,
      sseHub: this.sseHub,
      actions: this.options.actions,
      buildStatusPayload: () => this.buildStatusPayload(),
    });

    protectedApiRouter.use(systemController.router);
    protectedApiRouter.use(recordsController.router);
    protectedApiRouter.use(reportsController.router);
    protectedApiRouter.use(toolsController.router);
    protectedApiRouter.use(catalogController.router);
    protectedApiRouter.use(learningController.router);
    protectedApiRouter.use(settingsController.router);
    protectedApiRouter.use((_req: Request, res: Response) => {
      res.status(404).json({ error: "Ruta no encontrada." });
    });

    this.app.use("/api", protectedApiRouter);

    if (fs.existsSync(WEB_DIST_DIR)) {
      this.app.use(
        express.static(WEB_DIST_DIR, {
          index: "index.html",
          setHeaders: (res, filePath) => {
            if (filePath.endsWith(".html")) {
              res.setHeader("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0");
            }
          },
        })
      );
      this.app.get("*", (_req: Request, res: Response) => {
        const indexPath = path.join(WEB_DIST_DIR, "index.html");
        if (!fs.existsSync(indexPath)) {
          res.status(404).send("Interfaz web no compilada.");
          return;
        }
        res.setHeader("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0");
        res.sendFile(indexPath);
      });
    } else {
      this.app.get("/", (_req: Request, res: Response) => {
        res.status(404).send("Interfaz web no encontrada. Ejecuta `npm run build:web`.");
      });
    }
  }

  private configureErrorHandler(): void {
    this.app.use((err: Error, req: Request, res: Response, _next: NextFunction) => {
      this.pushLog("ERROR", "dashboard", `Error en ${req.method} ${req.path}: ${err.message}`);
      if (!res.headersSent) {
        const statusCode = (err as Error & { status?: number }).status || 500;
        res.status(statusCode).json({ error: err.message || "Error interno del servidor." });
      }
    });
  }

  buildStatusPayload(): Record<string, unknown> {
    const state = this.options.getBotState ? this.options.getBotState() : {};
    return {
      status: state.status || "starting",
      qr_svg: this.qrService.getSvg(state.qr_raw || ""),
      qr_updated_at: state.qr_updated_at || null,
      paused: Boolean(state.paused),
      queue_length: Number(state.queue_length || 0),
      current_item: state.current_item || null,
      monitored_groups: Array.isArray(state.monitored_groups) ? state.monitored_groups : [],
      last_error: state.last_error || "",
      started_at: new Date(this.startedAtMs).toISOString(),
      uptime_sec: Math.floor((Date.now() - this.startedAtMs) / 1000),
      config: ConfigSanitizer.sanitize(this.options.config),
    };
  }

  pushLog(level: string, source: string, message: string): LogEntry {
    return this.sseHub.pushLog(level, source, message);
  }

  broadcast(eventName: string, data: unknown): void {
    this.sseHub.broadcast(eventName, data);
  }

  notifyStatus(): void {
    this.sseHub.broadcast("status", this.buildStatusPayload());
  }

  notifyRecordProcessed(payload?: unknown): void {
    this.sseHub.broadcast("record_processed", payload || {});
  }

  getHttpServer(): http.Server {
    return this.server;
  }

  getMysqlRepository(): MysqlAnuladosRepository {
    return this.mysqlRepo;
  }

  start(host: string, port: number): Promise<StartResult> {
    return new Promise((resolve, reject) => {
      this.server.once("error", reject);
      this.server.listen(Number(port), host || "0.0.0.0", () => {
        this.server.removeListener("error", reject);
        const addr = this.server.address();
        const boundPort = typeof addr === "object" && addr ? addr.port : Number(port);
        resolve({
          port: boundPort,
          urls: QrCodeService.getAccessUrls(host || "0.0.0.0", boundPort),
        });
      });
    });
  }

  async close(): Promise<void> {
    this.sseHub.closeAll();
    await this.dbManager.close();
    await new Promise<void>((resolve) => {
      this.server.close(() => resolve());
    });
  }
}

import { DashboardServer } from "./DashboardServer";
import { QrCodeService } from "./services/QrCodeService";
import { DashboardServerOptions } from "./types/DashboardTypes";

export { DatabaseManager } from "./config/DatabaseManager";
export { AnuladoJamundiModel, AnuladoYumboModel, getModelForZona, initAnuladoMysqlModels } from "./models/AnuladoMysqlModel";
export { MysqlAnuladosRepository } from "./repositories/MysqlAnuladosRepository";
export { DashboardServer };

export function createDashboardServer(options: DashboardServerOptions) {
  const instance = new DashboardServer(options);
  return {
    server: instance.getHttpServer(),
    start: (host: string, port: number) => instance.start(host, port),
    close: () => instance.close(),
    pushLog: (level: string, source: string, message: string) => instance.pushLog(level, source, message),
    broadcast: (eventName: string, data: unknown) => instance.broadcast(eventName, data),
    notifyStatus: () => instance.notifyStatus(),
    notifyRecordProcessed: (payload?: unknown) => instance.notifyRecordProcessed(payload),
    buildStatusPayload: () => instance.buildStatusPayload(),
    getMysqlRepository: () => instance.getMysqlRepository(),
  };
}

export const generateQrSvg = QrCodeService.generateQrSvg;
export const getAccessUrls = QrCodeService.getAccessUrls;

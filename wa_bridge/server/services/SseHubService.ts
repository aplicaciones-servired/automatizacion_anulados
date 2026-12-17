import { Response } from "express";
import { LogEntry } from "../types/DashboardTypes";

const MAX_LOGS = 300;

export class SseHubService {
  private readonly logs: LogEntry[] = [];
  private readonly clients = new Set<Response>();
  private nextLogId = 1;
  private heartbeatTimer: NodeJS.Timeout | null = null;

  startHeartbeat(): void {
    if (this.heartbeatTimer) return;
    this.heartbeatTimer = setInterval(() => {
      for (const clientRes of this.clients) {
        try {
          clientRes.write(": ping\n\n");
        } catch {
          this.clients.delete(clientRes);
        }
      }
    }, 20000);
    if (typeof this.heartbeatTimer.unref === "function") {
      this.heartbeatTimer.unref();
    }
  }

  addClient(res: Response, initialStatusPayload: Record<string, unknown>): void {
    this.clients.add(res);
    res.write(`event: status\ndata: ${JSON.stringify(initialStatusPayload)}\n\n`);
    res.on("close", () => {
      this.clients.delete(res);
    });
  }

  broadcast(eventName: string, data: unknown): void {
    if (this.clients.size === 0) return;
    const payload = `event: ${eventName}\ndata: ${JSON.stringify(data)}\n\n`;
    for (const clientRes of this.clients) {
      try {
        clientRes.write(payload);
      } catch {
        this.clients.delete(clientRes);
      }
    }
  }

  pushLog(level: string, source: string, message: string): LogEntry {
    const entry: LogEntry = {
      id: this.nextLogId++,
      ts: new Date().toISOString(),
      level: String(level || "INFO").toUpperCase(),
      source: String(source || "wa_bridge"),
      message: String(message || ""),
    };
    this.logs.push(entry);
    if (this.logs.length > MAX_LOGS) {
      this.logs.shift();
    }
    this.broadcast("log", entry);
    return entry;
  }

  getRecentLogs(): LogEntry[] {
    return this.logs.slice(-MAX_LOGS);
  }

  closeAll(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
    for (const clientRes of this.clients) {
      try {
        clientRes.end();
      } catch {
        // ignore closed sockets
      }
    }
    this.clients.clear();
  }
}

import type { BotStatus, LogItem } from "../types/api.js";

export interface SseHandlers {
  onOpen: () => void;
  onError: () => void;
  onStatus: (status: BotStatus) => void;
  onLog: (log: LogItem) => void;
  onRecordProcessed: () => void;
}

export class SseClient {
  private source: EventSource | null = null;

  connect(handlers: SseHandlers): void {
    this.disconnect();
    const es = new EventSource("/api/events");
    this.source = es;

    es.onopen = () => handlers.onOpen();
    es.onerror = () => handlers.onError();

    es.addEventListener("status", (ev: MessageEvent<string>) => {
      try {
        handlers.onStatus(JSON.parse(ev.data) as BotStatus);
      } catch {
        // ignore malformed status payload
      }
    });

    es.addEventListener("log", (ev: MessageEvent<string>) => {
      try {
        handlers.onLog(JSON.parse(ev.data) as LogItem);
      } catch {
        // ignore malformed log payload
      }
    });

    es.addEventListener("record_processed", () => {
      handlers.onRecordProcessed();
    });
  }

  disconnect(): void {
    if (this.source) {
      this.source.close();
      this.source = null;
    }
  }
}

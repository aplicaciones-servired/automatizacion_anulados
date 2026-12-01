import { Formatters } from "../core/Formatters.js";
import type { ToastKind } from "../types/api.js";

export class ToastManager {
  private readonly containerId: string;

  constructor(containerId = "toast-stack") {
    this.containerId = containerId;
  }

  show(message: string, kind: ToastKind = "info"): void {
    const box = Formatters.byId<HTMLDivElement>(this.containerId);
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    box.appendChild(el);
    window.setTimeout(() => {
      el.remove();
    }, 3400);
  }
}

import type { TabId } from "../types/api.js";

export abstract class BaseView {
  abstract readonly tabId: TabId;
  abstract readonly title: string;

  mount(): void {
    // Opcional en subclases
  }

  onActivate(): void | Promise<void> {
    // Opcional en subclases
  }
}

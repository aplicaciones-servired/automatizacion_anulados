import { flushSync } from "react-dom";

export type TransitionDirection = "forward" | "backward" | "fade";

type ViewTransitionLike = {
  finished?: Promise<unknown>;
};

type DocumentWithViewTransition = Document & {
  startViewTransition?: (callback: () => void) => ViewTransitionLike;
};

/**
 * Servicio POO para coordinar View Transitions del navegador en cambios de estado React.
 */
export class TransitionService {
  static prefersReducedMotion(): boolean {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return false;
    }
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  static run(update: () => void, direction: TransitionDirection = "fade"): void {
    if (typeof document === "undefined" || this.prefersReducedMotion()) {
      update();
      return;
    }

    const doc = document as DocumentWithViewTransition;
    if (typeof doc.startViewTransition !== "function") {
      update();
      return;
    }

    const root = document.documentElement;
    root.dataset.vtDirection = direction;

    try {
      const vt = doc.startViewTransition(() => {
        flushSync(() => {
          update();
        });
      });

      const cleanup = () => {
        if (root.dataset.vtDirection === direction) {
          delete root.dataset.vtDirection;
        }
      };

      if (vt?.finished && typeof vt.finished.finally === "function") {
        void vt.finished.catch(() => undefined).finally(cleanup);
      } else {
        cleanup();
      }
    } catch {
      delete root.dataset.vtDirection;
      update();
    }
  }
}

import { RecordModal } from "./components/RecordModal.js";
import { ToastManager } from "./components/ToastManager.js";
import { ApiClient } from "./core/ApiClient.js";
import { Formatters } from "./core/Formatters.js";
import { SseClient } from "./core/SseClient.js";
import { ThemeManager } from "./core/ThemeManager.js";
import type { BotStatus, ControlAction, StatsResponse, TabId } from "./types/api.js";
import { BaseView } from "./views/BaseView.js";
import { ChartsView } from "./views/ChartsView.js";
import { ConfigView } from "./views/ConfigView.js";
import { DailyView } from "./views/DailyView.js";
import { DirectInsertView } from "./views/DirectInsertView.js";
import { LearningView } from "./views/LearningView.js";
import { LogsView } from "./views/LogsView.js";
import { PanelView } from "./views/PanelView.js";
import { PhotoToolView } from "./views/PhotoToolView.js";
import { RecordsView } from "./views/RecordsView.js";
import { ReportsView } from "./views/ReportsView.js";

export class DashboardApp {
  private readonly toast = new ToastManager();
  private readonly theme = new ThemeManager();
  private readonly api: ApiClient;
  private readonly sse = new SseClient();

  private activeTab: TabId = "panel";
  private status: BotStatus | null = null;

  private readonly panelView: PanelView;
  private readonly dailyView: DailyView;
  private readonly reportsView: ReportsView;
  private readonly chartsView: ChartsView;
  private readonly recordsView: RecordsView;
  private readonly photoToolView: PhotoToolView;
  private readonly directInsertView: DirectInsertView;
  private readonly logsView: LogsView;
  private readonly learningView: LearningView;
  private readonly configView: ConfigView;
  private readonly views: Map<TabId, BaseView>;
  private readonly recordModal: RecordModal;

  constructor() {
    this.api = new ApiClient(() => this.showLogin());

    this.panelView = new PanelView(
      () => this.switchTab("records"),
      () => {
        this.recordsView.selectEstado("PENDIENTES");
        this.switchTab("records");
      }
    );
    this.dailyView = new DailyView(this.api, this.toast);
    this.reportsView = new ReportsView(this.api, this.toast);
    this.chartsView = new ChartsView(this.api, this.toast);
    this.recordsView = new RecordsView(this.api, this.toast, (recent) => this.panelView.renderRecent(recent));
    this.photoToolView = new PhotoToolView({
      api: this.api,
      toast: this.toast,
      isActiveTab: () => this.activeTab === "photo",
      onProcessed: async () => {
        await this.loadStats();
        await this.recordsView.load();
        await this.learningView.refreshBadge();
      },
    });
    this.directInsertView = new DirectInsertView({
      api: this.api,
      toast: this.toast,
      isActiveTab: () => this.activeTab === "direct",
      onInserted: async () => {
        await this.loadStats();
        await this.recordsView.load();
      },
    });
    this.logsView = new LogsView(this.api);
    this.learningView = new LearningView(this.api, this.toast);
    this.configView = new ConfigView({
      api: this.api,
      toast: this.toast,
      getStatus: () => this.status,
      onConfigSaved: async () => {
        await this.loadStatus();
      },
      onCatalogChanged: () => {
        this.learningView.invalidateCatalogCache();
      },
    });

    this.views = new Map<TabId, BaseView>([
      ["panel", this.panelView],
      ["daily", this.dailyView],
      ["reports", this.reportsView],
      ["charts", this.chartsView],
      ["records", this.recordsView],
      ["photo", this.photoToolView],
      ["direct", this.directInsertView],
      ["logs", this.logsView],
      ["learning", this.learningView],
      ["config", this.configView],
    ]);

    this.recordModal = new RecordModal({
      api: this.api,
      toast: this.toast,
      ensureCatalogDatalist: () => this.learningView.ensureCatalogCache(),
      onLearningCreated: async () => {
        await this.learningView.refreshBadge();
        if (this.activeTab === "learning") {
          await this.learningView.load();
        }
      },
      onRecordUpdated: async () => {
        await this.loadStats();
        await this.recordsView.load();
        await this.learningView.refreshBadge();
        if (this.activeTab === "daily") {
          await this.dailyView.load();
        }
      },
    });
  }

  async start(): Promise<void> {
    this.theme.init();
    for (const view of this.views.values()) {
      try {
        view.mount();
      } catch (err) {
        console.error(`Error montando vista ${view.tabId}:`, err);
        this.toast.show(
          `Error iniciando vista ${view.tabId}: ${err instanceof Error ? err.message : String(err)}`,
          "err"
        );
      }
    }
    this.recordModal.mount();
    this.bindGlobalEvents();
    await this.boot();
  }

  private showLogin(): void {
    this.sse.disconnect();
    Formatters.byId<HTMLElement>("app-view").classList.add("hidden");
    Formatters.byId<HTMLElement>("login-view").classList.remove("hidden");
  }

  private async boot(): Promise<void> {
    try {
      const me = await this.api.getAuthMe();
      Formatters.byId<HTMLButtonElement>("btn-logout-panel").classList.toggle("hidden", !me.auth_required);
      if (me.auth_required && !me.authenticated) {
        this.showLogin();
        return;
      }
      Formatters.byId<HTMLElement>("login-view").classList.add("hidden");
      Formatters.byId<HTMLElement>("app-view").classList.remove("hidden");

      await Promise.all([
        this.loadStatus(),
        this.loadStats(),
        this.logsView.load(),
        this.recordsView.load(),
        this.learningView.refreshBadge(),
      ]);
      this.connectSse();
    } catch (err) {
      this.toast.show(`Error iniciando panel: ${err instanceof Error ? err.message : String(err)}`, "err");
    }
  }

  private async loadStatus(): Promise<void> {
    const st = await this.api.getStatus();
    this.renderStatus(st);
  }

  private renderStatus(st: BotStatus): void {
    this.status = st;
    if (!st) return;

    const s = String(st.status || "starting").toLowerCase();
    const pill = Formatters.byId<HTMLElement>("wa-status-pill");
    let cls = "pill-muted";
    let label = s;
    if (st.paused) {
      cls = "pill-warn";
      label = `Pausado (${s})`;
    } else if (s === "ready") {
      cls = "pill-ok";
      label = "WhatsApp Listo";
    } else if (s === "qr") {
      cls = "pill-warn pulse";
      label = "Esperando QR";
    } else if (s === "authenticated" || s === "starting") {
      cls = "pill-info pulse";
      label = s === "authenticated" ? "Autenticado" : "Iniciando";
    } else if (s === "disconnected" || s === "auth_failure" || s === "error") {
      cls = "pill-err";
      label = "Desconectado";
    }
    pill.className = `pill ${cls}`;
    pill.innerHTML = `<span class="dot"></span><span>${Formatters.escapeHtml(label)}</span>`;

    const cfg = st.config || {};
    const modePill = Formatters.byId<HTMLElement>("mode-pill");
    modePill.className = `pill ${cfg.dry_run ? "pill-warn" : "pill-info"}`;
    modePill.textContent = `${cfg.backend_mode || "DIRECT_DB"}${cfg.dry_run ? " · DRY_RUN" : " · PRODUCCIÓN"}`;

    Formatters.byId<HTMLElement>("uptime-label").textContent = Formatters.uptime(st.uptime_sec);
    const pauseBtn = Formatters.byId<HTMLButtonElement>("btn-pause-resume");
    pauseBtn.textContent = st.paused ? "Reanudar" : "Pausar";
    pauseBtn.className = `btn btn-sm ${st.paused ? "btn-ok" : "btn-warn"}`;

    this.panelView.renderStatus(st);
    if (this.activeTab === "config") {
      this.configView.renderConfig();
    }
  }

  private async loadStats(): Promise<void> {
    const stats: StatsResponse = await this.api.getStats();
    Formatters.byId<HTMLElement>("nav-records-count").textContent = String(Number(stats.total || 0));
    const pendingCount = Number(stats.pending_count || 0);
    const navPendingEl = Formatters.byId<HTMLElement>("nav-pending-count");
    navPendingEl.textContent = String(pendingCount);
    navPendingEl.classList.toggle("hidden", pendingCount <= 0);
    Formatters.byId<HTMLElement>("chip-pending-count").textContent = `(${pendingCount})`;
    this.panelView.renderKpis(stats);
    this.chartsView.render(stats);
  }

  private switchTab(tab: TabId): void {
    this.activeTab = tab;
    document.querySelectorAll<HTMLButtonElement>(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tab);
    });
    document.querySelectorAll<HTMLElement>(".tab-section").forEach((s) => {
      s.classList.toggle("hidden", s.id !== `tab-${tab}`);
    });
    const view = this.views.get(tab);
    if (view) {
      Formatters.byId<HTMLElement>("topbar-title").textContent = view.title;
      Promise.resolve(view.onActivate()).catch((err) => {
        console.error(`Error activando vista ${tab}:`, err);
        this.toast.show(
          `Error cargando ${view.title}: ${err instanceof Error ? err.message : String(err)}`,
          "err"
        );
      });
    }
  }

  private connectSse(): void {
    this.sse.connect({
      onOpen: () => {
        const el = Formatters.byId<HTMLElement>("sse-pill");
        el.className = "pill pill-ok";
        el.innerHTML = `<span class="dot"></span><span>En vivo</span>`;
      },
      onError: () => {
        const el = Formatters.byId<HTMLElement>("sse-pill");
        el.className = "pill pill-err";
        el.innerHTML = `<span class="dot"></span><span>Reconectando</span>`;
      },
      onStatus: (st) => this.renderStatus(st),
      onLog: (log) => this.logsView.append(log, this.activeTab === "logs"),
      onRecordProcessed: () => {
        void this.loadStats().catch(() => undefined);
        void this.learningView.refreshBadge().catch(() => undefined);
        if (this.activeTab === "records" || this.activeTab === "panel") {
          void this.recordsView.load().catch(() => undefined);
        }
        if (this.activeTab === "daily") {
          void this.dailyView.load().catch(() => undefined);
        }
        if (this.activeTab === "learning") {
          void this.learningView.load().catch(() => undefined);
        }
      },
    });
  }

  private async sendControl(action: ControlAction, confirmMsg?: string): Promise<void> {
    if (confirmMsg && !window.confirm(confirmMsg)) return;
    try {
      const res = await this.api.sendControl(action);
      if (res.status) this.renderStatus(res.status);
      this.toast.show(`Acción ejecutada: ${action}`, "ok");
    } catch (err) {
      this.toast.show(err instanceof Error ? err.message : String(err), "err");
    }
  }

  private bindGlobalEvents(): void {
    Formatters.byId<HTMLFormElement>("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = Formatters.byId<HTMLElement>("login-error");
      errEl.classList.add("hidden");
      try {
        const pwInput = Formatters.byId<HTMLInputElement>("login-password");
        await this.api.login(pwInput.value);
        pwInput.value = "";
        await this.boot();
      } catch (err) {
        errEl.textContent = err instanceof Error ? err.message : String(err);
        errEl.classList.remove("hidden");
      }
    });

    Formatters.byId<HTMLButtonElement>("btn-logout-panel").addEventListener("click", async () => {
      await this.api.logout().catch(() => undefined);
      this.showLogin();
    });

    document.querySelectorAll<HTMLButtonElement>(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.tab as TabId | undefined;
        if (tab && this.views.has(tab)) {
          this.switchTab(tab);
        }
      });
    });

    Formatters.byId<HTMLButtonElement>("btn-pause-resume").addEventListener("click", () => {
      void this.sendControl(this.status?.paused ? "resume" : "pause");
    });
    Formatters.byId<HTMLButtonElement>("btn-catchup").addEventListener("click", () => {
      void this.sendControl("catchup");
    });
    Formatters.byId<HTMLButtonElement>("btn-new-qr").addEventListener("click", () => {
      void this.sendControl("logout", "¿Cerrar sesión actual de WhatsApp y generar un nuevo código QR?");
    });
    Formatters.byId<HTMLButtonElement>("btn-restart").addEventListener("click", () => {
      void this.sendControl("restart", "¿Reiniciar el cliente de WhatsApp ahora?");
    });

    document.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const copyBtn = target?.closest(".copy-code-btn") as HTMLElement | null;
      if (copyBtn) {
        Formatters.copyText(copyBtn.dataset.code || "", (copied) => {
          this.toast.show(`Código copiado: ${copied}`, "ok");
        });
        return;
      }
      const viewBtn = target?.closest(".view-rec-btn") as HTMLElement | null;
      if (viewBtn) {
        void this.recordModal.open(viewBtn.dataset.id || "").catch((err) => {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
        });
        return;
      }
      const editBtn = target?.closest(".edit-rec-btn") as HTMLElement | null;
      if (editBtn) {
        void this.recordModal.open(editBtn.dataset.id || "", { openEdit: true }).catch((err) => {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
        });
      }
    });
  }
}

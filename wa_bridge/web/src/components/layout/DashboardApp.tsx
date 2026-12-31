import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { SseService } from "../../services/SseService";
import { ThemeService, type ThemeMode } from "../../services/ThemeService";
import { TransitionService } from "../../services/TransitionService";
import type {
  BotStatus,
  ControlAction,
  LogItem,
  RecordItem,
  StatsResponse,
  TabId,
  ToastKind,
  ToastMessage,
} from "../../types/api";
import { RecordModal } from "../modal/RecordModal";
import { ToastStack } from "../ui/ToastStack";
import { ChartsView } from "../views/ChartsView";
import { ConfigView } from "../views/ConfigView";
import { DailyView } from "../views/DailyView";
// import { DirectInsertView } from "../views/DirectInsertView";
import { LearningView } from "../views/LearningView";
import { LogsView } from "../views/LogsView";
import { PanelView } from "../views/PanelView";
import { PhotoToolView } from "../views/PhotoToolView";
import { RecordsView } from "../views/RecordsView";
import { ReportsView } from "../views/reports/ReportsView";
import { LoginScreen } from "./LoginScreen";
import { NavTabs, TAB_ORDER, TAB_TITLES } from "./NavTabs";
import { Topbar } from "./Topbar";

export function DashboardApp() {
  const [authRequired, setAuthRequired] = useState(false);
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("panel");
  const [theme, setTheme] = useState<ThemeMode>(() => ThemeService.getTheme());

  const [status, setStatus] = useState<BotStatus | null>(null);
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [recentRecords, setRecentRecords] = useState<RecordItem[]>([]);
  const [logs, setLogs] = useState<LogItem[]>([]);
  const [sseConnected, setSseConnected] = useState(false);
  const [recordsEstadoFilter, setRecordsEstadoFilter] = useState("");
  const [recordsRefreshSignal, setRecordsRefreshSignal] = useState(0);

  const [learningCount, setLearningCount] = useState(0);
  const [learningSummaryText, setLearningSummaryText] = useState("0 reglas activas");

  const [modalRecordId, setModalRecordId] = useState<number | null>(null);
  const [modalOpenEdit, setModalOpenEdit] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const toastIdRef = useRef(1);

  const notify = useCallback((message: string, kind: ToastKind = "info") => {
    const id = toastIdRef.current++;
    setToasts((prev) => [...prev, { id, message, kind }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4200);
  }, []);

  const api = useMemo(
    () =>
      new DashboardApiService(() => {
        setAuthenticated(false);
      }),
    []
  );

  const loadCoreData = useCallback(async () => {
    const [st, statRes, recRes, logRes, lrnRes] = await Promise.all([
      api.getStatus(),
      api.getStats(),
      api.getRecords({ limit: 8, offset: 0 }),
      api.getLogs(),
      api.getLearning({ limit: 1 }).catch(() => ({ summary: { total: 0, active: 0, total_hits: 0 }, items: [] })),
    ]);
    setStatus(st);
    setStats(statRes);
    setRecentRecords(recRes.items || []);
    setLogs(logRes.items || []);
    const s = lrnRes.summary || { active: 0, total_hits: 0 };
    setLearningCount(Number(s.active || 0));
    setLearningSummaryText(`${s.active || 0} reglas activas (${s.total_hits || 0} aciertos)`);
  }, [api]);

  useEffect(() => {
    let cancelled = false;
    void api
      .getAuthMe()
      .then(async (me) => {
        if (cancelled) return;
        setAuthRequired(me.auth_required);
        if (me.auth_required && !me.authenticated) {
          setAuthenticated(false);
          return;
        }
        setAuthenticated(true);
        await loadCoreData();
      })
      .catch((err) => {
        if (!cancelled) notify(err instanceof Error ? err.message : String(err), "err");
      });

    return () => {
      cancelled = true;
    };
  }, [api, loadCoreData, notify]);

  useEffect(() => {
    if (!authenticated) return;
    const sse = new SseService();
    sse.connect({
      onOpen: () => setSseConnected(true),
      onError: () => setSseConnected(false),
      onStatus: (st) => setStatus(st),
      onLog: (entry) => setLogs((prev) => [...prev.slice(-299), entry]),
      onRecordProcessed: () => {
        void api.getStats().then(setStats).catch(() => undefined);
        void api
          .getRecords({ limit: 8, offset: 0 })
          .then((res) => setRecentRecords(res.items || []))
          .catch(() => undefined);
        setRecordsRefreshSignal((n) => n + 1);
      },
    });
    return () => sse.disconnect();
  }, [authenticated, api]);

  const handleControl = async (action: ControlAction, confirmMsg?: string) => {
    if (confirmMsg && !window.confirm(confirmMsg)) return;
    try {
      const res = await api.sendControl(action);
      if (res.status) setStatus(res.status);
      notify(`Acción ejecutada: ${action}`, "ok");
    } catch (err) {
      notify(err instanceof Error ? err.message : String(err), "err");
    }
  };

  const handleTabChange = useCallback(
    (nextTab: TabId) => {
      if (nextTab === activeTab) return;
      const direction =
        TAB_ORDER.indexOf(nextTab) >= TAB_ORDER.indexOf(activeTab) ? "forward" : "backward";
      TransitionService.run(() => {
        setActiveTab(nextTab);
      }, direction);
    },
    [activeTab]
  );

  const errorLogsCount = useMemo(
    () => logs.filter((l) => String(l.level || "").toUpperCase() === "ERROR").length,
    [logs]
  );

  if (authenticated === null) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500 dark:bg-slate-950">
        Cargando panel operativo...
      </div>
    );
  }

  if (!authenticated) {
    return (
      <>
        <LoginScreen
          onLogin={async (password) => {
            await api.login(password);
            TransitionService.run(() => setAuthenticated(true), "fade");
            await loadCoreData();
          }}
        />
        <ToastStack toasts={toasts} onDismiss={(id) => setToasts((p) => p.filter((t) => t.id !== id))} />
      </>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 dark:bg-slate-950">
      <div
        style={{ viewTransitionName: "dashboard-header" }}
        className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur-md dark:border-slate-800 dark:bg-slate-900/90"
      >
        <Topbar
          title={TAB_TITLES[activeTab]}
          status={status}
          sseConnected={sseConnected}
          theme={theme}
          authRequired={authRequired}
          onToggleTheme={() => TransitionService.run(() => setTheme(ThemeService.toggle()), "fade")}
          onControl={(action, msg) => void handleControl(action, msg)}
          onLogout={() => {
            void api.logout().catch(() => undefined);
            TransitionService.run(() => setAuthenticated(false), "fade");
          }}
        />
        <NavTabs
          activeTab={activeTab}
          onSelect={handleTabChange}
          recordsCount={Number(stats?.total || 0)}
          pendingCount={Number(stats?.pending_count || 0)}
          learningCount={learningCount}
          errorLogsCount={errorLogsCount}
        />
      </div>

      <main
        style={{ viewTransitionName: "dashboard-stage" }}
        className="mx-auto w-full max-w-[1460px] flex-1 px-4 py-5 sm:px-6"
      >
        <div className={activeTab === "panel" ? "" : "hidden"}>
          <PanelView
            status={status}
            stats={stats}
            recent={recentRecords}
            learningSummaryText={learningSummaryText}
            onNavigateRecords={(estado = "") => {
              const direction =
                TAB_ORDER.indexOf("records") >= TAB_ORDER.indexOf(activeTab) ? "forward" : "backward";
              TransitionService.run(() => {
                setRecordsEstadoFilter(estado);
                setActiveTab("records");
              }, direction);
            }}
            onOpenRecord={(id) => {
              setModalOpenEdit(false);
              setModalRecordId(id);
            }}
            onNotify={notify}
          />
        </div>

        <div className={activeTab === "daily" ? "" : "hidden"}>
          <DailyView
            api={api}
            active={activeTab === "daily"}
            onOpenRecord={(id) => {
              setModalOpenEdit(false);
              setModalRecordId(id);
            }}
            onNotify={notify}
          />
        </div>

        <div className={activeTab === "reports" ? "" : "hidden"}>
          <ReportsView
            api={api}
            active={activeTab === "reports"}
            onOpenRecord={(id) => {
              setModalOpenEdit(false);
              setModalRecordId(id);
            }}
            onNotify={notify}
          />
        </div>

        <div className={activeTab === "charts" ? "" : "hidden"}>
          <ChartsView
            stats={stats}
            onRefresh={() => void api.getStats().then(setStats).catch((err) => notify(err.message, "err"))}
          />
        </div>

        <div className={activeTab === "records" ? "" : "hidden"}>
          <RecordsView
            api={api}
            active={activeTab === "records"}
            estadoFilter={recordsEstadoFilter}
            pendingCount={Number(stats?.pending_count || 0)}
            onEstadoChange={setRecordsEstadoFilter}
            onOpenRecord={(id, openEdit = false) => {
              setModalOpenEdit(openEdit);
              setModalRecordId(id);
            }}
            onNotify={notify}
            refreshSignal={recordsRefreshSignal}
          />
        </div>

        <div className={activeTab === "photo" ? "" : "hidden"}>
          <PhotoToolView
            api={api}
            active={activeTab === "photo"}
            onProcessed={async () => {
              await loadCoreData();
              setRecordsRefreshSignal((n) => n + 1);
            }}
            onNotify={notify}
          />
        </div>

        {/* <div className={activeTab === "direct" ? "" : "hidden"}>
          <DirectInsertView
            api={api}
            active={activeTab === "direct"}
            onInserted={async () => {
              await loadCoreData();
              setRecordsRefreshSignal((n) => n + 1);
            }}
            onOpenRecord={(id) => {
              setModalOpenEdit(false);
              setModalRecordId(id);
            }}
            onNotify={notify}
          />
        </div> */}

        <div className={activeTab === "logs" ? "" : "hidden"}>
          <LogsView
            logs={logs}
            onRefresh={() =>
              void api
                .getLogs()
                .then((res) => setLogs(res.items || []))
                .catch((err) => notify(err instanceof Error ? err.message : String(err), "err"))
            }
            onClearLocal={() => setLogs([])}
          />
        </div>

        <div className={activeTab === "learning" ? "" : "hidden"}>
          <LearningView
            api={api}
            active={activeTab === "learning"}
            onNotify={notify}
            onBadgeUpdated={(text, count) => {
              setLearningSummaryText(text);
              setLearningCount(count);
            }}
          />
        </div>

        <div className={activeTab === "config" ? "" : "hidden"}>
          <ConfigView
            api={api}
            active={activeTab === "config"}
            onConfigSaved={async () => {
              const st = await api.getStatus();
              setStatus(st);
            }}
            onNotify={notify}
          />
        </div>
      </main>

      <RecordModal
        api={api}
        recordId={modalRecordId}
        openEdit={modalOpenEdit}
        onClose={() => setModalRecordId(null)}
        onNotify={notify}
        onRecordChanged={async () => {
          await loadCoreData();
          setRecordsRefreshSignal((n) => n + 1);
        }}
        onLearningCreated={async () => {
          const lrn = await api.getLearning({ limit: 1 }).catch(() => null);
          if (lrn?.summary) {
            setLearningCount(Number(lrn.summary.active || 0));
            setLearningSummaryText(`${lrn.summary.active || 0} reglas activas (${lrn.summary.total_hits || 0} aciertos)`);
          }
        }}
      />

      <ToastStack toasts={toasts} onDismiss={(id) => setToasts((p) => p.filter((t) => t.id !== id))} />
    </div>
  );
}

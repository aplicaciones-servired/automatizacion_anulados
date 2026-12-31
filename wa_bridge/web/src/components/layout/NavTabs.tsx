import {
  BarChart3,
  Calendar,
  ClipboardList,
  Database,
  FileSpreadsheet,
  Image as ImageIcon,
  LayoutGrid,
  Lightbulb,
  Settings,
  Terminal,
} from "lucide-react";
import type { ReactNode } from "react";
import type { TabId } from "../../types/api";

interface NavItem {
  id: TabId;
  label: string;
  icon: ReactNode;
}

const NAV_ITEMS: NavItem[] = [
  { id: "panel", label: "Panel y QR", icon: <LayoutGrid className="h-4 w-4" /> },
  { id: "daily", label: "Resumen diario", icon: <Calendar className="h-4 w-4" /> },
  { id: "reports", label: "Reportes", icon: <FileSpreadsheet className="h-4 w-4" /> },
  { id: "charts", label: "Gráficas", icon: <BarChart3 className="h-4 w-4" /> },
  { id: "records", label: "Registros", icon: <ClipboardList className="h-4 w-4" /> },
  { id: "photo", label: "Anular foto", icon: <ImageIcon className="h-4 w-4" /> },
  { id: "direct", label: "Inserción directa", icon: <Database className="h-4 w-4" /> },
  { id: "logs", label: "Logs en vivo", icon: <Terminal className="h-4 w-4" /> },
  { id: "learning", label: "Aprendizaje", icon: <Lightbulb className="h-4 w-4" /> },
  { id: "config", label: "Configuración y PDV", icon: <Settings className="h-4 w-4" /> },
];

export const TAB_ORDER: TabId[] = NAV_ITEMS.map((item) => item.id);

export const TAB_TITLES: Record<TabId, string> = {
  panel: "Panel y Conexión WhatsApp",
  daily: "Resumen Diario y por Fechas",
  reports: "Generador de Reportes Personalizados",
  charts: "Gráficas y Estadísticas",
  records: "Registros de Anulaciones",
  photo: "Probar y Anular desde Foto",
  direct: "Inserción Directa BD",
  logs: "Logs del Bot en Tiempo Real",
  learning: "Aprendizaje Continuo y Reglas",
  config: "Configuración y Catálogo PDV",
};

interface NavTabsProps {
  activeTab: TabId;
  onSelect: (tab: TabId) => void;
  recordsCount: number;
  pendingCount: number;
  learningCount: number;
  errorLogsCount: number;
}

export function NavTabs({
  activeTab,
  onSelect,
  recordsCount,
  pendingCount,
  learningCount,
  errorLogsCount,
}: NavTabsProps) {
  return (
    <nav className="border-t border-slate-200 bg-slate-100/80 dark:border-slate-800 dark:bg-slate-900/60" aria-label="Navegación principal">
      <div className="mx-auto flex max-w-[1460px] items-center gap-1.5 overflow-x-auto px-4 py-2 sm:px-6">
        {NAV_ITEMS.map((item) => {
          const isActive = item.id === activeTab;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelect(item.id)}
              className={`relative inline-flex shrink-0 items-center gap-2 rounded-xl border px-3 py-1.5 text-xs font-semibold transition cursor-pointer ${
                isActive
                  ? "border-transparent text-blue-600 dark:text-blue-400"
                  : "border-transparent text-slate-600 hover:bg-slate-200/70 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
              }`}
            >
              {isActive && (
                <span
                  aria-hidden="true"
                  style={{ viewTransitionName: "nav-active-pill" }}
                  className="pointer-events-none absolute inset-0 rounded-xl border border-blue-500/30 bg-blue-500/12"
                />
              )}
              <span className="relative z-10 inline-flex items-center gap-2">
                {item.icon}
                <span>{item.label}</span>

                {item.id === "records" && pendingCount > 0 && (
                  <span className="rounded-full bg-amber-500/20 px-1.5 py-0.5 text-[10.5px] font-bold text-amber-600 dark:text-amber-300">
                    {pendingCount}
                  </span>
                )}
                {item.id === "records" && (
                  <span className="rounded-full border border-slate-200 bg-white px-1.5 py-0.5 text-[10.5px] text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {recordsCount}
                  </span>
                )}
                {item.id === "logs" && errorLogsCount > 0 && (
                  <span className="rounded-full bg-rose-500/20 px-1.5 py-0.5 text-[10.5px] font-bold text-rose-600 dark:text-rose-300">
                    {errorLogsCount}
                  </span>
                )}
                {item.id === "learning" && (
                  <span className="rounded-full border border-slate-200 bg-white px-1.5 py-0.5 text-[10.5px] text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {learningCount}
                  </span>
                )}
              </span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}

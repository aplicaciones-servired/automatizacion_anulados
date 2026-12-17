import { RefreshCw, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { FormatService } from "../../services/FormatService";
import type { LogItem } from "../../types/api";
import { Card } from "../ui/Card";

interface LogsViewProps {
  logs: LogItem[];
  onRefresh: () => void;
  onClearLocal: () => void;
}

const LEVEL_COLORS: Record<string, string> = {
  INFO: "text-sky-400",
  WARN: "text-amber-400",
  ERROR: "text-rose-400",
};

export function LogsView({ logs, onRefresh, onClearLocal }: LogsViewProps) {
  const [levelFilter, setLevelFilter] = useState("");
  const [search, setSearch] = useState("");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return logs.filter((entry) => {
      if (levelFilter && String(entry.level || "").toUpperCase() !== levelFilter) return false;
      if (q && !`${entry.source} ${entry.message}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [logs, levelFilter, search]);

  return (
    <Card
      title="Logs en vivo del servidor"
      actions={
        <>
          <select className="input-ui w-36" value={levelFilter} onChange={(e) => setLevelFilter(e.target.value)}>
            <option value="">Todos los niveles</option>
            <option value="INFO">INFO</option>
            <option value="WARN">WARN</option>
            <option value="ERROR">ERROR</option>
          </select>
          <input
            className="input-ui w-52"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filtrar logs..."
          />
          <button type="button" onClick={onRefresh} className="btn-ui">
            <RefreshCw className="h-3.5 w-3.5" /> Recargar
          </button>
          <button type="button" onClick={onClearLocal} className="btn-ui">
            <Trash2 className="h-3.5 w-3.5" /> Limpiar vista
          </button>
        </>
      }
    >
      <div className="h-[520px] overflow-y-auto rounded-xl border border-slate-800 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-200">
        {filtered.length === 0 ? (
          <div className="py-12 text-center text-slate-500">No hay logs para mostrar.</div>
        ) : (
          filtered.map((l, idx) => {
            const lvl = String(l.level || "INFO").toUpperCase();
            return (
              <div key={`${l.id || idx}-${l.ts}`} className="flex gap-2.5 rounded px-1.5 py-0.5 hover:bg-white/5">
                <span className="shrink-0 text-slate-500">{FormatService.shortTime(l.ts)}</span>
                <span className={`w-12 shrink-0 font-bold ${LEVEL_COLORS[lvl] || "text-slate-300"}`}>{lvl}</span>
                <span className="w-20 shrink-0 truncate text-violet-400">[{l.source}]</span>
                <span className="break-words">{l.message}</span>
              </div>
            );
          })
        )}
      </div>
    </Card>
  );
}

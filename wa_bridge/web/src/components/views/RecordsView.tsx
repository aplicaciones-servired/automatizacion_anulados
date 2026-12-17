import { Download, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { FormatService } from "../../services/FormatService";
import type { RecordItem } from "../../types/api";
import { Card } from "../ui/Card";
import { CopyCodeButton, StatusBadge } from "../ui/StatusBadge";

interface RecordsViewProps {
  api: DashboardApiService;
  active: boolean;
  estadoFilter: string;
  pendingCount: number;
  onEstadoChange: (estado: string) => void;
  onOpenRecord: (id: number, openEdit?: boolean) => void;
  onNotify: (msg: string, kind?: "info" | "ok" | "warn" | "err") => void;
  refreshSignal: number;
}

export function RecordsView({
  api,
  active,
  estadoFilter,
  pendingCount,
  onEstadoChange,
  onOpenRecord,
  onNotify,
  refreshSignal,
}: RecordsViewProps) {
  const [zona, setZona] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<RecordItem[]>([]);
  const [loading, setLoading] = useState(false);

  const load = async (nextOffset = offset) => {
    setLoading(true);
    try {
      const res = await api.getRecords({ estado: estadoFilter, zona, search: search.trim(), limit, offset: nextOffset });
      setTotal(Number(res.total || 0));
      setItems(res.items || []);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!active) return;
    const t = window.setTimeout(() => void load(offset), 180);
    return () => window.clearTimeout(t);
  }, [active, estadoFilter, zona, search, offset, refreshSignal]);

  const chips = [
    { key: "", label: "Todos" },
    { key: "PENDIENTES", label: `Pendientes (${pendingCount})` },
    { key: "ANULADO", label: "ANULADO" },
    { key: "REVISION_MANUAL", label: "REVISION_MANUAL" },
    { key: "RECHAZADO", label: "RECHAZADO" },
    { key: "DUPLICADO", label: "DUPLICADO" },
    { key: "ERROR", label: "ERROR" },
    { key: "IGNORADO", label: "IGNORADO" },
  ];

  const page = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));

  return (
    <Card
      title="Historial de solicitudes"
      actions={
        <>
          <button
            type="button"
            onClick={() => {
              const qs = new URLSearchParams({ estado: estadoFilter, zona, search: search.trim() });
              window.location.href = `/api/records/export.csv?${qs.toString()}`;
            }}
            className="btn-ok-ui"
          >
            <Download className="h-3.5 w-3.5" /> Exportar CSV
          </button>
          <button type="button" onClick={() => void load(offset)} className="btn-ui">
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Actualizar
          </button>
        </>
      }
    >
      <div className="mb-3 flex flex-wrap gap-1.5">
        {chips.map((c) => (
          <button
            key={c.key || "all"}
            type="button"
            onClick={() => {
              setOffset(0);
              onEstadoChange(c.key);
            }}
            className={`rounded-full border px-3 py-1 text-xs font-semibold cursor-pointer ${
              estadoFilter === c.key
                ? "border-blue-500/40 bg-blue-500/15 text-blue-600 dark:text-blue-400"
                : "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
            }`}
          >
            {c.label}
          </button>
        ))}
      </div>

      <div className="mb-3.5 flex flex-wrap items-center gap-2.5">
        <input
          className="input-ui max-w-sm"
          value={search}
          onChange={(e) => {
            setOffset(0);
            setSearch(e.target.value);
          }}
          placeholder="Buscar serie, número, grupo, código o observación..."
        />
        <select
          className="input-ui w-48"
          value={zona}
          onChange={(e) => {
            setOffset(0);
            setZona(e.target.value);
          }}
        >
          <option value="">Todas las zonas</option>
          <option value="39628">39628 · SERVIRED</option>
          <option value="39627">39627 · MULTIRED</option>
        </select>
        <span className="ml-auto text-xs text-slate-500">{total} registros</span>
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
            <tr>
              <th className="px-3 py-2.5">ID</th>
              <th className="px-3 py-2.5">Fecha</th>
              <th className="px-3 py-2.5">Zona / Grupo</th>
              <th className="px-3 py-2.5">Remitente</th>
              <th className="px-3 py-2.5">Serie · Número</th>
              <th className="px-3 py-2.5">Motivo</th>
              <th className="px-3 py-2.5">Valor</th>
              <th className="px-3 py-2.5">Estado</th>
              <th className="px-3 py-2.5">Código</th>
              <th className="px-3 py-2.5">Detalle</th>
              <th className="px-3 py-2.5">Acción</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {items.length ? (
              items.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="px-3 py-2 font-mono text-slate-400">#{r.id}</td>
                  <td className="px-3 py-2 whitespace-nowrap">{FormatService.dateTime(r.created_at)}</td>
                  <td className="px-3 py-2">
                    <div className="font-semibold">{FormatService.zonaLabel(r.zona)}</div>
                    <div className="text-[11px] text-slate-400">{r.grupo}</div>
                  </td>
                  <td className="px-3 py-2">{r.remitente || "—"}</td>
                  <td className="px-3 py-2 font-mono">
                    {r.serie || "—"} · {r.numero || "—"}
                  </td>
                  <td className="px-3 py-2">{r.motivo || "—"}</td>
                  <td className="px-3 py-2 whitespace-nowrap font-semibold">{FormatService.money(r.valor)}</td>
                  <td className="px-3 py-2">
                    <StatusBadge estado={r.estado} />
                    {r.resuelto_at && (
                      <div className="mt-1 text-[10.5px] font-semibold text-emerald-500">✓ Resuelto</div>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <CopyCodeButton code={r.codigo_generado} onCopied={(c) => onNotify(`Copiado: ${c}`, "ok")} />
                  </td>
                  <td className="max-w-52 truncate px-3 py-2" title={r.detalle || ""}>
                    {r.detalle || "—"}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex gap-1.5">
                      <button type="button" onClick={() => onOpenRecord(r.id)} className="btn-primary-ui px-2.5 py-1">
                        Ver
                      </button>
                      <button type="button" onClick={() => onOpenRecord(r.id, true)} className="btn-ui px-2 py-1">
                        Editar
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={11} className="px-4 py-8 text-center text-slate-500">
                  No hay solicitudes que coincidan con el filtro.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
        <span>
          Página {page} de {totalPages}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={offset <= 0}
            onClick={() => setOffset(Math.max(0, offset - limit))}
            className="btn-ui"
          >
            ← Anterior
          </button>
          <button
            type="button"
            disabled={offset + limit >= total}
            onClick={() => setOffset(offset + limit)}
            className="btn-ui"
          >
            Siguiente →
          </button>
        </div>
      </div>
    </Card>
  );
}

import { CheckCircle2, DollarSign, MapPin, Sigma, Users } from "lucide-react";
import { FormatService } from "../../../services/FormatService";
import { ReportQueryModel } from "../../../services/ReportQueryModel";
import type {
  CustomReportColumn,
  CustomReportResponse,
  CustomReportRow,
  ReportDrilldownTarget,
} from "../../../types/api";
import { Card } from "../../ui/Card";
import { KpiCard } from "../../ui/KpiCard";
import { CopyCodeButton, StatusBadge } from "../../ui/StatusBadge";

interface ReportResultsPanelProps {
  report: CustomReportResponse | null;
  model: ReportQueryModel;
  onSort: (colKey: string) => void;
  onDrilldown: (target: ReportDrilldownTarget) => void;
  onPageChange: (nextOffset: number) => void;
  onOpenRecord: (id: number) => void;
  onNotify: (msg: string, kind?: "info" | "ok" | "warn" | "err") => void;
}

export function ReportResultsPanel({
  report,
  model,
  onSort,
  onDrilldown,
  onPageChange,
  onOpenRecord,
  onNotify,
}: ReportResultsPanelProps) {
  const s = report?.summary;
  const chartItems = report?.chart || [];
  const maxChartVal = Math.max(...chartItems.map((i) => Number(i.value || 0)), 1);
  const cols = report?.columns || [];
  const rows = report?.rows || [];
  const hasActions = rows.some((r) => Boolean(r._record_id) || Boolean(r._drilldown));

  const renderCell = (row: CustomReportRow, col: CustomReportColumn) => {
    const raw = row[col.key];
    if (raw === null || raw === undefined || raw === "") {
      return <span className="text-slate-400">—</span>;
    }
    if (col.data_type === "money") {
      return <strong className="whitespace-nowrap">{FormatService.money(raw)}</strong>;
    }
    if (col.data_type === "number") {
      const n = Number(raw);
      if (col.key === "porcentaje" && Number.isFinite(n)) {
        return <span className="font-mono">{n.toFixed(1)}%</span>;
      }
      return <span className="font-mono">{Number.isFinite(n) ? n.toLocaleString("es-CO") : String(raw)}</span>;
    }
    if (col.data_type === "status") {
      return <StatusBadge estado={String(raw)} />;
    }
    if (col.data_type === "code") {
      return <CopyCodeButton code={String(raw)} onCopied={(c) => onNotify(`Copiado: ${c}`, "ok")} />;
    }
    if (col.data_type === "date") {
      return <span className="font-mono whitespace-nowrap">{String(raw)}</span>;
    }
    return <span>{String(raw)}</span>;
  };

  const fromRow = report && report.total_matching > 0 ? report.offset + 1 : 0;
  const toRow = report ? report.offset + report.returned_rows : 0;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-5">
        <KpiCard
          label="Registros"
          value={Number(s?.total_records || 0).toLocaleString("es-CO")}
          sub="Total filtrados"
          icon={<Sigma className="h-4 w-4" />}
          tone="blue"
        />
        <KpiCard
          label="Anulados"
          value={Number(s?.anulados || 0).toLocaleString("es-CO")}
          sub={report?.source === "mysql" ? "BD oficial" : `${s?.fallos || 0} fallos / revisión`}
          icon={<CheckCircle2 className="h-4 w-4" />}
          tone="emerald"
        />
        <KpiCard
          label="Valor"
          value={FormatService.money(s?.valor_total || 0)}
          sub={`Anulado: ${FormatService.money(s?.valor_anulado || 0)}`}
          icon={<DollarSign className="h-4 w-4" />}
          tone="emerald"
        />
        <KpiCard
          label="PDVs únicos"
          value={Number(s?.unique_pdvs || 0).toLocaleString("es-CO")}
          sub="Puntos encontrados"
          icon={<MapPin className="h-4 w-4" />}
          tone="violet"
        />
        <KpiCard
          label="Asesoras"
          value={Number(s?.unique_asesoras || 0).toLocaleString("es-CO")}
          sub="Cédulas / nombres únicos"
          icon={<Users className="h-4 w-4" />}
          tone="amber"
        />
      </div>

      <Card title="Top 10 interactivo por valor" subtitle="Clic en cualquier barra para explorar su detalle">
        {chartItems.length === 0 ? (
          <div className="py-4 text-xs text-slate-500">Sin datos para graficar con los filtros actuales.</div>
        ) : (
          <div className="space-y-2">
            {chartItems.map((item) => {
              const pct = Math.max(4, Math.round((Number(item.value || 0) / maxChartVal) * 100));
              return (
                <button
                  key={`${item.filter_key}-${item.label}`}
                  type="button"
                  onClick={() => onDrilldown({ filter_key: item.filter_key, value: item.filter_value })}
                  className="w-full cursor-pointer rounded-xl border border-transparent px-2.5 py-1.5 text-left transition hover:border-slate-200 hover:bg-slate-50 dark:hover:border-slate-800 dark:hover:bg-slate-950/60"
                >
                  <div className="flex justify-between gap-3 text-xs font-semibold">
                    <span className="truncate">{item.label}</span>
                    <span className="whitespace-nowrap">
                      {FormatService.money(item.value)}{" "}
                      <span className="font-normal text-slate-400">({item.count})</span>
                    </span>
                  </div>
                  <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-sky-500"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </Card>

      <Card
        title="Resultado del reporte"
        actions={
          <>
            <span className="text-xs text-slate-500">
              Mostrando {fromRow}–{toRow} de {report?.total_matching || 0}
            </span>
            <button
              type="button"
              disabled={!report || report.offset <= 0}
              onClick={() => report && onPageChange(Math.max(0, report.offset - report.limit))}
              className="btn-ui"
            >
              ← Anterior
            </button>
            <button
              type="button"
              disabled={!report || report.offset + report.limit >= report.total_matching}
              onClick={() => report && onPageChange(report.offset + report.limit)}
              className="btn-ui"
            >
              Siguiente →
            </button>
          </>
        }
      >
        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
              <tr>
                {cols.map((col) => {
                  const isSorted = model.sortBy === col.key;
                  const arrow = isSorted ? (model.sortDir === "asc" ? " ▲" : " ▼") : "";
                  return (
                    <th
                      key={col.key}
                      onClick={() => col.sortable && onSort(col.key)}
                      className={`px-3 py-2.5 whitespace-nowrap ${
                        col.sortable ? "cursor-pointer hover:text-blue-500" : ""
                      }`}
                    >
                      {col.label}
                      {arrow}
                    </th>
                  );
                })}
                {hasActions && <th className="px-3 py-2.5">Acción</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={Math.max(1, cols.length + (hasActions ? 1 : 0))} className="px-4 py-8 text-center text-slate-500">
                    No se encontraron registros con los filtros seleccionados.
                  </td>
                </tr>
              ) : (
                rows.map((row, idx) => (
                  <tr key={idx} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    {cols.map((col) => (
                      <td key={col.key} className="px-3 py-2">
                        {renderCell(row, col)}
                      </td>
                    ))}
                    {hasActions && (
                      <td className="px-3 py-2">
                        {row._record_id ? (
                          <button
                            type="button"
                            onClick={() => onOpenRecord(Number(row._record_id))}
                            className="btn-primary-ui px-2.5 py-1"
                          >
                            Ver
                          </button>
                        ) : row._drilldown ? (
                          <button
                            type="button"
                            onClick={() => row._drilldown && onDrilldown(row._drilldown)}
                            className="btn-ui px-2.5 py-1"
                          >
                            Detalle →
                          </button>
                        ) : (
                          "—"
                        )}
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

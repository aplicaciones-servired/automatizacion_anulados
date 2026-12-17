import { BookmarkPlus, FileSpreadsheet, Play, Printer, RotateCcw, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { DashboardApiService } from "../../../services/DashboardApiService";
import { ReportPrintService } from "../../../services/ReportPrintService";
import { ReportQueryModel } from "../../../services/ReportQueryModel";
import { ReportTemplateService } from "../../../services/ReportTemplateService";
import type {
  CustomReportResponse,
  ReportExportFormat,
  ReportMetadataResponse,
  ReportSourceId,
  ReportTypeId,
  SavedReportTemplate,
  ToastKind,
} from "../../../types/api";
import { Card } from "../../ui/Card";
import { ReportColumnPicker } from "./ReportColumnPicker";
import { ReportFiltersPanel } from "./ReportFiltersPanel";
import { ReportResultsPanel } from "./ReportResultsPanel";

interface ReportsViewProps {
  api: DashboardApiService;
  active: boolean;
  onOpenRecord: (id: number) => void;
  onNotify: (msg: string, kind?: ToastKind) => void;
}

export function ReportsView({ api, active, onOpenRecord, onNotify }: ReportsViewProps) {
  const templateService = useMemo(() => new ReportTemplateService(), []);
  const [model, setModel] = useState<ReportQueryModel>(() => new ReportQueryModel());
  const [meta, setMeta] = useState<ReportMetadataResponse | null>(null);
  const [report, setReport] = useState<CustomReportResponse | null>(null);
  const [templates, setTemplates] = useState<SavedReportTemplate[]>(() => templateService.getAll());
  const [statusLabel, setStatusLabel] = useState("Listo");
  const debounceRef = useRef<number | null>(null);

  const executeQuery = async (targetModel: ReportQueryModel) => {
    setStatusLabel("Consultando...");
    try {
      const res = await api.runCustomReport(targetModel.toQuery());
      setReport(res);
      setStatusLabel(`${res.report_label} · ${res.total_matching.toLocaleString("es-CO")} filas`);
    } catch (err) {
      setStatusLabel("Error consultando");
      onNotify(err instanceof Error ? err.message : String(err), "err");
    }
  };

  useEffect(() => {
    if (!active) return;
    if (!meta) {
      void api
        .getReportMetadata()
        .then((m) => {
          setMeta(m);
          const next = model.withMetadataDefaults(m);
          setModel(next);
          void executeQuery(next);
        })
        .catch((err) => onNotify(err instanceof Error ? err.message : String(err), "err"));
      return;
    }
    if (!report) {
      void executeQuery(model);
    }
  }, [active]);

  const handleModelChange = (next: ReportQueryModel, immediate = false) => {
    setModel(next);
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
    if (immediate) {
      void executeQuery(next);
    } else {
      debounceRef.current = window.setTimeout(() => void executeQuery(next), 320);
    }
  };

  const downloadExport = async (fmt: ReportExportFormat) => {
    try {
      const { blob, filename } = await api.exportCustomReport(model.toQuery(), fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      onNotify(`Descargado: ${filename}`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    }
  };

  return (
    <div className="space-y-4">
      <Card
        title="Generador Interactivo de Reportes"
        subtitle="Elige tipo de informe, filtra por motivo, punto de venta o cédula, ordena columnas y exporta."
        actions={
          <>
            <button
              type="button"
              onClick={() => {
                const name = window.prompt("Nombre para guardar esta configuración:");
                if (!name) return;
                try {
                  templateService.save(name, model.toQuery());
                  setTemplates(templateService.getAll());
                  onNotify(`Plantilla guardada: ${name.trim()}`, "ok");
                } catch (err) {
                  onNotify(err instanceof Error ? err.message : String(err), "err");
                }
              }}
              className="btn-ui"
            >
              <BookmarkPlus className="h-3.5 w-3.5" /> Guardar plantilla
            </button>
            <button type="button" onClick={() => void downloadExport("xlsx")} className="btn-ok-ui">
              <FileSpreadsheet className="h-3.5 w-3.5" /> Excel (.xlsx)
            </button>
            <button type="button" onClick={() => void downloadExport("csv")} className="btn-ui">
              CSV
            </button>
            <button type="button" onClick={() => void downloadExport("json")} className="btn-ui">
              JSON
            </button>
            <button
              type="button"
              onClick={() => {
                if (!report) {
                  onNotify("Genera primero el reporte antes de imprimir.", "warn");
                  return;
                }
                try {
                  ReportPrintService.openPrintWindow(report, model.activeBadges());
                } catch (err) {
                  onNotify(err instanceof Error ? err.message : String(err), "err");
                }
              }}
              className="btn-primary-ui"
            >
              <Printer className="h-3.5 w-3.5" /> Imprimir / PDF
            </button>
          </>
        }
      >
        <div className="mb-3.5">
          <div className="mb-1.5 text-xs font-semibold text-slate-500">Plantillas rápidas</div>
          <div className="flex flex-wrap gap-1.5">
            {templates.map((tpl) => (
              <span key={tpl.id} className="inline-flex items-center gap-0.5">
                <button
                  type="button"
                  onClick={() => {
                    const next = model.withTemplate(tpl.query, meta);
                    handleModelChange(next, true);
                    onNotify(`Plantilla aplicada: ${tpl.name}`, "ok");
                  }}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-700 hover:border-blue-500/40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
                >
                  {tpl.name}
                </button>
                {!tpl.builtin && (
                  <button
                    type="button"
                    onClick={() => {
                      templateService.remove(tpl.id);
                      setTemplates(templateService.getAll());
                      onNotify("Plantilla eliminada", "ok");
                    }}
                    className="rounded-full border border-slate-200 p-1 text-slate-400 hover:text-rose-500 dark:border-slate-700 cursor-pointer"
                    title="Eliminar plantilla"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </span>
            ))}
          </div>
        </div>

        <div className="mb-3.5 grid grid-cols-1 items-end gap-3 lg:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-500">Fuente de datos</label>
            <select
              className="input-ui"
              value={model.source}
              onChange={(e) => {
                const next = model
                  .clone({ source: e.target.value as ReportSourceId, estados: [], offset: 0 })
                  .ensureValidColumns(meta);
                handleModelChange(next, true);
              }}
            >
              {(meta?.sources || [{ id: "bot", label: "Bitácora del Bot (SQLite)", available: true }]).map((s) => (
                <option key={s.id} value={s.id} disabled={!s.available}>
                  {s.label}
                  {!s.available ? " (no disponible)" : ""}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            {model.drilldownSnapshot && (
              <button
                type="button"
                onClick={() => model.drilldownSnapshot && handleModelChange(model.drilldownSnapshot, true)}
                className="btn-warn-ui"
              >
                ← Volver al agrupado
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                const reset = new ReportQueryModel({
                  source: model.source,
                  reportType: model.reportType,
                  fields: model.fields,
                  metrics: model.metrics,
                }).withDatePreset("today");
                handleModelChange(reset, true);
              }}
              className="btn-ui"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Limpiar filtros
            </button>
            <button type="button" onClick={() => void executeQuery(model)} className="btn-primary-ui">
              <Play className="h-3.5 w-3.5" /> Generar reporte
            </button>
          </div>
        </div>

        <div>
          <div className="mb-1.5 text-xs font-semibold text-slate-500">Tipo de reporte</div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {(meta?.report_types || []).map((t) => {
              const isAct = t.id === model.reportType;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => {
                    const next = model
                      .clone({ reportType: t.id as ReportTypeId, sortBy: "", offset: 0 })
                      .ensureValidColumns(meta);
                    handleModelChange(next, true);
                  }}
                  className={`flex cursor-pointer flex-col gap-1 rounded-xl border p-3 text-left transition ${
                    isAct
                      ? "border-blue-500/45 bg-blue-500/12"
                      : "border-slate-200 bg-slate-50 hover:border-slate-300 dark:border-slate-800 dark:bg-slate-950/60 dark:hover:border-slate-700"
                  }`}
                >
                  <strong className={`text-xs ${isAct ? "text-blue-600 dark:text-blue-400" : "text-slate-900 dark:text-white"}`}>
                    {t.label}
                  </strong>
                  <span className="text-[11px] leading-snug text-slate-500 dark:text-slate-400">{t.description}</span>
                </button>
              );
            })}
          </div>
        </div>
      </Card>

      <ReportFiltersPanel model={model} meta={meta} statusLabel={statusLabel} onChange={handleModelChange} />

      <ReportColumnPicker
        model={model}
        meta={meta}
        onChange={(next, reload = false) => {
          setModel(next);
          if (reload) void executeQuery(next);
        }}
      />

      <ReportResultsPanel
        report={report}
        model={model}
        onSort={(colKey) => handleModelChange(model.withSort(colKey), true)}
        onDrilldown={(target) => handleModelChange(model.withDrilldown(target, meta), true)}
        onPageChange={(nextOffset) => handleModelChange(model.clone({ offset: nextOffset }), true)}
        onOpenRecord={onOpenRecord}
        onNotify={onNotify}
      />
    </div>
  );
}

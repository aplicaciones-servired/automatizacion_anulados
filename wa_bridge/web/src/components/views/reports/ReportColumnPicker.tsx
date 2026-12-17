import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { useState } from "react";
import { ReportQueryModel } from "../../../services/ReportQueryModel";
import type { ReportFieldMeta, ReportMetadataResponse } from "../../../types/api";
import { Card } from "../../ui/Card";

interface ReportColumnPickerProps {
  model: ReportQueryModel;
  meta: ReportMetadataResponse | null;
  onChange: (next: ReportQueryModel, reload?: boolean) => void;
}

export function ReportColumnPicker({ model, meta, onChange }: ReportColumnPickerProps) {
  const [fieldSearch, setFieldSearch] = useState("");
  const [draggedKey, setDraggedKey] = useState("");

  const available = model.getAvailableFields(meta);
  const byKey = new Map(available.map((f) => [f.key, f]));
  const activeKeys = model.getActiveColumnKeys().filter((k) => byKey.has(k));
  const activeSet = new Set(activeKeys);

  const q = fieldSearch.trim().toLowerCase();
  const grouped = new Map<string, ReportFieldMeta[]>();
  for (const field of available) {
    if (q && !field.label.toLowerCase().includes(q) && !field.key.toLowerCase().includes(q)) continue;
    const list = grouped.get(field.category) || [];
    list.push(field);
    grouped.set(field.category, list);
  }

  return (
    <Card
      title={
        model.isGroupedMode()
          ? "Métricas a mostrar en este reporte agrupado"
          : "Campos (columnas) que quieres incluir en el informe"
      }
      subtitle="Marca campos y arrastra los chips (o usa ← / →) para definir el orden exacto de tabla y exportación."
      actions={
        <>
          <span className="text-xs text-slate-500">
            {activeKeys.length} / {available.length} seleccionadas
          </span>
          <button
            type="button"
            onClick={() => onChange(model.clone({ fields: [], metrics: [] }).ensureValidColumns(meta), true)}
            className="btn-ui px-2.5 py-1 text-[11px]"
          >
            Esenciales
          </button>
          <button
            type="button"
            onClick={() => {
              const allKeys = available.map((f) => f.key);
              onChange(model.isGroupedMode() ? model.clone({ metrics: allKeys }) : model.clone({ fields: allKeys }), true);
            }}
            className="btn-ui px-2.5 py-1 text-[11px]"
          >
            Todos
          </button>
          <button
            type="button"
            onClick={() =>
              onChange(model.isGroupedMode() ? model.clone({ metrics: [] }) : model.clone({ fields: [] }), false)
            }
            className="btn-ui px-2.5 py-1 text-[11px]"
          >
            Limpiar
          </button>
        </>
      }
    >
      <div className="flex min-h-11 flex-wrap items-center gap-1.5 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-2.5 dark:border-slate-700 dark:bg-slate-950/50">
        {activeKeys.length === 0 ? (
          <span className="text-xs text-slate-500">
            Sin campos seleccionados (al generar se aplicarán los esenciales por defecto).
          </span>
        ) : (
          activeKeys.map((key, idx) => {
            const fieldMeta = byKey.get(key)!;
            return (
              <span
                key={key}
                draggable
                onDragStart={() => setDraggedKey(key)}
                onDragEnd={() => setDraggedKey("")}
                onDragOver={(e) => e.preventDefault()}
                onDrop={() => {
                  if (draggedKey && draggedKey !== key) {
                    onChange(model.withReorderedColumn(draggedKey, key), true);
                  }
                  setDraggedKey("");
                }}
                className={`inline-flex cursor-grab items-center gap-1 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-semibold shadow-2xs dark:border-slate-700 dark:bg-slate-800 ${
                  draggedKey === key ? "opacity-45" : ""
                }`}
              >
                <span className="flex h-4 w-4 items-center justify-center rounded-full bg-blue-500/15 text-[10px] font-bold text-blue-600 dark:text-blue-400">
                  {idx + 1}
                </span>
                <span>{fieldMeta.label}</span>
                <button
                  type="button"
                  disabled={idx === 0}
                  onClick={() => onChange(model.withMovedColumn(key, -1), true)}
                  className="text-slate-400 hover:text-slate-700 disabled:opacity-30 dark:hover:text-white cursor-pointer"
                >
                  <ArrowLeft className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  disabled={idx === activeKeys.length - 1}
                  onClick={() => onChange(model.withMovedColumn(key, 1), true)}
                  className="text-slate-400 hover:text-slate-700 disabled:opacity-30 dark:hover:text-white cursor-pointer"
                >
                  <ArrowRight className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  onClick={() => onChange(model.withToggledColumn(key), true)}
                  className="text-slate-400 hover:text-rose-500 cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            );
          })
        )}
      </div>

      <div className="my-3">
        <input
          className="input-ui max-w-xs"
          value={fieldSearch}
          onChange={(e) => setFieldSearch(e.target.value)}
          placeholder="Filtrar campos disponibles..."
        />
      </div>

      <div className="space-y-3">
        {Array.from(grouped.entries()).map(([category, items]) => (
          <div key={category}>
            <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wide text-slate-400">{category}</div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
              {items.map((f) => {
                const checked = activeSet.has(f.key);
                return (
                  <label
                    key={f.key}
                    className={`flex cursor-pointer items-center gap-2 rounded-xl border px-2.5 py-1.5 text-xs transition ${
                      checked
                        ? "border-blue-500/40 bg-blue-500/12 font-semibold text-blue-700 dark:text-blue-300"
                        : "border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-300"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => onChange(model.withToggledColumn(f.key), true)}
                    />
                    <span>{f.label}</span>
                  </label>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

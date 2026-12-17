import { X } from "lucide-react";
import { ReportQueryModel } from "../../../services/ReportQueryModel";
import type { ReportMetadataResponse } from "../../../types/api";
import { Card } from "../../ui/Card";

interface ReportFiltersPanelProps {
  model: ReportQueryModel;
  meta: ReportMetadataResponse | null;
  statusLabel: string;
  onChange: (next: ReportQueryModel, immediate?: boolean) => void;
}

const DATE_PRESETS = [
  { id: "today", label: "Hoy" },
  { id: "yesterday", label: "Ayer" },
  { id: "7d", label: "Últimos 7 días" },
  { id: "30d", label: "Últimos 30 días" },
  { id: "month", label: "Este mes" },
  { id: "all", label: "Todo el histórico" },
];

export function ReportFiltersPanel({ model, meta, statusLabel, onChange }: ReportFiltersPanelProps) {
  const estados = model.source === "mysql" ? meta?.estados_mysql || [] : meta?.estados_bot || [];
  const pdvs = (meta?.pdvs || []).filter((pv) => !model.zona || pv.zona === model.zona).slice(0, 800);
  const badges = model.activeBadges();

  return (
    <Card
      title="Filtros dinámicos"
      actions={<span className="text-xs font-medium text-slate-500">{statusLabel}</span>}
    >
      <div className="mb-3 flex flex-wrap gap-1.5">
        {DATE_PRESETS.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => onChange(model.withDatePreset(p.id), true)}
            className={`rounded-full border px-3 py-1 text-xs font-semibold cursor-pointer ${
              model.datePreset === p.id
                ? "border-blue-500/40 bg-blue-500/15 text-blue-600 dark:text-blue-400"
                : "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>

      <div className="mb-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Desde</label>
          <input
            type="date"
            className="input-ui"
            value={model.dateFrom}
            onChange={(e) => onChange(model.clone({ datePreset: "", dateFrom: e.target.value, offset: 0 }), true)}
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Hasta</label>
          <input
            type="date"
            className="input-ui"
            value={model.dateTo}
            onChange={(e) => onChange(model.clone({ datePreset: "", dateTo: e.target.value, offset: 0 }), true)}
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Empresa / Zona</label>
          <select
            className="input-ui"
            value={model.zona}
            onChange={(e) => onChange(model.clone({ zona: e.target.value, offset: 0 }), true)}
          >
            <option value="">Todas (SERVIRED + MULTIRED)</option>
            <option value="39628">39628 · SERVIRED</option>
            <option value="39627">39627 · MULTIRED</option>
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Causal (Nota)</label>
          <select
            className="input-ui"
            value={model.notas[0] || ""}
            onChange={(e) => onChange(model.clone({ notas: e.target.value ? [e.target.value] : [], offset: 0 }), true)}
          >
            <option value="">Todas las causales</option>
            {(meta?.notas || []).map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="mb-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Punto de Venta (nombre o código)</label>
          <input
            className="input-ui"
            list="rep-pdv-datalist"
            value={model.pdv}
            onChange={(e) => onChange(model.clone({ pdv: e.target.value, offset: 0 }))}
            placeholder="Ej. Terranova 3 o 39737"
          />
          <datalist id="rep-pdv-datalist">
            {pdvs.map((pv) => (
              <option key={`${pv.zona}-${pv.codigo_pdv}`} value={pv.nombre_pdv}>
                {pv.codigo_pdv} · {pv.subzona}
              </option>
            ))}
          </datalist>
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Subzona</label>
          <select
            className="input-ui"
            value={model.subzona}
            onChange={(e) => onChange(model.clone({ subzona: e.target.value, offset: 0 }), true)}
          >
            <option value="">Todas las subzonas</option>
            {(meta?.subzonas || []).map((sz) => (
              <option key={sz} value={sz}>
                {sz}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Cédula Asesora</label>
          <input
            className="input-ui"
            value={model.cedulaAsesora}
            onChange={(e) => onChange(model.clone({ cedulaAsesora: e.target.value, offset: 0 }))}
            placeholder="Ej. 31529715"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Nombre Asesora</label>
          <input
            className="input-ui"
            value={model.nombreAsesora}
            onChange={(e) => onChange(model.clone({ nombreAsesora: e.target.value, offset: 0 }))}
            placeholder="Ej. Zandra Velasco"
          />
        </div>
      </div>

      <div className="mb-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Lotería</label>
          <input
            className="input-ui"
            value={model.loteria}
            onChange={(e) => onChange(model.clone({ loteria: e.target.value, offset: 0 }))}
            placeholder="BOGOT, QUINCENAZO..."
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Serie</label>
          <select
            className="input-ui"
            value={model.serie}
            onChange={(e) => onChange(model.clone({ serie: e.target.value, offset: 0 }), true)}
          >
            <option value="">Todas las series</option>
            {(meta?.series || []).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Usuario / Remitente</label>
          <input
            className="input-ui"
            value={model.creador}
            onChange={(e) => onChange(model.clone({ creador: e.target.value, offset: 0 }))}
            placeholder="BOT_ANULADOS..."
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Valor mínimo ($)</label>
          <input
            type="number"
            min={0}
            step={100}
            className="input-ui"
            value={model.valorMin ?? ""}
            onChange={(e) =>
              onChange(
                model.clone({
                  valorMin: e.target.value.trim() === "" ? null : Number(e.target.value),
                  offset: 0,
                })
              )
            }
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-500">Valor máximo ($)</label>
          <input
            type="number"
            min={0}
            step={100}
            className="input-ui"
            value={model.valorMax ?? ""}
            onChange={(e) =>
              onChange(
                model.clone({
                  valorMax: e.target.value.trim() === "" ? null : Number(e.target.value),
                  offset: 0,
                })
              )
            }
          />
        </div>
      </div>

      <div className="mb-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div>
          <div className="mb-1.5 text-xs font-semibold text-slate-500">Motivos (selección múltiple)</div>
          <div className="flex flex-wrap gap-1.5">
            {(meta?.motivos || []).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => onChange(model.withToggledMulti("motivos", m), true)}
                className={`rounded-full border px-2.5 py-1 text-[11.5px] font-semibold cursor-pointer ${
                  model.motivos.includes(m)
                    ? "border-blue-500/40 bg-blue-500/15 text-blue-600 dark:text-blue-400"
                    : "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                {m}
              </button>
            ))}
          </div>
        </div>
        <div>
          <div className="mb-1.5 text-xs font-semibold text-slate-500">Estados (selección múltiple)</div>
          <div className="flex flex-wrap gap-1.5">
            {estados.map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => onChange(model.withToggledMulti("estados", st), true)}
                className={`rounded-full border px-2.5 py-1 text-[11.5px] font-semibold cursor-pointer ${
                  model.estados.includes(st)
                    ? "border-blue-500/40 bg-blue-500/15 text-blue-600 dark:text-blue-400"
                    : "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                {st}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-[minmax(0,1fr)_180px]">
        <input
          className="input-ui"
          value={model.search}
          onChange={(e) => onChange(model.clone({ search: e.target.value, offset: 0 }))}
          placeholder="Búsqueda libre (formulario, código, observación, detalle)..."
        />
        <select
          className="input-ui"
          value={model.limit}
          onChange={(e) => onChange(model.clone({ limit: Number(e.target.value), offset: 0 }), true)}
        >
          <option value={25}>25 filas</option>
          <option value={50}>50 filas</option>
          <option value={100}>100 filas</option>
          <option value={250}>250 filas</option>
          <option value={500}>500 filas</option>
        </select>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        {badges.length === 0 ? (
          <span className="text-xs text-slate-500">Sin filtros adicionales (solo fecha).</span>
        ) : (
          badges.map((b) => (
            <span
              key={`${b.key}-${b.value || b.label}`}
              className="inline-flex items-center gap-1.5 rounded-full bg-blue-500/12 px-2.5 py-0.5 text-xs font-semibold text-blue-600 dark:text-blue-300"
            >
              <span>{b.label}</span>
              <button
                type="button"
                onClick={() => onChange(model.withRemovedBadge(b.key, b.value), true)}
                className="cursor-pointer hover:opacity-70"
                title="Quitar filtro"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))
        )}
      </div>
    </Card>
  );
}

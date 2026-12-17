import { RefreshCw } from "lucide-react";
import { FormatService } from "../../services/FormatService";
import type { StatsResponse } from "../../types/api";
import { Card } from "../ui/Card";

interface ChartsViewProps {
  stats: StatsResponse | null;
  onRefresh: () => void;
}

const SEGMENTS = [
  { key: "ANULADO", label: "Anulados", color: "#10b981" },
  { key: "REVISION_MANUAL", label: "Revisión", color: "#f59e0b" },
  { key: "RECHAZADO", label: "Rechazados", color: "#ef4444" },
  { key: "DUPLICADO", label: "Duplicados", color: "#8b5cf6" },
  { key: "ERROR", label: "Error", color: "#f43f5e" },
];

export function ChartsView({ stats, onRefresh }: ChartsViewProps) {
  const byEstado = stats?.by_estado || {};
  const total = Number(stats?.total || 0);
  const sum = SEGMENTS.reduce((acc, s) => acc + Number(byEstado[s.key] || 0), 0);
  const r = 46;
  const c = 2 * Math.PI * r;
  let offset = 0;

  const days = stats?.daily_7d || [];
  const maxDayTotal = Math.max(1, ...days.map((d) => Number(d.total || 0)));

  const zones = [
    { code: "39628", name: "SERVIRED" },
    { code: "39627", name: "MULTIRED" },
  ];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card
          title="Distribución por estado"
          actions={
            <button type="button" onClick={onRefresh} className="btn-ui">
              <RefreshCw className="h-3.5 w-3.5" /> Actualizar
            </button>
          }
        >
          <div className="flex flex-wrap items-center justify-center gap-6 py-3">
            <svg width="136" height="136" viewBox="0 0 120 120" aria-label="Distribución por estado">
              {sum > 0 ? (
                SEGMENTS.map((seg) => {
                  const val = Number(byEstado[seg.key] || 0);
                  if (!val) return null;
                  const len = (val / sum) * c;
                  const currentOffset = offset;
                  offset += len;
                  return (
                    <circle
                      key={seg.key}
                      cx="60"
                      cy="60"
                      r={r}
                      fill="transparent"
                      stroke={seg.color}
                      strokeWidth="15"
                      strokeDasharray={`${len.toFixed(2)} ${c.toFixed(2)}`}
                      strokeDashoffset={(-currentOffset).toFixed(2)}
                      transform="rotate(-90 60 60)"
                    />
                  );
                })
              ) : (
                <circle cx="60" cy="60" r={r} fill="transparent" stroke="rgba(148,163,184,0.22)" strokeWidth="15" />
              )}
              <text x="60" y="57" textAnchor="middle" fill="currentColor" fontSize="18" fontWeight="800">
                {total}
              </text>
              <text x="60" y="72" textAnchor="middle" fill="#94a3b8" fontSize="10">
                total
              </text>
            </svg>

            <div className="min-w-44 flex-1 space-y-2">
              {SEGMENTS.map((seg) => (
                <div key={seg.key} className="flex items-center justify-between text-xs">
                  <span className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ background: seg.color }} />
                    {seg.label}
                  </span>
                  <strong className="font-bold">{Number(byEstado[seg.key] || 0)}</strong>
                </div>
              ))}
            </div>
          </div>
        </Card>

        <Card
          title="Actividad últimos 7 días"
          actions={
            <div className="flex items-center gap-3 text-xs text-slate-500">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-emerald-500" /> Anulados
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-amber-500" /> Fallos
              </span>
            </div>
          }
        >
          {days.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-500">Sin actividad en los últimos 7 días.</div>
          ) : (
            <div className="overflow-x-auto">
              <svg viewBox="0 0 420 152" className="w-full min-w-[320px]">
                {days.map((d, i) => {
                  const anul = Number(d.anulados || 0);
                  const fail = Number(d.fallos || 0);
                  const plotH = 114;
                  const slotW = 420 / days.length;
                  const barW = Math.min(28, slotW * 0.56);
                  const anulH = (anul / maxDayTotal) * plotH;
                  const failH = (fail / maxDayTotal) * plotH;
                  const x = i * slotW + (slotW - barW) / 2;
                  const yAnul = 12 + plotH - anulH;
                  const yFail = yAnul - failH;
                  return (
                    <g key={d.day}>
                      <title>
                        {`${d.day}: ${anul} anulados (${FormatService.money(d.valor_anulado)}), ${fail} fallos`}
                      </title>
                      {failH > 0 && <rect x={x} y={yFail} width={barW} height={failH} rx={3} fill="#f59e0b" />}
                      {anulH > 0 && <rect x={x} y={yAnul} width={barW} height={anulH} rx={3} fill="#10b981" />}
                      <text x={x + barW / 2} y={144} textAnchor="middle" fill="#94a3b8" fontSize="10">
                        {String(d.day || "").slice(5)}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          )}
        </Card>
      </div>

      <Card title="Desglose por Zona">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {zones.map((z) => {
            const info = stats?.by_zona?.[z.code] || { total: 0, anulados: 0, valor_anulado: 0 };
            const todayInfo = stats?.today_by_zona?.[z.code] || { total: 0, anulados: 0, valor_anulado: 0 };
            const pct = info.total > 0 ? Math.round((info.anulados / info.total) * 100) : 0;
            return (
              <div
                key={z.code}
                className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/60"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-bold text-slate-900 dark:text-white">
                    {z.code} · {z.name}
                  </span>
                  <span className="text-xs font-semibold text-emerald-600 dark:text-emerald-400">
                    {pct}% éxito
                  </span>
                </div>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-emerald-500 to-sky-500 transition-all"
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <div className="mt-3 flex flex-wrap justify-between gap-2 text-xs text-slate-500">
                  <span>
                    Histórico: <strong>{info.anulados}</strong> / {info.total} · {FormatService.money(info.valor_anulado)}
                  </span>
                  <span>
                    Hoy: <strong>{todayInfo.anulados}</strong> · {FormatService.money(todayInfo.valor_anulado)}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}

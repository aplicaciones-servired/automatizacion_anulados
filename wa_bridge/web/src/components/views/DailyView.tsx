import { AlertTriangle, CheckCircle2, DollarSign, Download, Layers } from "lucide-react";
import { useEffect, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { FormatService } from "../../services/FormatService";
import type { DailyReportResponse } from "../../types/api";
import { Card } from "../ui/Card";
import { KpiCard } from "../ui/KpiCard";
import { CopyCodeButton, StatusBadge } from "../ui/StatusBadge";

interface DailyViewProps {
  api: DashboardApiService;
  active: boolean;
  onOpenRecord: (id: number) => void;
  onNotify: (msg: string, kind?: "info" | "ok" | "warn" | "err") => void;
}

export function DailyView({ api, active, onOpenRecord, onNotify }: DailyViewProps) {
  const todayIso = FormatService.toLocalIsoDate(new Date());
  const [preset, setPreset] = useState("today");
  const [from, setFrom] = useState(todayIso);
  const [to, setTo] = useState(todayIso);
  const [zona, setZona] = useState("");
  const [report, setReport] = useState<DailyReportResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const load = async (f = from, t = to, z = zona) => {
    setLoading(true);
    try {
      const data = await api.getDailyReport({ from: f, to: t, zona: z });
      setReport(data);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (active) void load();
  }, [active]);

  const applyPreset = (p: string) => {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    let f = today;
    let t = today;
    if (p === "yesterday") {
      f = FormatService.addDays(today, -1);
      t = FormatService.addDays(today, -1);
    } else if (p === "7d") {
      f = FormatService.addDays(today, -6);
    } else if (p === "30d") {
      f = FormatService.addDays(today, -29);
    } else if (p === "month") {
      f = new Date(today.getFullYear(), today.getMonth(), 1);
    }
    const fIso = FormatService.toLocalIsoDate(f);
    const tIso = FormatService.toLocalIsoDate(t);
    setPreset(p);
    setFrom(fIso);
    setTo(tIso);
    void load(fIso, tIso, zona);
  };

  const s = report?.summary;
  const avg = s && s.anulados > 0 ? s.valor_anulado / s.anulados : 0;
  const rate = s && s.total > 0 ? Math.round((s.anulados / s.total) * 100) : 0;
  const fallos = (s?.revision || 0) + (s?.rechazados || 0) + (s?.errores || 0);
  const zServ = s?.by_zona?.["39628"] || { total: 0, anulados: 0, valor_anulado: 0 };
  const zMult = s?.by_zona?.["39627"] || { total: 0, anulados: 0, valor_anulado: 0 };

  return (
    <div className="space-y-4">
      <Card
        title="Resumen y valor anulado por día"
        subtitle="Consulta el valor anulado, cantidad de formularios, motivos y solicitudes por rango de fechas."
        actions={
          <button
            type="button"
            onClick={() => {
              const qs = new URLSearchParams({ from, to, zona });
              window.location.href = `/api/reports/daily.csv?${qs.toString()}`;
            }}
            className="btn-ok-ui"
          >
            <Download className="h-3.5 w-3.5" /> Exportar CSV
          </button>
        }
      >
        <div className="mb-3 flex flex-wrap gap-1.5">
          {[
            { id: "today", label: "Hoy" },
            { id: "yesterday", label: "Ayer" },
            { id: "7d", label: "Últimos 7 días" },
            { id: "30d", label: "Últimos 30 días" },
            { id: "month", label: "Este mes" },
          ].map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => applyPreset(p.id)}
              className={`rounded-full border px-3 py-1 text-xs font-semibold cursor-pointer ${
                preset === p.id
                  ? "border-blue-500/40 bg-blue-500/15 text-blue-600 dark:text-blue-400"
                  : "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-slate-500">Desde</label>
            <input
              type="date"
              className="input-ui w-40"
              value={from}
              onChange={(e) => {
                setPreset("");
                setFrom(e.target.value);
              }}
            />
          </div>
          <div className="flex items-center gap-2">
            <label className="text-xs font-semibold text-slate-500">Hasta</label>
            <input
              type="date"
              className="input-ui w-40"
              value={to}
              onChange={(e) => {
                setPreset("");
                setTo(e.target.value);
              }}
            />
          </div>
          <select
            className="input-ui w-48"
            value={zona}
            onChange={(e) => {
              const nextZ = e.target.value;
              setZona(nextZ);
              void load(from, to, nextZ);
            }}
          >
            <option value="">Todas las zonas</option>
            <option value="39628">39628 · SERVIRED</option>
            <option value="39627">39627 · MULTIRED</option>
          </select>
          <button type="button" disabled={loading} onClick={() => void load()} className="btn-primary-ui">
            {loading ? "Consultando..." : "Consultar"}
          </button>
          <span className="ml-auto text-xs text-slate-500">
            {report ? (report.date_from === report.date_to ? `Fecha: ${report.date_from}` : `${report.date_from} a ${report.date_to}`) : "—"}
          </span>
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Valor anulado"
          value={FormatService.money(s?.valor_anulado)}
          sub={`Promedio: ${FormatService.money(Math.round(avg))}`}
          icon={<DollarSign className="h-4 w-4" />}
          tone="emerald"
        />
        <KpiCard
          label="Anulados"
          value={s?.anulados || 0}
          sub={`${s?.total || 0} recibidas · Éxito: ${rate}%`}
          icon={<CheckCircle2 className="h-4 w-4" />}
          tone="emerald"
        />
        <KpiCard
          label="Fallos / Revisión"
          value={fallos}
          sub={`${s?.revision || 0} revisión · ${s?.rechazados || 0} rechazados · ${s?.errores || 0} error`}
          icon={<AlertTriangle className="h-4 w-4" />}
          tone="amber"
        />
        <KpiCard
          label="Por empresa"
          value={`SERVIRED: ${FormatService.money(zServ.valor_anulado)}`}
          sub={`MULTIRED: ${FormatService.money(zMult.valor_anulado)} (${zMult.anulados || 0})`}
          icon={<Layers className="h-4 w-4" />}
          tone="violet"
        />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title="Detalle por día" subtitle='Clic en "Ver día" para enfocar un día'>
          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
                <tr>
                  <th className="px-3 py-2">Fecha</th>
                  <th className="px-3 py-2">Anulados</th>
                  <th className="px-3 py-2">Valor</th>
                  <th className="px-3 py-2">SERVIRED</th>
                  <th className="px-3 py-2">MULTIRED</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {report?.days?.length ? (
                  report.days.map((d) => (
                    <tr key={d.day} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="px-3 py-2 font-mono font-bold">{d.day}</td>
                      <td className="px-3 py-2">
                        {d.anulados} / {d.total}
                      </td>
                      <td className="px-3 py-2 font-bold">{FormatService.money(d.valor_anulado)}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{FormatService.money(d.servired_valor)}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{FormatService.money(d.multired_valor)}</td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          onClick={() => {
                            setPreset("");
                            setFrom(d.day);
                            setTo(d.day);
                            void load(d.day, d.day, zona);
                          }}
                          className="btn-ui px-2 py-1 text-[11px]"
                        >
                          Ver día
                        </button>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                      Sin solicitudes en el periodo seleccionado.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>

        <Card title="Desglose por motivo (anulados)">
          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
                <tr>
                  <th className="px-3 py-2">Motivo</th>
                  <th className="px-3 py-2">Cantidad</th>
                  <th className="px-3 py-2">Valor anulado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {report?.by_motivo?.length ? (
                  report.by_motivo.map((m) => (
                    <tr key={m.motivo}>
                      <td className="px-3 py-2 font-bold">{m.motivo}</td>
                      <td className="px-3 py-2">{m.anulados}</td>
                      <td className="px-3 py-2 font-bold">{FormatService.money(m.valor_anulado)}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={3} className="px-4 py-8 text-center text-slate-500">
                      Sin anulaciones en este periodo.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      <Card
        title="Solicitudes del periodo"
        actions={<span className="text-xs text-slate-500">{report?.records?.length || 0} registros</span>}
      >
        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
              <tr>
                <th className="px-3 py-2">ID</th>
                <th className="px-3 py-2">Fecha</th>
                <th className="px-3 py-2">Empresa</th>
                <th className="px-3 py-2">Formulario</th>
                <th className="px-3 py-2">Motivo</th>
                <th className="px-3 py-2">Valor</th>
                <th className="px-3 py-2">Estado</th>
                <th className="px-3 py-2">Código</th>
                <th className="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {report?.records?.length ? (
                report.records.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="px-3 py-2 font-mono text-slate-400">#{r.id}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{FormatService.dateTime(r.created_at)}</td>
                    <td className="px-3 py-2">{FormatService.zonaLabel(r.zona)}</td>
                    <td className="px-3 py-2 font-mono">
                      {r.serie || "—"} · {r.numero || "—"}
                    </td>
                    <td className="px-3 py-2">{r.motivo || "—"}</td>
                    <td className="px-3 py-2 font-semibold">{FormatService.money(r.valor)}</td>
                    <td className="px-3 py-2">
                      <StatusBadge estado={r.estado} />
                    </td>
                    <td className="px-3 py-2">
                      <CopyCodeButton code={r.codigo_generado} onCopied={(c) => onNotify(`Copiado: ${c}`, "ok")} />
                    </td>
                    <td className="px-3 py-2">
                      <button type="button" onClick={() => onOpenRecord(r.id)} className="btn-primary-ui px-2.5 py-1">
                        Ver
                      </button>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                    No hay solicitudes en este periodo.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

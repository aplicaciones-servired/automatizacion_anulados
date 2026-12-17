import { AlertTriangle, CheckCircle2, DollarSign, Sigma } from "lucide-react";
import { FormatService } from "../../services/FormatService";
import type { BotStatus, RecordItem, StatsResponse } from "../../types/api";
import { Card } from "../ui/Card";
import { KpiCard } from "../ui/KpiCard";
import { CopyCodeButton, StatusBadge } from "../ui/StatusBadge";

interface PanelViewProps {
  status: BotStatus | null;
  stats: StatsResponse | null;
  recent: RecordItem[];
  learningSummaryText: string;
  onNavigateRecords: (estado?: string) => void;
  onOpenRecord: (id: number) => void;
  onNotify: (msg: string, kind?: "info" | "ok" | "warn" | "err") => void;
}

export function PanelView({
  status,
  stats,
  recent,
  learningSummaryText,
  onNavigateRecords,
  onOpenRecord,
  onNotify,
}: PanelViewProps) {
  const tBy = stats?.today_by_estado || {};
  const todayAnulados = Number(tBy.ANULADO || 0);
  const todayRev = Number(tBy.REVISION_MANUAL || 0);
  const todayRech = Number(tBy.RECHAZADO || 0);
  const todayErr = Number(tBy.ERROR || 0);
  const todayTotal = Number(stats?.today_total || 0);
  const rate = todayTotal > 0 ? Math.round((todayAnulados / todayTotal) * 100) : 0;
  const totalAnulados = Number((stats?.by_estado || {}).ANULADO || 0);
  const pendingCount = Number(stats?.pending_count || 0);

  const s = String(status?.status || "starting").toLowerCase();
  const isBusy = Boolean(status?.current_item || (status?.queue_length || 0) > 0);
  const groups = Array.isArray(status?.monitored_groups) ? status.monitored_groups : [];

  return (
    <div className="space-y-4">
      {isBusy && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-blue-500/35 bg-gradient-to-r from-blue-500/12 to-sky-500/8 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-blue-500/30 border-t-blue-500" />
            <div>
              <div className="text-sm font-bold text-slate-900 dark:text-white">
                {status?.current_item?.grupo
                  ? `Procesando foto de ${status.current_item.grupo}`
                  : "Procesando cola de mensajes..."}
              </div>
              <div className="text-xs text-slate-500 dark:text-slate-400">
                {[
                  status?.current_item?.zona ? FormatService.zonaLabel(status.current_item.zona) : "",
                  status?.current_item?.remitente || "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </div>
            </div>
          </div>
          <span className="rounded-full border border-blue-500/30 bg-blue-500/15 px-3 py-1 text-xs font-bold text-blue-600 dark:text-blue-300">
            Cola: {status?.queue_length || 0}
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Anulados hoy"
          value={todayAnulados}
          sub={`${FormatService.money(stats?.valor_anulado_hoy)} · Éxito: ${rate}%`}
          icon={<CheckCircle2 className="h-4 w-4" />}
          tone="emerald"
        />
        <KpiCard
          label="Revisión / Fallos hoy"
          value={todayRev + todayRech + todayErr}
          sub={`${todayRev} revisión · ${todayRech} rechazados · ${todayErr} error`}
          icon={<AlertTriangle className="h-4 w-4" />}
          tone="amber"
        />
        <KpiCard
          label="Total histórico"
          value={Number(stats?.total || 0).toLocaleString("es-CO")}
          sub={`${totalAnulados.toLocaleString("es-CO")} anulados acumulados`}
          icon={<Sigma className="h-4 w-4" />}
          tone="blue"
        />
        <KpiCard
          label="Valor anulado total"
          value={FormatService.money(stats?.valor_anulado_total)}
          sub={learningSummaryText}
          icon={<DollarSign className="h-4 w-4" />}
          tone="violet"
        />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
        <Card
          title="Conexión WhatsApp"
          actions={
            <span className="text-xs text-slate-500">
              {status?.qr_updated_at ? `Actualizado: ${FormatService.shortTime(status.qr_updated_at)}` : "—"}
            </span>
          }
        >
          <div className="flex min-h-60 items-center justify-center rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700">
            {status?.qr_svg ? (
              <div className="w-56" dangerouslySetInnerHTML={{ __html: status.qr_svg }} />
            ) : s === "ready" || s === "authenticated" ? (
              <div className="text-center text-slate-900">
                <div className="mx-auto mb-2.5 flex h-14 w-14 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-600">
                  <CheckCircle2 className="h-7 w-7" />
                </div>
                <div className="text-sm font-bold">Sesión vinculada</div>
                <div className="mt-1 text-xs text-slate-500">WhatsApp Web conectado y escuchando grupos</div>
              </div>
            ) : (
              <span className="text-xs text-slate-500">Estado actual: {s}. Esperando código QR...</span>
            )}
          </div>

          {status?.last_error && (
            <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-300">
              Último error: {status.last_error}
            </div>
          )}

          <div className="mt-4">
            <div className="mb-2 text-xs font-semibold text-slate-500 dark:text-slate-400">Grupos monitoreados</div>
            <div className="space-y-2">
              {groups.length ? (
                groups.map((g) => (
                  <div
                    key={`${g.zona}-${g.name}`}
                    className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs dark:border-slate-800 dark:bg-slate-950/60"
                  >
                    <span className="font-semibold text-slate-800 dark:text-slate-200">{g.name}</span>
                    <span className="rounded-full bg-blue-500/12 px-2 py-0.5 text-[11px] font-bold text-blue-600 dark:text-blue-400">
                      {FormatService.zonaLabel(g.zona)}
                    </span>
                  </div>
                ))
              ) : (
                <div className="text-xs text-slate-500">Sin grupos resueltos todavía</div>
              )}
            </div>
          </div>
        </Card>

        <Card
          title="Últimas solicitudes procesadas"
          actions={
            <>
              {pendingCount > 0 && (
                <button type="button" onClick={() => onNavigateRecords("PENDIENTES")} className="btn-warn-ui">
                  Pendientes ({pendingCount})
                </button>
              )}
              <button type="button" onClick={() => onNavigateRecords("")} className="btn-ui">
                Ver todas →
              </button>
            </>
          }
        >
          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
                <tr>
                  <th className="px-3 py-2.5">Hora</th>
                  <th className="px-3 py-2.5">Empresa</th>
                  <th className="px-3 py-2.5">Formulario</th>
                  <th className="px-3 py-2.5">Motivo</th>
                  <th className="px-3 py-2.5">Valor</th>
                  <th className="px-3 py-2.5">Estado</th>
                  <th className="px-3 py-2.5">Código</th>
                  <th className="px-3 py-2.5"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {recent.length ? (
                  recent.map((r) => (
                    <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="px-3 py-2.5 font-mono whitespace-nowrap">
                        {FormatService.shortTime(r.created_at)}
                      </td>
                      <td className="px-3 py-2.5 font-semibold">{FormatService.zonaLabel(r.zona)}</td>
                      <td className="px-3 py-2.5 font-mono">
                        {r.serie || "—"} · {r.numero || "—"}
                      </td>
                      <td className="px-3 py-2.5">{r.motivo || "—"}</td>
                      <td className="px-3 py-2.5 whitespace-nowrap font-semibold">{FormatService.money(r.valor)}</td>
                      <td className="px-3 py-2.5">
                        <StatusBadge estado={r.estado} />
                      </td>
                      <td className="px-3 py-2.5">
                        <CopyCodeButton code={r.codigo_generado} onCopied={(c) => onNotify(`Copiado: ${c}`, "ok")} />
                      </td>
                      <td className="px-3 py-2.5">
                        <button type="button" onClick={() => onOpenRecord(r.id)} className="btn-primary-ui px-2.5 py-1">
                          Ver
                        </button>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                      No hay solicitudes recientes todavía.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}

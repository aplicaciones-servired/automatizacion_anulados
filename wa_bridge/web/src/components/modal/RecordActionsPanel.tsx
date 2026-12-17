import { useState } from "react";
import { VALID_MOTIVOS, VALID_NOTAS, VALID_SERIES, type ManualAnnulPayload, type RecordItem } from "../../types/api";

interface RecordActionsPanelProps {
  record: RecordItem;
  onResolveToggle: (resolved: boolean) => Promise<void>;
  onReprocess: (texto: string, sendWa: boolean) => Promise<void>;
  onManualAnnul: (payload: ManualAnnulPayload) => Promise<void>;
}

export function RecordActionsPanel({
  record,
  onResolveToggle,
  onReprocess,
  onManualAnnul,
}: RecordActionsPanelProps) {
  const estadoUpper = String(record.estado || "").toUpperCase();
  const isPending = estadoUpper === "REVISION_MANUAL" || estadoUpper === "ERROR";
  const isResolved = Boolean(record.resuelto_at);

  const [reprocessText, setReprocessText] = useState(record.texto_mensaje || "");
  const [sendWa, setSendWa] = useState(true);
  const [serie, setSerie] = useState(
    VALID_SERIES.includes(String(record.serie || "").toUpperCase()) ? String(record.serie).toUpperCase() : "G1S"
  );
  const [numero, setNumero] = useState(record.numero || "");
  const [valorFoto, setValorFoto] = useState(record.valor ? String(Math.round(Number(record.valor))) : "");
  const [motivo, setMotivo] = useState(
    VALID_MOTIVOS.includes(String(record.motivo || "").toUpperCase()) ? String(record.motivo).toUpperCase() : "MAL IMPRESO"
  );
  const [nota, setNota] = useState(record.nota && VALID_NOTAS.includes(record.nota) ? record.nota : VALID_NOTAS[0]);
  const [obs, setObs] = useState(record.observaciones || "");
  const [busy, setBusy] = useState(false);

  if (estadoUpper === "ANULADO") return null;

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-950/60">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-800 dark:text-slate-200">Gestionar solicitud</span>
        {(isPending || isResolved) && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void run(() => onResolveToggle(!isResolved))}
            className={isResolved ? "btn-warn-ui" : "btn-ok-ui"}
          >
            {isResolved ? "Reabrir pendiente" : "Marcar como resuelto"}
          </button>
        )}
      </div>

      <div className="space-y-3">
        <div>
          <label className="mb-1 block text-[11px] font-semibold text-slate-500">
            Texto para reintentar con Gemini (opcional)
          </label>
          <div className="flex flex-wrap gap-2">
            <input
              className="input-ui flex-1"
              value={reprocessText}
              onChange={(e) => setReprocessText(e.target.value)}
              placeholder="Ej: se acabo el rollo, error de loteria..."
            />
            <button
              type="button"
              disabled={busy || !record.foto_name}
              onClick={() => void run(() => onReprocess(reprocessText, sendWa))}
              className="btn-primary-ui"
              title={record.foto_name ? "" : "No hay foto archivada en disco"}
            >
              Reprocesar con Gemini
            </button>
          </div>
        </div>

        <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
          <input type="checkbox" checked={sendWa} onChange={(e) => setSendWa(e.target.checked)} />
          Responder resultado en el grupo de WhatsApp
        </label>

        <details open={isPending}>
          <summary className="cursor-pointer text-xs font-semibold text-slate-700 dark:text-slate-300">
            Corregir datos y anular manualmente
          </summary>
          <div className="mt-2.5 space-y-2.5">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Serie</label>
                <select className="input-ui" value={serie} onChange={(e) => setSerie(e.target.value)}>
                  {VALID_SERIES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Número (10 dígitos)</label>
                <input className="input-ui font-mono" value={numero} onChange={(e) => setNumero(e.target.value)} />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Valor foto (opcional)</label>
                <input
                  type="number"
                  min={0}
                  step={100}
                  className="input-ui font-mono"
                  value={valorFoto}
                  onChange={(e) => setValorFoto(e.target.value)}
                  placeholder="Vacío = valor BD"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Motivo</label>
                <select className="input-ui" value={motivo} onChange={(e) => setMotivo(e.target.value)}>
                  {VALID_MOTIVOS.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Nota / Causal</label>
                <select className="input-ui" value={nota} onChange={(e) => setNota(e.target.value)}>
                  {VALID_NOTAS.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-[11px] font-semibold text-slate-500">Observaciones / PDV</label>
              <input className="input-ui" value={obs} onChange={(e) => setObs(e.target.value)} />
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void run(() =>
                    onManualAnnul({
                      serie,
                      numero: numero.trim(),
                      motivo,
                      nota,
                      observaciones: obs.trim(),
                      valor_foto: valorFoto.trim() ? Number(valorFoto) : null,
                      send_wa_reply: sendWa,
                    })
                  )
                }
                className="btn-ok-ui"
              >
                Anular con datos corregidos
              </button>
            </div>
          </div>
        </details>
      </div>
    </div>
  );
}

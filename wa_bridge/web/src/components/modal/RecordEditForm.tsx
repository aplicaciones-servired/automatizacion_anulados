import { useState } from "react";
import {
  VALID_ESTADOS,
  VALID_MOTIVOS,
  VALID_NOTAS,
  VALID_SERIES,
  type RecordItem,
  type UpdateRecordPayload,
} from "../../types/api";

interface RecordEditFormProps {
  record: RecordItem;
  defaultOpen?: boolean;
  onSave: (payload: UpdateRecordPayload) => Promise<void>;
}

export function RecordEditForm({ record, defaultOpen = false, onSave }: RecordEditFormProps) {
  const [zona, setZona] = useState(record.zona || "39628");
  const [estado, setEstado] = useState(String(record.estado || "").toUpperCase());
  const [codigo, setCodigo] = useState(record.codigo_generado || "");
  const [serie, setSerie] = useState(String(record.serie || "").toUpperCase());
  const [numero, setNumero] = useState(record.numero || "");
  const [valor, setValor] = useState(
    record.valor !== undefined && record.valor !== null ? String(Math.round(Number(record.valor))) : ""
  );
  const [motivo, setMotivo] = useState(String(record.motivo || "").toUpperCase());
  const [nota, setNota] = useState(record.nota || "");
  const [observaciones, setObservaciones] = useState(record.observaciones || "");
  const [remitente, setRemitente] = useState(record.remitente || "");
  const [textoMensaje, setTextoMensaje] = useState(record.texto_mensaje || "");
  const [detalle, setDetalle] = useState(record.detalle || "");
  const [syncDb, setSyncDb] = useState(
    String(record.estado || "").toUpperCase() === "ANULADO" && /^\d+$/.test(String(record.codigo_generado || "").trim())
  );
  const [saving, setSaving] = useState(false);

  const canSyncDb = estado === "ANULADO" && /^\d+$/.test(codigo.trim());

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave({
        zona,
        estado,
        codigo_generado: codigo.trim(),
        serie,
        numero: numero.trim(),
        valor: valor.trim() === "" ? null : Number(valor),
        motivo,
        nota,
        observaciones: observaciones.trim(),
        remitente: remitente.trim(),
        texto_mensaje: textoMensaje.trim(),
        detalle: detalle.trim(),
        sync_db: canSyncDb ? syncDb : false,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <details
      open={defaultOpen}
      className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-950/60"
    >
      <summary className="cursor-pointer text-xs font-bold text-slate-800 dark:text-slate-200">
        Editar registro
      </summary>

      <div className="mt-3 space-y-2.5">
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Empresa / Zona</label>
            <select className="input-ui" value={zona} onChange={(e) => setZona(e.target.value)}>
              <option value="39628">SERVIRED (39628)</option>
              <option value="39627">MULTIRED (39627)</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Estado</label>
            <select className="input-ui" value={estado} onChange={(e) => setEstado(e.target.value)}>
              {Array.from(new Set([...(estado ? [estado] : []), ...VALID_ESTADOS])).map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Código generado</label>
            <input
              className="input-ui font-mono"
              value={codigo}
              onChange={(e) => setCodigo(e.target.value)}
              placeholder="Ej: 28003"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Serie</label>
            <select className="input-ui" value={serie} onChange={(e) => setSerie(e.target.value)}>
              <option value="">—</option>
              {Array.from(new Set([...(serie ? [serie] : []), ...VALID_SERIES])).map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Número</label>
            <input className="input-ui font-mono" value={numero} onChange={(e) => setNumero(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Valor ($)</label>
            <input
              type="number"
              min={0}
              step={100}
              className="input-ui font-mono"
              value={valor}
              onChange={(e) => setValor(e.target.value)}
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Motivo</label>
            <select className="input-ui" value={motivo} onChange={(e) => setMotivo(e.target.value)}>
              <option value="">— Sin motivo —</option>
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
              <option value="">— Sin causal —</option>
              {VALID_NOTAS.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Observaciones / PDV</label>
            <input className="input-ui" value={observaciones} onChange={(e) => setObservaciones(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-[11px] font-semibold text-slate-500">Solicitante</label>
            <input className="input-ui" value={remitente} onChange={(e) => setRemitente(e.target.value)} />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-semibold text-slate-500">Texto WhatsApp</label>
          <input className="input-ui" value={textoMensaje} onChange={(e) => setTextoMensaje(e.target.value)} />
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-semibold text-slate-500">Detalle técnico</label>
          <textarea className="input-ui" rows={2} value={detalle} onChange={(e) => setDetalle(e.target.value)} />
        </div>

        {canSyncDb && (
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input type="checkbox" checked={syncDb} onChange={(e) => setSyncDb(e.target.checked)} />
            Sincronizar Motivo, Causal y Observaciones en BD Control de Anulados (MySQL)
          </label>
        )}

        <div className="flex justify-end">
          <button type="button" disabled={saving} onClick={() => void handleSave()} className="btn-primary-ui">
            {saving ? "Guardando..." : "Guardar cambios"}
          </button>
        </div>
      </div>
    </details>
  );
}

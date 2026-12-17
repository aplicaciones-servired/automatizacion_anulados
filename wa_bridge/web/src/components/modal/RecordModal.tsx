import { X } from "lucide-react";
import { useEffect, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { FormatService } from "../../services/FormatService";
import type { CatalogItem, RecordItem, ToastKind } from "../../types/api";
import { CopyCodeButton, StatusBadge } from "../ui/StatusBadge";
import { RecordActionsPanel } from "./RecordActionsPanel";
import { RecordEditForm } from "./RecordEditForm";

interface RecordModalProps {
  api: DashboardApiService;
  recordId: number | null;
  openEdit?: boolean;
  onClose: () => void;
  onNotify: (msg: string, kind?: ToastKind) => void;
  onRecordChanged: () => Promise<void>;
  onLearningCreated: () => Promise<void>;
}

export function RecordModal({
  api,
  recordId,
  openEdit = false,
  onClose,
  onNotify,
  onRecordChanged,
  onLearningCreated,
}: RecordModalProps) {
  const [record, setRecord] = useState<RecordItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [zoomSrc, setZoomSrc] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);
  const [teachTipo, setTeachTipo] = useState("instruccion");
  const [teachPatron, setTeachPatron] = useState("");
  const [teachValor, setTeachValor] = useState("");

  useEffect(() => {
    if (recordId === null) {
      setRecord(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    void api
      .getRecord(recordId)
      .then((rec) => {
        if (cancelled) return;
        setRecord(rec);
        setTeachPatron(rec.texto_mensaje || rec.observaciones || "");
      })
      .catch((err) => {
        if (!cancelled) onNotify(err instanceof Error ? err.message : String(err), "err");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [recordId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (zoomSrc) setZoomSrc(null);
        else onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [zoomSrc, onClose]);

  useEffect(() => {
    if (teachTipo === "pdv_alias" && catalog.length === 0) {
      void api
        .getCatalog({ limit: 500 })
        .then((res) => setCatalog(res.items || []))
        .catch(() => undefined);
    }
  }, [teachTipo]);

  if (recordId === null) return null;

  const reloadCurrent = async () => {
    if (recordId === null) return;
    const fresh = await api.getRecord(recordId);
    setRecord(fresh);
  };

  const photoUrl = record?.foto_name ? `/api/photo/${encodeURIComponent(record.foto_name)}` : "";

  return (
    <>
      <div
        onClick={(e) => {
          if (e.target === e.currentTarget) onClose();
        }}
        className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm"
      >
        <div className="max-h-[92vh] w-full max-w-5xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-5 shadow-2xl dark:border-slate-700 dark:bg-slate-900">
          <div className="mb-4 flex items-center justify-between gap-3 border-b border-slate-200 pb-3 dark:border-slate-800">
            <h3 className="text-base font-bold text-slate-900 dark:text-white">
              {record ? `Solicitud #${record.id} · ${record.estado}` : `Cargando solicitud #${recordId}...`}
            </h3>
            <button type="button" onClick={onClose} className="btn-ui">
              <X className="h-4 w-4" /> Cerrar
            </button>
          </div>

          {loading || !record ? (
            <div className="py-12 text-center text-sm text-slate-500">Cargando detalle...</div>
          ) : (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-[320px_minmax(0,1fr)]">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-center dark:border-slate-800 dark:bg-slate-950">
                {photoUrl ? (
                  <>
                    <img
                      src={photoUrl}
                      alt="Foto del formulario"
                      onClick={() => setZoomSrc(photoUrl)}
                      className="mx-auto max-h-96 cursor-zoom-in rounded-lg object-contain"
                    />
                    <div className="mt-2 text-[11px] text-slate-500">Clic en la imagen para hacer zoom</div>
                  </>
                ) : (
                  <div className="py-16 text-xs text-slate-500">Sin imagen archivada</div>
                )}
              </div>

              <div className="space-y-4">
                <dl className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Estado</dt>
                    <dd className="mt-1">
                      <StatusBadge estado={record.estado} />
                    </dd>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Empresa / Grupo</dt>
                    <dd className="mt-1 text-xs font-semibold">
                      {FormatService.zonaLabel(record.zona)} · {record.grupo}
                    </dd>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Formulario</dt>
                    <dd className="mt-1 font-mono text-xs font-semibold">
                      {record.serie || "—"} · {record.numero || "—"}
                    </dd>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Código anulación</dt>
                    <dd className="mt-1">
                      <CopyCodeButton code={record.codigo_generado} onCopied={(c) => onNotify(`Copiado: ${c}`, "ok")} />
                    </dd>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Valor</dt>
                    <dd className="mt-1 text-xs font-bold">{FormatService.money(record.valor)}</dd>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Motivo / Causal</dt>
                    <dd className="mt-1 text-xs font-semibold">
                      {record.motivo || "—"} · {record.nota || "—"}
                    </dd>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 sm:col-span-2 dark:border-slate-800 dark:bg-slate-950/60">
                    <dt className="text-[10.5px] font-bold uppercase text-slate-500">Observaciones / Detalle</dt>
                    <dd className="mt-1 text-xs">
                      {record.observaciones || "—"} {record.detalle ? `· ${record.detalle}` : ""}
                    </dd>
                  </div>
                </dl>

                <RecordEditForm
                  key={`${record.id}-${record.estado}-${record.motivo}-${record.nota}`}
                  record={record}
                  defaultOpen={openEdit}
                  onSave={async (payload) => {
                    try {
                      const res = await api.updateRecord(record.id, payload);
                      onNotify(
                        res.db_synced && res.db_message ? `Registro actualizado · ${res.db_message}` : "Registro actualizado",
                        "ok"
                      );
                      await reloadCurrent();
                      await onRecordChanged();
                    } catch (err) {
                      onNotify(err instanceof Error ? err.message : String(err), "err");
                    }
                  }}
                />

                <RecordActionsPanel
                  record={record}
                  onResolveToggle={async (resolved) => {
                    try {
                      await api.resolveRecord(record.id, { resolved, nota: "Gestionado desde panel web" });
                      onNotify(resolved ? "Marcado como resuelto" : "Reabierto como pendiente", "ok");
                      await reloadCurrent();
                      await onRecordChanged();
                    } catch (err) {
                      onNotify(err instanceof Error ? err.message : String(err), "err");
                    }
                  }}
                  onReprocess={async (texto, sendWa) => {
                    try {
                      const res = await api.reprocessRecord(record.id, { texto_mensaje: texto, send_wa_reply: sendWa });
                      onNotify(`Reprocesado (${(res.outcomes || []).length} resultado/s)`, "ok");
                      await reloadCurrent();
                      await onRecordChanged();
                    } catch (err) {
                      onNotify(err instanceof Error ? err.message : String(err), "err");
                    }
                  }}
                  onManualAnnul={async (payload) => {
                    try {
                      const res = await api.manualAnnulRecord(record.id, payload);
                      onNotify(
                        res.outcome?.codigo_generado
                          ? `Anulado manualmente #${res.outcome.codigo_generado}`
                          : "Procesado",
                        "ok"
                      );
                      await reloadCurrent();
                      await onRecordChanged();
                    } catch (err) {
                      onNotify(err instanceof Error ? err.message : String(err), "err");
                    }
                  }}
                />

                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-950/60">
                  <div className="mb-2 text-xs font-bold text-slate-800 dark:text-slate-200">
                    Enseñar al bot desde este caso
                  </div>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <select className="input-ui" value={teachTipo} onChange={(e) => setTeachTipo(e.target.value)}>
                      <option value="instruccion">Instrucción para Gemini</option>
                      <option value="motivo_patron">Palabra clave → Motivo</option>
                      <option value="pdv_alias">Alias PDV → Código oficial</option>
                      <option value="ignorar_patron">Ignorar texto similar</option>
                    </select>
                    <input
                      className="input-ui"
                      value={teachPatron}
                      onChange={(e) => setTeachPatron(e.target.value)}
                      placeholder="Patrón o palabra clave"
                    />
                  </div>
                  <div className="mt-2 flex gap-2">
                    <input
                      className="input-ui flex-1"
                      list="modal-pdv-datalist"
                      value={teachValor}
                      onChange={(e) => setTeachValor(e.target.value)}
                      placeholder="Instrucción, motivo o código PDV..."
                    />
                    <datalist id="modal-pdv-datalist">
                      {catalog.map((c) => (
                        <option key={`${c.zona}-${c.codigo_pdv}`} value={c.codigo_pdv}>
                          {c.nombre_pdv}
                        </option>
                      ))}
                    </datalist>
                    <button
                      type="button"
                      onClick={() => {
                        void api
                          .createLearning({
                            tipo: teachTipo,
                            zona: record.zona,
                            patron: teachPatron.trim(),
                            valor_objetivo: teachValor.trim(),
                            etiqueta: `Desde solicitud #${record.id}`,
                            solicitud_id: record.id,
                          })
                          .then(async () => {
                            setTeachValor("");
                            onNotify("Enseñanza guardada", "ok");
                            await onLearningCreated();
                          })
                          .catch((err) => onNotify(err instanceof Error ? err.message : String(err), "err"));
                      }}
                      className="btn-primary-ui"
                    >
                      Guardar
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {zoomSrc && (
        <div
          onClick={() => setZoomSrc(null)}
          className="fixed inset-0 z-50 flex cursor-zoom-out items-center justify-center bg-slate-950/92 p-6"
        >
          <img src={zoomSrc} alt="Zoom" className="max-h-[90vh] max-w-[92vw] rounded-xl shadow-2xl" />
        </div>
      )}
    </>
  );
}

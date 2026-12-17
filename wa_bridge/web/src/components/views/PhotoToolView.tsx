import { FlaskConical, Play, Trash2, UploadCloud } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { FormatService } from "../../services/FormatService";
import type { ProcessOutcomeItem, ToastKind } from "../../types/api";
import { Card } from "../ui/Card";
import { StatusBadge } from "../ui/StatusBadge";

interface QueuedPhoto {
  id: number;
  name: string;
  dataUrl: string;
  sizeBytes: number;
}

interface PhotoResultEntry {
  photoName: string;
  dataUrl: string;
  simulate: boolean;
  replyText?: string;
  outcomes: ProcessOutcomeItem[];
  error?: string;
}

interface PhotoToolViewProps {
  api: DashboardApiService;
  active: boolean;
  onProcessed: () => Promise<void>;
  onNotify: (msg: string, kind?: ToastKind) => void;
}

export function PhotoToolView({ api, active, onProcessed, onNotify }: PhotoToolViewProps) {
  const [zona, setZona] = useState("39628");
  const [texto, setTexto] = useState("");
  const [queue, setQueue] = useState<QueuedPhoto[]>([]);
  const [results, setResults] = useState<PhotoResultEntry[]>([]);
  const [running, setRunning] = useState(false);
  const [zoomSrc, setZoomSrc] = useState<string | null>(null);
  const nextIdRef = useRef(1);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const readAsDataUrl = (file: File): Promise<string> =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error(`No se pudo leer ${file.name || "la imagen"}`));
      reader.readAsDataURL(file);
    });

  const addFiles = async (files: File[], prefix = "Imagen") => {
    const valid = files.filter((f) => f.type.startsWith("image/") || /\.(jpe?g|png|webp)$/i.test(f.name));
    if (valid.length === 0) {
      onNotify("Selecciona o pega archivos JPG, PNG o WEBP.", "warn");
      return;
    }
    const added: QueuedPhoto[] = [];
    for (const f of valid) {
      if (f.size > 12 * 1024 * 1024) {
        onNotify(`${f.name || prefix} supera 12 MB.`, "err");
        continue;
      }
      const dataUrl = await readAsDataUrl(f);
      const id = nextIdRef.current++;
      added.push({
        id,
        name: f.name && f.name !== "image.png" ? f.name : `${prefix} #${id}`,
        dataUrl,
        sizeBytes: f.size,
      });
    }
    if (added.length > 0) {
      setQueue((prev) => [...prev, ...added]);
      onNotify(`${added.length} imagen/es agregada(s).`, "ok");
    }
  };

  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if (!active || running) return;
      const items = Array.from(e.clipboardData?.items || []);
      const imgs = items
        .filter((it) => it.kind === "file" && it.type.startsWith("image/"))
        .map((it) => it.getAsFile())
        .filter((f): f is File => f !== null);
      if (imgs.length > 0) {
        e.preventDefault();
        void addFiles(imgs, "Captura pegada");
      }
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [active, running]);

  const processQueue = async (simulate: boolean) => {
    if (queue.length === 0 || running) return;
    setRunning(true);
    const snapshot = [...queue];
    const nextResults: PhotoResultEntry[] = [];
    for (const item of snapshot) {
      try {
        const res = await api.processWebPhoto({
          zona,
          texto_mensaje: texto.trim(),
          image_data_url: item.dataUrl,
          simulate,
        });
        nextResults.push({
          photoName: item.name,
          dataUrl: item.dataUrl,
          simulate,
          replyText: res.reply_text,
          outcomes: res.outcomes || [],
        });
      } catch (err) {
        nextResults.push({
          photoName: item.name,
          dataUrl: item.dataUrl,
          simulate,
          outcomes: [],
          error: err instanceof Error ? err.message : String(err),
        });
      }
    }
    setResults((prev) => [...nextResults, ...prev]);
    setQueue([]);
    setRunning(false);
    if (!simulate) await onProcessed();
    onNotify(simulate ? "Simulación completada" : "Procesamiento real completado", "ok");
  };

  return (
    <div className="space-y-4">
      <Card
        title="Probar o anular colilla desde imagen"
        subtitle="Arrastra fotos, selecciona archivos o presiona Ctrl + V."
        actions={
          <span className="rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-xs font-bold dark:border-slate-700 dark:bg-slate-800">
            {queue.length} en cola
          </span>
        }
      >
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">Empresa / Zona</label>
              <select className="input-ui" value={zona} onChange={(e) => setZona(e.target.value)}>
                <option value="39628">39628 · SERVIRED</option>
                <option value="39627">39627 · MULTIRED</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">Texto adicional (opcional)</label>
              <textarea
                rows={3}
                className="input-ui"
                value={texto}
                onChange={(e) => setTexto(e.target.value)}
                placeholder="Ej: se acabó el rollo, papel blanco, PDV 88..."
              />
            </div>
          </div>

          <div>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={(e) => {
                const files = Array.from(e.target.files || []);
                e.target.value = "";
                void addFiles(files);
              }}
            />
            <div
              role="button"
              tabIndex={0}
              onClick={() => !running && fileRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                void addFiles(Array.from(e.dataTransfer?.files || []));
              }}
              className="flex min-h-36 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-slate-300 bg-slate-50 p-6 text-center transition hover:border-blue-500 hover:bg-blue-500/5 dark:border-slate-700 dark:bg-slate-950/50"
            >
              <UploadCloud className="h-7 w-7 text-blue-500" />
              <div className="text-xs font-bold text-slate-700 dark:text-slate-200">
                Haz clic para subir, arrastra fotos o presiona Ctrl + V
              </div>
              <div className="text-[11px] text-slate-400">JPG, PNG o WEBP (máx. 12 MB c/u)</div>
            </div>
          </div>
        </div>

        {queue.length > 0 && (
          <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4 md:grid-cols-6">
            {queue.map((q) => (
              <div
                key={q.id}
                className="flex flex-col gap-1.5 rounded-xl border border-slate-200 bg-slate-50 p-2 dark:border-slate-800 dark:bg-slate-950"
              >
                <img
                  src={q.dataUrl}
                  alt={q.name}
                  onClick={() => setZoomSrc(q.dataUrl)}
                  className="h-24 w-full cursor-zoom-in rounded-lg object-cover"
                />
                <div className="flex items-center justify-between text-[10.5px] text-slate-500">
                  <span className="truncate">{q.name}</span>
                  <span>{Math.max(1, Math.round(q.sizeBytes / 1024))} KB</span>
                </div>
                <button
                  type="button"
                  disabled={running}
                  onClick={() => setQueue((prev) => prev.filter((item) => item.id !== q.id))}
                  className="btn-err-ui py-1 text-[11px]"
                >
                  Quitar
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button
            type="button"
            disabled={running || queue.length === 0}
            onClick={() => setQueue([])}
            className="btn-ui"
          >
            <Trash2 className="h-3.5 w-3.5" /> Limpiar cola
          </button>
          <button
            type="button"
            disabled={running || queue.length === 0}
            onClick={() => void processQueue(true)}
            className="btn-warn-ui"
          >
            <FlaskConical className="h-3.5 w-3.5" /> Simular (DRY_RUN)
          </button>
          <button
            type="button"
            disabled={running || queue.length === 0}
            onClick={() => void processQueue(false)}
            className="btn-primary-ui"
          >
            <Play className="h-3.5 w-3.5" /> Procesar y anular real
          </button>
        </div>
      </Card>

      {results.length > 0 && (
        <Card title="Resultados recientes">
          <div className="space-y-3">
            {results.map((res, idx) => (
              <div
                key={`${res.photoName}-${idx}`}
                className="flex flex-col gap-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60"
              >
                <div className="flex items-start gap-3">
                  <img
                    src={res.dataUrl}
                    alt={res.photoName}
                    onClick={() => setZoomSrc(res.dataUrl)}
                    className="h-16 w-16 shrink-0 cursor-zoom-in rounded-lg border border-slate-200 object-cover dark:border-slate-700"
                  />
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2 text-xs font-bold">
                      <span>{res.photoName}</span>
                      <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[10.5px] dark:bg-slate-800">
                        {res.simulate ? "SIMULACIÓN" : "REAL"}
                      </span>
                    </div>
                    {res.error ? (
                      <div className="text-xs font-semibold text-rose-500">{res.error}</div>
                    ) : (
                      res.outcomes.map((o, oIdx) => (
                        <div key={oIdx} className="flex flex-wrap items-center gap-2 text-xs">
                          <StatusBadge estado={o.estado} />
                          <span className="font-mono">
                            {o.serie || ""}
                            {o.numero || ""}
                          </span>
                          {o.valor != null && <span>{FormatService.money(o.valor)}</span>}
                          <span className="text-slate-500">{o.detalle}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
                {res.replyText && (
                  <pre className="whitespace-pre-wrap rounded-xl border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-900">
                    {res.replyText}
                  </pre>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {zoomSrc && (
        <div
          onClick={() => setZoomSrc(null)}
          className="fixed inset-0 z-50 flex cursor-zoom-out items-center justify-center bg-slate-950/92 p-6"
        >
          <img src={zoomSrc} alt="Zoom" className="max-h-[90vh] max-w-[92vw] rounded-xl" />
        </div>
      )}
    </div>
  );
}

import { Clock, Copy, Database, Eye, ScanSearch, Search, Trash2, UploadCloud, Zap } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { FormatService } from "../../services/FormatService";
import {
  VALID_MOTIVOS,
  VALID_NOTAS,
  VALID_SERIES,
  type DirectAnalyzeResponse,
  type DirectExtractedCandidate,
  type DirectLookupInfo,
  type ProcessOutcomeItem,
  type ToastKind,
} from "../../types/api";
import { Card } from "../ui/Card";
import { StatusBadge } from "../ui/StatusBadge";

interface DirectInsertViewProps {
  api: DashboardApiService;
  active: boolean;
  onInserted: () => Promise<void>;
  onOpenRecord: (id: number) => void;
  onNotify: (msg: string, kind?: ToastKind) => void;
}

type PillTone = "muted" | "info" | "ok" | "warn" | "err";

const PILL_CLASSES: Record<PillTone, string> = {
  muted: "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
  info: "bg-blue-500/15 text-blue-600 dark:text-blue-300",
  ok: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  warn: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  err: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
};

export function DirectInsertView({
  api,
  active,
  onInserted,
  onOpenRecord,
  onNotify,
}: DirectInsertViewProps) {
  const [zona, setZona] = useState("39628");
  const [serie, setSerie] = useState<string>(VALID_SERIES[0]);
  const [numero, setNumero] = useState("");
  const [motivo, setMotivo] = useState("");
  const [nota, setNota] = useState("");
  const [observaciones, setObservaciones] = useState("");
  const [fechaInsercion, setFechaInsercion] = useState("");
  const [horaInsercion, setHoraInsercion] = useState("");
  const [texto, setTexto] = useState("");
  const [autoRead, setAutoRead] = useState(true);

  const [photoDataUrl, setPhotoDataUrl] = useState("");
  const [photoLabel, setPhotoLabel] = useState("");
  const [serverFotoName, setServerFotoName] = useState("");
  const [candidates, setCandidates] = useState<DirectExtractedCandidate[]>([]);

  const [lookup, setLookup] = useState<DirectLookupInfo | null>(null);
  const [lookupError, setLookupError] = useState("");
  const [visionMotor, setVisionMotor] = useState("");
  const [visionExplicacion, setVisionExplicacion] = useState("");

  const [busy, setBusy] = useState(false);
  const [progressText, setProgressText] = useState("Listo");
  const [pill, setPill] = useState<{ text: string; tone: PillTone }>({ text: "Sin foto", tone: "muted" });
  const [history, setHistory] = useState<ProcessOutcomeItem[]>([]);
  const [zoomSrc, setZoomSrc] = useState<string | null>(null);

  const fileRef = useRef<HTMLInputElement | null>(null);

  const readFileAsDataUrl = (file: File): Promise<string> =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error(`No se pudo leer ${file.name || "la imagen"}.`));
      reader.readAsDataURL(file);
    });

  const clearPhoto = useCallback(() => {
    setPhotoDataUrl("");
    setPhotoLabel("");
    setServerFotoName("");
    setCandidates([]);
    setPill({ text: "Sin foto", tone: "muted" });
  }, []);

  const resetLookupSummary = useCallback(() => {
    setLookup(null);
    setLookupError("");
    setVisionMotor("");
    setVisionExplicacion("");
  }, []);

  const runDirectInsert = useCallback(
    async (params: {
      zona: string;
      serie: string;
      numero: string;
      motivo: string;
      nota: string;
      observaciones: string;
      fechaInsercion: string;
      horaInsercion: string;
      texto: string;
      fotoName: string;
      dataUrl: string;
    }) => {
      const cleanSerie = params.serie.trim();
      const cleanNumero = params.numero.trim();
      const cleanMotivo = params.motivo.trim();
      const cleanNota = params.nota.trim();

      if (!cleanSerie || !cleanNumero || !cleanMotivo || !cleanNota) {
        onNotify("Completa serie, número, motivo y causal antes de insertar.", "warn");
        return;
      }

      setBusy(true);
      setProgressText("Insertando en BD...");
      try {
        const res = await api.directInsert({
          zona: params.zona,
          serie: cleanSerie,
          numero: cleanNumero,
          motivo: cleanMotivo,
          nota: cleanNota,
          observaciones: params.observaciones.trim(),
          texto_mensaje: params.texto.trim(),
          fecha_insercion: params.fechaInsercion.trim() || undefined,
          hora_insercion: params.horaInsercion.trim() || undefined,
          foto_name: params.fotoName || undefined,
          image_data_url: !params.fotoName && params.dataUrl ? params.dataUrl : undefined,
        });
        const out = res.outcome;
        if (out) {
          setHistory((prev) => [out, ...prev]);
        }
        onNotify(
          `Anulación insertada en BD · Código #${out?.codigo_generado || "OK"} (${out?.serie || ""}${out?.numero || ""})`,
          "ok"
        );
        clearPhoto();
        setNumero("");
        setObservaciones("");
        setFechaInsercion("");
        setHoraInsercion("");
        setTexto("");
        resetLookupSummary();
        setProgressText(`Insertado #${out?.codigo_generado || "OK"}`);
        await onInserted();
      } catch (err) {
        onNotify(err instanceof Error ? err.message : String(err), "err");
        setProgressText("Error al insertar");
      } finally {
        setBusy(false);
      }
    },
    [api, clearPhoto, onInserted, onNotify, resetLookupSummary]
  );

  const analyzePhotoData = useCallback(
    async (dataUrl: string, targetZona: string, targetTexto: string, insertAfter: boolean) => {
      if (!dataUrl) return;
      setBusy(true);
      setProgressText(insertAfter ? "Leyendo foto e insertando..." : "Leyendo foto con Gemini y Oracle...");
      try {
        const res: DirectAnalyzeResponse = await api.directAnalyzePhoto({
          zona: targetZona,
          image_data_url: dataUrl,
          texto_mensaje: targetTexto.trim(),
        });

        const nextFotoName = res.foto_name || "";
        const nextCandidates = res.candidates || [];
        setServerFotoName(nextFotoName);
        setCandidates(nextCandidates);

        let nextZona = targetZona;
        let nextSerie = serie;
        let nextNumero = numero;
        let nextMotivo = motivo;
        let nextNota = nota;
        let nextObs = observaciones;

        if (res.extracted) {
          const cand = res.extracted;
          if (cand.suggested_zona === "39628" || cand.suggested_zona === "39627") {
            nextZona = cand.suggested_zona;
          }
          if (cand.serie && VALID_SERIES.includes(cand.serie)) {
            nextSerie = cand.serie;
          }
          nextNumero = cand.numero || "";
          nextMotivo = VALID_MOTIVOS.includes(cand.motivo) ? cand.motivo : "";
          nextNota = VALID_NOTAS.includes(cand.nota) ? cand.nota : "";
          nextObs = cand.observaciones || "";
        } else if (res.suggested_zona === "39628" || res.suggested_zona === "39627") {
          nextZona = res.suggested_zona;
        }

        if (res.suggested_observaciones) {
          nextObs = res.suggested_observaciones;
        }

        setZona(nextZona);
        setSerie(nextSerie);
        setNumero(nextNumero);
        setMotivo(nextMotivo);
        setNota(nextNota);
        setObservaciones(nextObs);

        setLookup(res.lookup);
        setLookupError(res.lookup_error || "");
        setVisionMotor(res.motor || "");
        setVisionExplicacion(res.explicacion || "");

        if (res.lookup && res.lookup.found && !res.lookup.already_annulled) {
          setPill({ text: "Listo para insertar", tone: "ok" });
        } else if (res.lookup?.already_annulled) {
          setPill({ text: "Ya existe en BD", tone: "err" });
        } else {
          setPill({ text: "Revisar datos", tone: "warn" });
        }

        if (!insertAfter) {
          setProgressText("Lectura completada");
          setBusy(false);
          return;
        }

        if (!nextSerie.trim() || !nextNumero.trim() || !nextMotivo.trim() || !nextNota.trim()) {
          onNotify("Faltan campos extraídos (serie, número, motivo o causal). Revísalos e inserta manualmente.", "warn");
          setProgressText("Revisar datos");
          setBusy(false);
          return;
        }

        if (!res.lookup || !res.lookup.found) {
          onNotify("El formulario no aparece en Oracle. Verifica serie/número antes de insertar.", "warn");
          setProgressText("No encontrado en Oracle");
          setBusy(false);
          return;
        }

        if (res.lookup.already_annulled) {
          onNotify(`Este formulario ya está registrado (#${res.lookup.existing_codigo || ""}).`, "err");
          setProgressText("Ya existe en BD");
          setBusy(false);
          return;
        }

        await runDirectInsert({
          zona: nextZona,
          serie: nextSerie,
          numero: nextNumero,
          motivo: nextMotivo,
          nota: nextNota,
          observaciones: nextObs,
          fechaInsercion,
          horaInsercion,
          texto: targetTexto,
          fotoName: nextFotoName,
          dataUrl,
        });
      } catch (err) {
        onNotify(err instanceof Error ? err.message : String(err), "err");
        setProgressText("Error al analizar");
        setBusy(false);
      }
    },
    [api, fechaInsercion, horaInsercion, motivo, nota, numero, observaciones, onNotify, runDirectInsert, serie]
  );

  const loadFile = useCallback(
    async (file: File, fallbackName = "Imagen") => {
      if (!(file.type.startsWith("image/") || /\.(jpe?g|png|webp)$/i.test(file.name))) {
        onNotify("Selecciona o pega una imagen válida (JPG, PNG o WEBP).", "warn");
        return;
      }
      if (file.size > 12 * 1024 * 1024) {
        onNotify("La imagen supera el límite de 12 MB.", "err");
        return;
      }
      try {
        const dataUrl = await readFileAsDataUrl(file);
        if (!dataUrl.startsWith("data:image/")) {
          onNotify("Formato de imagen no soportado.", "err");
          return;
        }
        const name = file.name && file.name !== "image.png" ? file.name : fallbackName;
        const kb = Math.max(1, Math.round(file.size / 1024));
        setPhotoDataUrl(dataUrl);
        setPhotoLabel(`${name} (${kb} KB)`);
        setServerFotoName("");
        setCandidates([]);
        setPill({ text: "Foto cargada", tone: "info" });

        if (autoRead) {
          await analyzePhotoData(dataUrl, zona, texto, false);
        }
      } catch (err) {
        onNotify(err instanceof Error ? err.message : String(err), "err");
      }
    },
    [analyzePhotoData, autoRead, onNotify, texto, zona]
  );

  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if (!active || busy) return;
      const items = Array.from(e.clipboardData?.items || []);
      for (const item of items) {
        if (item.kind === "file" && item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (file) {
            e.preventDefault();
            void loadFile(file, "Captura pegada");
            break;
          }
        }
      }
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [active, busy, loadFile]);

  const handleLookupOracle = useCallback(
    async (targetZona: string, targetSerie: string, targetNumero: string) => {
      const cleanSerie = targetSerie.trim();
      const cleanNumero = targetNumero.trim();
      if (!cleanSerie || !cleanNumero) {
        onNotify("Ingresa serie y número para consultar Oracle.", "warn");
        return;
      }
      setBusy(true);
      setProgressText("Consultando Oracle...");
      try {
        const res = await api.directLookup({ zona: targetZona, serie: cleanSerie, numero: cleanNumero });
        setLookup(res.lookup);
        setLookupError("");
        if (!observaciones.trim() && res.pdv_label) {
          setObservaciones(res.pdv_label);
        }
        if (res.lookup && res.lookup.found && !res.lookup.already_annulled) {
          setPill({ text: "Listo para insertar", tone: "ok" });
        } else if (res.lookup?.already_annulled) {
          setPill({ text: "Ya existe en BD", tone: "err" });
        } else {
          setPill({ text: "Revisar datos", tone: "warn" });
        }
        setProgressText("Oracle consultado");
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        setLookup(null);
        setLookupError(msg);
        onNotify(msg, "err");
        setProgressText("Error Oracle");
      } finally {
        setBusy(false);
      }
    },
    [api, observaciones, onNotify]
  );

  const handleSelectCandidate = (cand: DirectExtractedCandidate) => {
    if (busy) return;
    const nextZona = cand.suggested_zona === "39628" || cand.suggested_zona === "39627" ? cand.suggested_zona : zona;
    const nextSerie = cand.serie && VALID_SERIES.includes(cand.serie) ? cand.serie : serie;
    const nextNumero = cand.numero || "";
    const nextMotivo = VALID_MOTIVOS.includes(cand.motivo) ? cand.motivo : "";
    const nextNota = VALID_NOTAS.includes(cand.nota) ? cand.nota : "";
    const nextObs = cand.observaciones || "";

    setZona(nextZona);
    setSerie(nextSerie);
    setNumero(nextNumero);
    setMotivo(nextMotivo);
    setNota(nextNota);
    setObservaciones(nextObs);

    if (nextSerie && nextNumero) {
      void handleLookupOracle(nextZona, nextSerie, nextNumero);
    }
  };

  const handleCopyCode = async (code: string) => {
    const ok = await FormatService.copyText(code);
    onNotify(ok ? `Código #${code} copiado.` : "No se pudo copiar el código.", ok ? "ok" : "warn");
  };

  const lookupCardStyle = lookupError
    ? "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-200"
    : !lookup
    ? "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-300"
    : lookup.not_found || !lookup.found
    ? "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-200"
    : lookup.already_annulled
    ? "border-rose-500/30 bg-rose-500/10 text-slate-800 dark:text-slate-100"
    : "border-emerald-500/30 bg-emerald-500/10 text-slate-800 dark:text-slate-100";

  return (
    <div className="space-y-4">
      <Card
        title="Inserción directa a Base de Datos"
        subtitle="Carga una foto para leerla con Gemini Vision, verificar en Oracle y registrar directamente en MySQL."
        actions={
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">{progressText}</span>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${PILL_CLASSES[pill.tone]}`}>
              {pill.text}
            </span>
          </div>
        }
      >
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          {/* Columna izquierda: Foto y acciones de lectura */}
          <div className="space-y-3">
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void loadFile(file);
              }}
            />

            <div
              role="button"
              tabIndex={0}
              onClick={() => !busy && fileRef.current?.click()}
              onKeyDown={(e) => {
                if ((e.key === "Enter" || e.key === " ") && !busy) {
                  e.preventDefault();
                  fileRef.current?.click();
                }
              }}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const file = e.dataTransfer?.files?.[0];
                if (file && !busy) void loadFile(file);
              }}
              className="flex min-h-36 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-slate-300 bg-slate-50 p-5 text-center transition hover:border-blue-500 hover:bg-blue-500/5 dark:border-slate-700 dark:bg-slate-950/50"
            >
              <UploadCloud className="h-7 w-7 text-blue-500" />
              <div className="text-xs font-bold text-slate-700 dark:text-slate-200">
                Haz clic para subir, arrastra una foto o presiona Ctrl + V
              </div>
              <div className="text-[11px] text-slate-400">JPG, PNG o WEBP (máx. 12 MB)</div>
            </div>

            {photoDataUrl && (
              <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-2.5 dark:border-slate-800 dark:bg-slate-950/70">
                <img
                  src={photoDataUrl}
                  alt="Vista previa"
                  onClick={() => setZoomSrc(photoDataUrl)}
                  className="h-20 w-20 shrink-0 cursor-zoom-in rounded-lg border border-slate-200 object-cover dark:border-slate-700"
                />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="truncate text-xs font-semibold text-slate-700 dark:text-slate-200">
                    {photoLabel}
                  </div>
                  <div className="text-[11px] text-slate-400">Clic en la imagen para ampliar</div>
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={clearPhoto}
                  className="btn-err-ui py-1.5 text-[11px]"
                >
                  <Trash2 className="h-3.5 w-3.5" /> Quitar
                </button>
              </div>
            )}

            <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={autoRead}
                onChange={(e) => setAutoRead(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
              />
              <span>Leer automáticamente con Gemini y Oracle al cargar foto</span>
            </label>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">
                Texto aclaratorio opcional (ej. motivo o PDV)
              </label>
              <input
                type="text"
                value={texto}
                onChange={(e) => setTexto(e.target.value)}
                placeholder="Ej: No imprimió la serie, punto 42..."
                className="input-ui"
              />
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy || !photoDataUrl}
                onClick={() => void analyzePhotoData(photoDataUrl, zona, texto, false)}
                className="btn-ui"
              >
                <ScanSearch className="h-3.5 w-3.5" /> Analizar foto
              </button>
              <button
                type="button"
                disabled={busy || !photoDataUrl}
                onClick={() => void analyzePhotoData(photoDataUrl, zona, texto, true)}
                className="btn-warn-ui"
              >
                <Zap className="h-3.5 w-3.5" /> Leer e insertar directo
              </button>
            </div>

            {candidates.length > 1 && (
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-blue-500/20 bg-blue-500/5 p-2.5">
                <span className="text-[11px] font-semibold text-blue-700 dark:text-blue-300">
                  Formularios detectados en la foto:
                </span>
                {candidates.map((cand, idx) => (
                  <button
                    key={`${cand.serie}${cand.numero}-${idx}`}
                    type="button"
                    disabled={busy}
                    onClick={() => handleSelectCandidate(cand)}
                    className="btn-ui py-1 font-mono text-[11px]"
                  >
                    {`${cand.serie || "?"}${cand.numero || ""}`}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Columna derecha: Datos del formulario y consulta Oracle */}
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Empresa / Zona</label>
                <select value={zona} onChange={(e) => setZona(e.target.value)} className="input-ui">
                  <option value="39628">39628 · SERVIRED (Jamundí)</option>
                  <option value="39627">39627 · MULTIRED (Yumbo)</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Serie</label>
                <select value={serie} onChange={(e) => setSerie(e.target.value)} className="input-ui">
                  {VALID_SERIES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">Número de formulario</label>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={numero}
                  onChange={(e) => setNumero(e.target.value)}
                  placeholder="Ej: 0005469071"
                  className="input-ui flex-1 font-mono"
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleLookupOracle(zona, serie, numero)}
                  className="btn-ui shrink-0"
                >
                  <Search className="h-3.5 w-3.5" /> Consultar Oracle
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Motivo</label>
                <select value={motivo} onChange={(e) => setMotivo(e.target.value)} className="input-ui">
                  <option value="">-- Selecciona motivo --</option>
                  {VALID_MOTIVOS.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Causal / Nota</label>
                <select value={nota} onChange={(e) => setNota(e.target.value)} className="input-ui">
                  <option value="">-- Selecciona causal --</option>
                  {VALID_NOTAS.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">Observaciones / PDV</label>
              <input
                type="text"
                value={observaciones}
                onChange={(e) => setObservaciones(e.target.value)}
                placeholder="Ej: P42 RIGO PAN - NO IMPRIMIO"
                className="input-ui"
              />
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/50">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">
                  <Clock className="h-3.5 w-3.5 text-blue-500" />
                  <span>Fecha y hora de inserción / consulta (opcional)</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      const now = new Date();
                      setFechaInsercion(FormatService.toLocalIsoDate(now));
                      const hh = String(now.getHours()).padStart(2, "0");
                      const mm = String(now.getMinutes()).padStart(2, "0");
                      const ss = String(now.getSeconds()).padStart(2, "0");
                      setHoraInsercion(`${hh}:${mm}:${ss}`);
                    }}
                    className="btn-ui py-0.5 text-[10.5px]"
                  >
                    Ahora
                  </button>
                  <button
                    type="button"
                    disabled={busy || (!fechaInsercion && !horaInsercion)}
                    onClick={() => {
                      setFechaInsercion("");
                      setHoraInsercion("");
                    }}
                    className="btn-ui py-0.5 text-[10.5px]"
                  >
                    Limpiar
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-500">Fecha de inserción</label>
                  <input
                    type="date"
                    value={fechaInsercion}
                    onChange={(e) => setFechaInsercion(e.target.value)}
                    className="input-ui"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-500">Hora de inserción / consulta</label>
                  <input
                    type="time"
                    step="1"
                    value={horaInsercion}
                    onChange={(e) => setHoraInsercion(e.target.value)}
                    className="input-ui font-mono"
                  />
                </div>
              </div>
              <div className="mt-1.5 text-[10.5px] text-slate-400">
                Si se deja vacío, usa la fecha y hora actual del servidor.
              </div>
            </div>

            {/* Resumen Oracle / Gemini */}
            <div className={`rounded-xl border p-3 text-xs ${lookupCardStyle}`}>
              {lookupError ? (
                <div>
                  <strong>Error consultando Oracle/MySQL:</strong> {lookupError}
                </div>
              ) : !lookup ? (
                <div>
                  {visionExplicacion ? (
                    <>
                      <strong>Lectura Gemini{visionMotor ? ` (${visionMotor})` : ""}:</strong> {visionExplicacion}
                    </>
                  ) : (
                    <span>Sin consulta Oracle todavía.</span>
                  )}
                </div>
              ) : lookup.not_found || !lookup.found ? (
                <div>
                  <strong>No encontrado en Oracle:</strong> El formulario{" "}
                  <span className="font-mono font-bold">{`${lookup.serie}${lookup.numero}`}</span> no figura para{" "}
                  {FormatService.zonaLabel(lookup.zona)}.
                </div>
              ) : (
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <strong>
                      Oracle OK ·{" "}
                      <span className="font-mono">
                        {lookup.serie_completa || `${lookup.serie}${lookup.numero}`}
                      </span>
                    </strong>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10.5px] font-bold ${
                        lookup.already_annulled ? PILL_CLASSES.err : PILL_CLASSES.ok
                      }`}
                    >
                      {lookup.estado_badge || "DISPONIBLE"}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11.5px]">
                    <span>
                      <strong>Valor:</strong> {FormatService.money(lookup.valor)}
                    </span>
                    <span>
                      <strong>Lotería:</strong> {lookup.loteria || "—"}
                    </span>
                    <span>
                      <strong>Cierre:</strong> {`${lookup.fecha_sorteo} ${lookup.hora_final}`.trim() || "—"}
                    </span>
                    <span>
                      <strong>Vendedor:</strong> {lookup.vendedor || lookup.documento || "—"}
                    </span>
                  </div>
                  {visionExplicacion && (
                    <div className="text-[11px] opacity-80">{visionExplicacion}</div>
                  )}
                  {lookup.already_annulled ? (
                    <div className="font-bold text-rose-600 dark:text-rose-300">
                      Ya registrado en BD: código #{lookup.existing_codigo || ""}{" "}
                      {lookup.alert_message ? `(${lookup.alert_message})` : ""}
                    </div>
                  ) : lookup.closed ? (
                    <div className="font-semibold text-amber-700 dark:text-amber-300">
                      Aviso: Lotería marcada como cerrada en hora límite ({lookup.hora_final}), pero inserción
                      directa permite registrarlo en BD si aún corresponde.
                    </div>
                  ) : null}
                </div>
              )}
            </div>

            <div className="flex justify-end pt-1">
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void runDirectInsert({
                    zona,
                    serie,
                    numero,
                    motivo,
                    nota,
                    observaciones,
                    fechaInsercion,
                    horaInsercion,
                    texto,
                    fotoName: serverFotoName,
                    dataUrl: photoDataUrl,
                  })
                }
                className="btn-primary-ui"
              >
                <Database className="h-3.5 w-3.5" /> Insertar en BD
              </button>
            </div>
          </div>
        </div>
      </Card>

      <Card title="Inserciones directas de esta sesión">
        {history.length === 0 ? (
          <div className="text-xs text-slate-400">Aún no se han realizado inserciones directas en esta sesión.</div>
        ) : (
          <div className="space-y-2.5">
            {history.map((out, idx) => (
              <div
                key={`${out.codigo_generado || out.record_id || idx}-${idx}`}
                className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <StatusBadge estado={out.estado} />
                    <strong className="font-mono">{`${out.serie || ""}${out.numero || ""}`}</strong>
                    <span>{FormatService.money(out.valor)}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {out.codigo_generado && (
                      <button
                        type="button"
                        onClick={() => void handleCopyCode(String(out.codigo_generado))}
                        className="btn-ui py-1 font-mono text-[11px]"
                      >
                        #{out.codigo_generado} <Copy className="h-3 w-3" />
                      </button>
                    )}
                    {out.record_id != null && (
                      <button
                        type="button"
                        onClick={() => onOpenRecord(out.record_id as number)}
                        className="btn-primary-ui py-1 text-[11px]"
                      >
                        <Eye className="h-3 w-3" /> Ver #{out.record_id}
                      </button>
                    )}
                  </div>
                </div>
                <div className="mt-1.5 text-xs text-slate-600 dark:text-slate-300">
                  <strong>{out.motivo || ""}</strong> · {out.nota || ""}
                  {out.observaciones ? ` · ${out.observaciones}` : ""}
                </div>
                {(out.payload_simulado?.fecha || out.payload_simulado?.hora_consulta) && (
                  <div className="mt-1 text-[11px] font-mono text-slate-500 dark:text-slate-400">
                    Fecha/Hora BD:{" "}
                    {[out.payload_simulado?.fecha, out.payload_simulado?.hora_consulta].filter(Boolean).join(" ")}
                  </div>
                )}
                {out.detalle && <div className="mt-1 text-[11px] text-slate-400">{out.detalle}</div>}
              </div>
            ))}
          </div>
        )}
      </Card>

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

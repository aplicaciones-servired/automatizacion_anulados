import { CheckCircle2, Cpu, RefreshCw, Sparkles, UserCheck } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import { FormatService } from "../../services/FormatService";
import {
  VALID_MOTIVOS,
  VALID_NOTAS,
  type CatalogItem,
  type LearningRule,
  type LearningSummary,
  type ToastKind,
} from "../../types/api";
import { Card } from "../ui/Card";
import { KpiCard } from "../ui/KpiCard";

interface LearningViewProps {
  api: DashboardApiService;
  active: boolean;
  onNotify: (msg: string, kind?: ToastKind) => void;
  onBadgeUpdated: (text: string, activeCount: number) => void;
}

export function LearningView({ api, active, onNotify, onBadgeUpdated }: LearningViewProps) {
  const [tipo, setTipo] = useState("instruccion");
  const [zona, setZona] = useState("");
  const [patron, setPatron] = useState("");
  const [valorText, setValorText] = useState("");
  const [motivo, setMotivo] = useState(VALID_MOTIVOS[0]);
  const [nota, setNota] = useState(VALID_NOTAS[0]);
  const [etiqueta, setEtiqueta] = useState("");

  const [filterTipo, setFilterTipo] = useState("");
  const [filterZona, setFilterZona] = useState("");
  const [summary, setSummary] = useState<LearningSummary>({ total: 0, active: 0, total_hits: 0 });
  const [items, setItems] = useState<LearningRule[]>([]);
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);

  const load = async () => {
    try {
      const data = await api.getLearning({ tipo: filterTipo, zona: filterZona, limit: 250 });
      const s = data.summary || { total: 0, active: 0, total_hits: 0, by_origen: {} };
      setSummary(s);
      setItems(data.items || []);
      onBadgeUpdated(`${s.active || 0} reglas activas (${s.total_hits || 0} aciertos)`, Number(s.active || 0));
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    }
  };

  useEffect(() => {
    if (!active) return;
    void load();
    if (catalog.length === 0) {
      void api
        .getCatalog({ limit: 800 })
        .then((res) => setCatalog(res.items || []))
        .catch(() => undefined);
    }
  }, [active, filterTipo, filterZona]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const valorObjetivo = tipo === "motivo_patron" ? `${motivo}|${nota}` : valorText.trim();
      await api.createLearning({
        tipo,
        zona,
        patron: patron.trim(),
        valor_objetivo: valorObjetivo,
        etiqueta: etiqueta.trim(),
      });
      setPatron("");
      setValorText("");
      setEtiqueta("");
      onNotify("Regla guardada", "ok");
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Reglas activas"
          value={summary.active || 0}
          sub={`${summary.total || 0} registradas`}
          icon={<CheckCircle2 className="h-4 w-4" />}
          tone="emerald"
        />
        <KpiCard
          label="Aciertos acumulados"
          value={summary.total_hits || 0}
          icon={<Sparkles className="h-4 w-4" />}
          tone="blue"
        />
        <KpiCard
          label="Auto-aprendidas"
          value={summary.by_origen?.auto || 0}
          icon={<Cpu className="h-4 w-4" />}
          tone="violet"
        />
        <KpiCard
          label="Manuales"
          value={summary.by_origen?.manual || 0}
          icon={<UserCheck className="h-4 w-4" />}
          tone="amber"
        />
      </div>

      <Card title="Agregar nueva regla o enseñanza">
        <form onSubmit={(e) => void handleSubmit(e)} className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-500">Tipo</label>
            <select className="input-ui" value={tipo} onChange={(e) => setTipo(e.target.value)}>
              <option value="instruccion">Instrucción para Gemini</option>
              <option value="motivo_patron">Palabra clave → Motivo y Nota</option>
              <option value="pdv_alias">Alias PDV → Código oficial</option>
              <option value="ignorar_patron">Ignorar texto sin alerta</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-500">Empresa</label>
            <select className="input-ui" value={zona} onChange={(e) => setZona(e.target.value)}>
              <option value="">Ambas empresas</option>
              <option value="39628">39628 · SERVIRED</option>
              <option value="39627">39627 · MULTIRED</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-500">Patrón / Palabra clave</label>
            <input
              className="input-ui"
              value={patron}
              onChange={(e) => setPatron(e.target.value)}
              placeholder="Ej: Papeleria blanca / Pto 27..."
              required
            />
          </div>

          {tipo === "motivo_patron" ? (
            <>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Motivo</label>
                <select className="input-ui" value={motivo} onChange={(e) => setMotivo(e.target.value)}>
                  {VALID_MOTIVOS.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Nota / Causal</label>
                <select className="input-ui" value={nota} onChange={(e) => setNota(e.target.value)}>
                  {VALID_NOTAS.map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </div>
            </>
          ) : (
            <div className="md:col-span-2">
              <label className="mb-1 block text-xs font-semibold text-slate-500">Valor objetivo / Instrucción</label>
              <input
                className="input-ui"
                list="lrn-pdv-list"
                value={valorText}
                onChange={(e) => setValorText(e.target.value)}
                placeholder="Instrucción para Gemini o código PDV oficial..."
              />
              <datalist id="lrn-pdv-list">
                {catalog.map((c) => (
                  <option key={`${c.zona}-${c.codigo_pdv}`} value={c.codigo_pdv}>
                    {c.nombre_pdv}
                  </option>
                ))}
              </datalist>
            </div>
          )}

          <div className="flex items-end gap-2">
            <input
              className="input-ui flex-1"
              value={etiqueta}
              onChange={(e) => setEtiqueta(e.target.value)}
              placeholder="Nota opcional"
            />
            <button type="submit" className="btn-primary-ui py-2">
              Guardar
            </button>
          </div>
        </form>
      </Card>

      <Card
        title="Reglas registradas"
        actions={
          <>
            <select className="input-ui w-44" value={filterTipo} onChange={(e) => setFilterTipo(e.target.value)}>
              <option value="">Todos los tipos</option>
              <option value="instruccion">instruccion</option>
              <option value="motivo_patron">motivo_patron</option>
              <option value="pdv_alias">pdv_alias</option>
              <option value="ignorar_patron">ignorar_patron</option>
            </select>
            <select className="input-ui w-44" value={filterZona} onChange={(e) => setFilterZona(e.target.value)}>
              <option value="">Todas las zonas</option>
              <option value="39628">39628 · SERVIRED</option>
              <option value="39627">39627 · MULTIRED</option>
            </select>
            <button type="button" onClick={() => void load()} className="btn-ui">
              <RefreshCw className="h-3.5 w-3.5" /> Actualizar
            </button>
          </>
        }
      >
        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
              <tr>
                <th className="px-3 py-2">ID</th>
                <th className="px-3 py-2">Tipo</th>
                <th className="px-3 py-2">Origen</th>
                <th className="px-3 py-2">Zona</th>
                <th className="px-3 py-2">Patrón</th>
                <th className="px-3 py-2">Objetivo</th>
                <th className="px-3 py-2">Aciertos</th>
                <th className="px-3 py-2">Estado</th>
                <th className="px-3 py-2">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {items.length ? (
                items.map((r) => (
                  <tr key={r.id}>
                    <td className="px-3 py-2 font-mono text-slate-400">#{r.id}</td>
                    <td className="px-3 py-2 font-semibold">{r.tipo}</td>
                    <td className="px-3 py-2">{r.origen}</td>
                    <td className="px-3 py-2">{FormatService.zonaLabel(r.zona)}</td>
                    <td className="max-w-52 truncate px-3 py-2" title={r.patron}>
                      {r.patron}
                    </td>
                    <td className="max-w-56 truncate px-3 py-2" title={r.valor_objetivo}>
                      {r.valor_objetivo || "—"}
                    </td>
                    <td className="px-3 py-2 font-mono">{r.hits}</td>
                    <td className="px-3 py-2">
                      <span className={`font-semibold ${r.activo ? "text-emerald-500" : "text-slate-400"}`}>
                        {r.activo ? "Activa" : "Pausada"}
                      </span>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            void api
                              .toggleLearning(r.id, !r.activo)
                              .then(load)
                              .catch((err) => onNotify(err instanceof Error ? err.message : String(err), "err"))
                          }
                          className="btn-ui px-2 py-1 text-[11px]"
                        >
                          {r.activo ? "Pausar" : "Activar"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (!window.confirm("¿Eliminar esta regla?")) return;
                            void api
                              .deleteLearning(r.id)
                              .then(() => {
                                onNotify("Regla eliminada", "ok");
                                return load();
                              })
                              .catch((err) => onNotify(err instanceof Error ? err.message : String(err), "err"));
                          }}
                          className="btn-err-ui px-2 py-1 text-[11px]"
                        >
                          Eliminar
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                    Sin reglas aprendidas todavía.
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

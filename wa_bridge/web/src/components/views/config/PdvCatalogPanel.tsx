import { type FormEvent, useEffect, useState } from "react";
import { DashboardApiService } from "../../../services/DashboardApiService";
import { FormatService } from "../../../services/FormatService";
import type { CatalogItem, ToastKind } from "../../../types/api";
import { Card } from "../../ui/Card";

interface PdvCatalogPanelProps {
  api: DashboardApiService;
  active: boolean;
  onNotify: (msg: string, kind?: ToastKind) => void;
}

export function PdvCatalogPanel({ api, active, onNotify }: PdvCatalogPanelProps) {
  const [zona, setZona] = useState("39628");
  const [codigo, setCodigo] = useState("");
  const [nombre, setNombre] = useState("");
  const [subzona, setSubzona] = useState("");
  const [direccion, setDireccion] = useState("");

  const [filterZona, setFilterZona] = useState("");
  const [search, setSearch] = useState("");
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [saving, setSaving] = useState(false);

  const load = async () => {
    try {
      const res = await api.getCatalog({ zona: filterZona, search: search.trim(), limit: 300 });
      setTotal(Number(res.total || 0));
      setItems(res.items || []);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    }
  };

  useEffect(() => {
    if (!active) return;
    const t = window.setTimeout(() => void load(), 180);
    return () => window.clearTimeout(t);
  }, [active, filterZona, search]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await api.upsertCatalogPdv({
        zona,
        codigo_pdv: codigo.trim(),
        nombre_pdv: nombre.trim(),
        subzona: subzona.trim(),
        direccion: direccion.trim(),
      });
      setCodigo("");
      setNombre("");
      setSubzona("");
      setDireccion("");
      onNotify("Punto de venta guardado en catálogo", "ok");
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card title="Catálogo de Puntos de Venta (PDV)" actions={<span className="text-xs text-slate-500">{total} PDVs</span>}>
      <form onSubmit={(e) => void handleSubmit(e)} className="mb-4 grid grid-cols-1 gap-2.5 md:grid-cols-6">
        <select className="input-ui" value={zona} onChange={(e) => setZona(e.target.value)}>
          <option value="39628">39628 · SERVIRED</option>
          <option value="39627">39627 · MULTIRED</option>
        </select>
        <input
          className="input-ui"
          value={codigo}
          onChange={(e) => setCodigo(e.target.value)}
          placeholder="Código PDV"
          required
        />
        <input
          className="input-ui md:col-span-2"
          value={nombre}
          onChange={(e) => setNombre(e.target.value)}
          placeholder="Nombre oficial PDV"
          required
        />
        <input
          className="input-ui"
          value={subzona}
          onChange={(e) => setSubzona(e.target.value)}
          placeholder="Subzona"
        />
        <div className="flex gap-2">
          <input
            className="input-ui flex-1"
            value={direccion}
            onChange={(e) => setDireccion(e.target.value)}
            placeholder="Dirección"
          />
          <button type="submit" disabled={saving} className="btn-primary-ui">
            {saving ? "..." : "Guardar"}
          </button>
        </div>
      </form>

      <div className="mb-3 flex flex-wrap gap-2">
        <input
          className="input-ui max-w-xs"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Buscar código, nombre o dirección..."
        />
        <select className="input-ui w-48" value={filterZona} onChange={(e) => setFilterZona(e.target.value)}>
          <option value="">Todas las zonas</option>
          <option value="39628">39628 · SERVIRED</option>
          <option value="39627">39627 · MULTIRED</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-slate-50 text-[11px] font-bold uppercase text-slate-500 dark:bg-slate-950/60">
            <tr>
              <th className="px-3 py-2">Zona</th>
              <th className="px-3 py-2">Código</th>
              <th className="px-3 py-2">Nombre PDV</th>
              <th className="px-3 py-2">Subzona</th>
              <th className="px-3 py-2">Dirección</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {items.length ? (
              items.map((pv) => (
                <tr key={`${pv.zona}-${pv.codigo_pdv}`}>
                  <td className="px-3 py-2">{FormatService.zonaLabel(pv.zona)}</td>
                  <td className="px-3 py-2 font-mono font-bold">{pv.codigo_pdv}</td>
                  <td className="px-3 py-2 font-semibold">{pv.nombre_pdv}</td>
                  <td className="px-3 py-2">{pv.subzona || "—"}</td>
                  <td className="px-3 py-2 text-slate-500">{pv.direccion || "—"}</td>
                  <td className="px-3 py-2 text-right">
                    <button
                      type="button"
                      onClick={() => {
                        if (!window.confirm(`¿Eliminar el PDV ${pv.codigo_pdv} (${pv.nombre_pdv})?`)) return;
                        void api
                          .deleteCatalogPdv(pv.zona, pv.codigo_pdv)
                          .then(() => {
                            onNotify("PDV eliminado", "ok");
                            return load();
                          })
                          .catch((err) => onNotify(err instanceof Error ? err.message : String(err), "err"));
                      }}
                      className="btn-err-ui px-2 py-1 text-[11px]"
                    >
                      Eliminar
                    </button>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                  No se encontraron puntos de venta.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

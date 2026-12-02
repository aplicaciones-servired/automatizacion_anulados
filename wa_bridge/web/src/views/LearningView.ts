import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import { ToastManager } from "../components/ToastManager.js";
import { VALID_MOTIVOS, VALID_NOTAS, type CatalogItem, type TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

export class LearningView extends BaseView {
  readonly tabId: TabId = "learning";
  readonly title = "Aprendizaje Continuo y Reglas";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private catalogCache: CatalogItem[] | null = null;

  constructor(api: ApiClient, toast: ToastManager) {
    super();
    this.api = api;
    this.toast = toast;
  }

  mount(): void {
    Formatters.byId<HTMLSelectElement>("lrn-motivo").innerHTML = VALID_MOTIVOS.map(
      (m) => `<option value="${Formatters.escapeHtml(m)}">${Formatters.escapeHtml(m)}</option>`
    ).join("");
    Formatters.byId<HTMLSelectElement>("lrn-nota").innerHTML = VALID_NOTAS.map(
      (n) => `<option value="${Formatters.escapeHtml(n)}">${Formatters.escapeHtml(n)}</option>`
    ).join("");

    const tipoSelect = Formatters.byId<HTMLSelectElement>("lrn-tipo");
    tipoSelect.addEventListener("change", () => {
      const isMotivo = tipoSelect.value === "motivo_patron";
      Formatters.byId<HTMLDivElement>("lrn-target-text-wrap").classList.toggle("hidden", isMotivo);
      Formatters.byId<HTMLDivElement>("lrn-target-motivo-wrap").classList.toggle("hidden", !isMotivo);
      if (tipoSelect.value === "pdv_alias") {
        void this.ensureCatalogCache();
      }
    });

    Formatters.byId<HTMLFormElement>("learning-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const tipo = tipoSelect.value;
        const patron = Formatters.byId<HTMLInputElement>("lrn-patron").value.trim();
        const valor_objetivo =
          tipo === "motivo_patron"
            ? `${Formatters.byId<HTMLSelectElement>("lrn-motivo").value}|${Formatters.byId<HTMLSelectElement>("lrn-nota").value}`
            : Formatters.byId<HTMLInputElement>("lrn-valor-text").value.trim();

        await this.api.createLearning({
          tipo,
          zona: Formatters.byId<HTMLSelectElement>("lrn-zona").value,
          patron,
          valor_objetivo,
          etiqueta: Formatters.byId<HTMLInputElement>("lrn-etiqueta").value.trim(),
        });

        Formatters.byId<HTMLInputElement>("lrn-patron").value = "";
        Formatters.byId<HTMLInputElement>("lrn-valor-text").value = "";
        Formatters.byId<HTMLInputElement>("lrn-etiqueta").value = "";
        this.toast.show("Regla de aprendizaje guardada", "ok");
        await this.load();
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      }
    });

    Formatters.byId<HTMLSelectElement>("lrn-filter-tipo").addEventListener("change", () => void this.load());
    Formatters.byId<HTMLSelectElement>("lrn-filter-zona").addEventListener("change", () => void this.load());
    Formatters.byId<HTMLButtonElement>("btn-refresh-learning").addEventListener("click", () => void this.load());

    Formatters.byId<HTMLElement>("learning-tbody").addEventListener("click", async (e) => {
      const target = e.target as HTMLElement | null;
      const tog = target?.closest(".lrn-toggle-btn") as HTMLElement | null;
      if (tog) {
        try {
          const active = tog.dataset.active === "1";
          await this.api.toggleLearning(tog.dataset.id || "", !active);
          await this.load();
        } catch (err) {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
        }
        return;
      }
      const del = target?.closest(".lrn-del-btn") as HTMLElement | null;
      if (del) {
        if (!window.confirm("¿Eliminar esta regla aprendida?")) return;
        try {
          await this.api.deleteLearning(del.dataset.id || "");
          this.toast.show("Regla eliminada", "ok");
          await this.load();
        } catch (err) {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
        }
      }
    });
  }

  onActivate(): Promise<void> {
    return Promise.all([this.load(), this.ensureCatalogCache()]).then(() => undefined);
  }

  invalidateCatalogCache(): void {
    this.catalogCache = null;
  }

  async ensureCatalogCache(): Promise<void> {
    if (this.catalogCache) return;
    const data = await this.api.getCatalog({ limit: 1000 });
    this.catalogCache = data.items || [];
    Formatters.byId<HTMLDataListElement>("pdv-catalog-datalist").innerHTML = this.catalogCache
      .map(
        (c) =>
          `<option value="${Formatters.escapeHtml(c.codigo_pdv)}">${Formatters.escapeHtml(c.nombre_pdv)} (${Formatters.escapeHtml(Formatters.zonaLabel(c.zona))})</option>`
      )
      .join("");
  }

  async refreshBadge(): Promise<void> {
    try {
      const data = await this.api.getLearning({ limit: 1 });
      const s = data.summary || { active: 0, total_hits: 0, total: 0 };
      Formatters.byId<HTMLElement>("nav-learning-count").textContent = String(s.active || 0);
      Formatters.byId<HTMLElement>("kpi-aprendizaje-sub").textContent =
        `${s.active || 0} reglas activas (${s.total_hits || 0} aciertos)`;
    } catch {
      // silent badge poll
    }
  }

  async load(): Promise<void> {
    const tipo = Formatters.byId<HTMLSelectElement>("lrn-filter-tipo").value;
    const zona = Formatters.byId<HTMLSelectElement>("lrn-filter-zona").value;
    const data = await this.api.getLearning({ tipo, zona, limit: 250 });

    const s = data.summary || { total: 0, active: 0, total_hits: 0, by_origen: {} };
    const byOrig = s.by_origen || {};
    Formatters.byId<HTMLElement>("lrn-kpi-active").textContent = String(s.active || 0);
    Formatters.byId<HTMLElement>("lrn-kpi-total").textContent = `${s.total || 0} reglas registradas`;
    Formatters.byId<HTMLElement>("lrn-kpi-hits").textContent = String(s.total_hits || 0);
    Formatters.byId<HTMLElement>("lrn-kpi-auto").textContent = String(byOrig.auto || 0);
    Formatters.byId<HTMLElement>("lrn-kpi-manual").textContent = String(byOrig.manual || 0);
    Formatters.byId<HTMLElement>("nav-learning-count").textContent = String(s.active || 0);
    Formatters.byId<HTMLElement>("kpi-aprendizaje-sub").textContent =
      `${s.active || 0} reglas activas (${s.total_hits || 0} aciertos)`;

    const items = data.items || [];
    Formatters.byId<HTMLElement>("learning-tbody").innerHTML = items.length
      ? items
          .map(
            (r) => `
          <tr>
            <td class="mono soft">#${r.id}</td>
            <td><span class="pill pill-info">${Formatters.escapeHtml(r.tipo)}</span></td>
            <td><span class="pill ${r.origen === "auto" ? "pill-dup" : "pill-muted"}">${Formatters.escapeHtml(r.origen)}</span></td>
            <td>${Formatters.escapeHtml(Formatters.zonaLabel(r.zona))}</td>
            <td class="truncate" title="${Formatters.escapeHtml(r.patron)}">${Formatters.escapeHtml(r.patron)}</td>
            <td class="truncate" title="${Formatters.escapeHtml(r.valor_objetivo)}">${Formatters.escapeHtml(r.valor_objetivo || "—")}</td>
            <td class="mono">${Number(r.hits || 0)}</td>
            <td>${r.activo ? `<span class="pill pill-ok">Activa</span>` : `<span class="pill pill-muted">Pausada</span>`}</td>
            <td style="white-space: nowrap;">
              <button class="btn btn-xs lrn-toggle-btn" data-id="${r.id}" data-active="${r.activo ? 1 : 0}">${r.activo ? "Pausar" : "Activar"}</button>
              <button class="btn btn-xs btn-err lrn-del-btn" data-id="${r.id}">Eliminar</button>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="9" class="muted" style="text-align: center; padding: 24px;">Aún no hay reglas registradas.</td></tr>`;
  }
}

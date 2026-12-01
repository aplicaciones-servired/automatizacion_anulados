import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import { VALID_MOTIVOS, VALID_NOTAS, type RecordItem } from "../types/api.js";
import { ToastManager } from "./ToastManager.js";

export class RecordModal {
  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly ensureCatalogDatalist: () => Promise<void>;
  private readonly onLearningCreated: () => Promise<void>;

  constructor(options: {
    api: ApiClient;
    toast: ToastManager;
    ensureCatalogDatalist: () => Promise<void>;
    onLearningCreated: () => Promise<void>;
  }) {
    this.api = options.api;
    this.toast = options.toast;
    this.ensureCatalogDatalist = options.ensureCatalogDatalist;
    this.onLearningCreated = options.onLearningCreated;
  }

  mount(): void {
    const modal = Formatters.byId<HTMLDivElement>("detail-modal");
    const lightbox = Formatters.byId<HTMLDivElement>("photo-lightbox");

    Formatters.byId<HTMLButtonElement>("btn-close-modal").addEventListener("click", () => {
      modal.classList.add("hidden");
    });
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
    lightbox.addEventListener("click", () => {
      lightbox.classList.add("hidden");
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        lightbox.classList.add("hidden");
        modal.classList.add("hidden");
      }
    });
  }

  async open(id: number | string): Promise<void> {
    const rec: RecordItem = await this.api.getRecord(id);
    Formatters.byId<HTMLElement>("modal-title").textContent = `Solicitud #${rec.id} · ${rec.estado || ""}`;

    const photoUrl = rec.foto_name ? `/api/photo/${encodeURIComponent(rec.foto_name)}` : "";
    const motivoOpts = VALID_MOTIVOS.map(
      (m) =>
        `<option value="${Formatters.escapeHtml(m)}" ${m === rec.motivo ? "selected" : ""}>${Formatters.escapeHtml(m)}</option>`
    ).join("");
    const notaOpts = VALID_NOTAS.map(
      (n) =>
        `<option value="${Formatters.escapeHtml(n)}" ${n === rec.nota ? "selected" : ""}>${Formatters.escapeHtml(n)}</option>`
    ).join("");

    const body = Formatters.byId<HTMLDivElement>("modal-body");
    body.innerHTML = `
      <div class="modal-grid">
        <div class="photo-frame">
          ${
            photoUrl
              ? `<img id="modal-photo-img" src="${photoUrl}" alt="Foto del formulario" title="Clic para ampliar" />
                 <div class="muted" style="font-size: 11.5px; margin-top: 8px;">Clic en la imagen para hacer zoom</div>`
              : `<div class="muted" style="padding: 60px 10px;">Sin imagen archivada</div>`
          }
        </div>
        <div class="stack" style="gap: 14px;">
          <dl class="kv-list">
            <div class="kv-item"><dt>Estado</dt><dd>${Formatters.estadoPillHtml(rec.estado)}</dd></div>
            <div class="kv-item"><dt>Zona / Grupo</dt><dd>${Formatters.escapeHtml(Formatters.zonaLabel(rec.zona))} · ${Formatters.escapeHtml(rec.grupo)}</dd></div>
            <div class="kv-item"><dt>Serie / Número</dt><dd class="mono">${Formatters.escapeHtml(rec.serie || "—")} · ${Formatters.escapeHtml(rec.numero || "—")}</dd></div>
            <div class="kv-item"><dt>Código generado</dt><dd class="mono">${
              rec.codigo_generado
                ? `<button class="btn btn-xs mono copy-code-btn" data-code="${Formatters.escapeHtml(rec.codigo_generado)}">${Formatters.escapeHtml(rec.codigo_generado)} ⧉</button>`
                : "—"
            }</dd></div>
            <div class="kv-item"><dt>Valor</dt><dd>${Formatters.money(rec.valor)}</dd></div>
            <div class="kv-item"><dt>Motivo / Nota</dt><dd>${Formatters.escapeHtml(rec.motivo || "—")} · ${Formatters.escapeHtml(rec.nota || "—")}</dd></div>
            <div class="kv-item"><dt>Observaciones / PDV</dt><dd>${Formatters.escapeHtml(rec.observaciones || "—")}</dd></div>
            <div class="kv-item"><dt>Texto WhatsApp</dt><dd>${Formatters.escapeHtml(rec.texto_mensaje || "—")}</dd></div>
          </dl>
          <div class="kv-item"><dt>Detalle técnico</dt><dd>${Formatters.escapeHtml(rec.detalle || "—")}</dd></div>

          <div class="card" style="background: var(--surface-2); padding: 14px;">
            <div style="font-weight: 700; margin-bottom: 10px;">Enseñar al bot desde este caso</div>
            <div class="grid-2" style="gap: 10px;">
              <div>
                <label class="field-label">Tipo de enseñanza</label>
                <select id="modal-teach-tipo" class="select">
                  <option value="instruccion">Instrucción para Gemini</option>
                  <option value="motivo_patron">Palabra clave → Motivo/Nota</option>
                  <option value="pdv_alias">Alias PDV → Código oficial</option>
                  <option value="ignorar_patron">Ignorar texto similar</option>
                </select>
              </div>
              <div>
                <label class="field-label">Patrón / Palabra clave</label>
                <input id="modal-teach-patron" class="input" value="${Formatters.escapeHtml(rec.texto_mensaje || rec.observaciones || "")}" />
              </div>
            </div>
            <div id="modal-teach-text-wrap" style="margin-top: 10px;">
              <label class="field-label">Valor objetivo / Instrucción</label>
              <input id="modal-teach-valor" class="input" list="pdv-catalog-datalist" placeholder="Instrucción o código PDV oficial..." />
            </div>
            <div id="modal-teach-motivo-wrap" class="grid-2 hidden" style="margin-top: 10px; gap: 10px;">
              <div><label class="field-label">Motivo</label><select id="modal-teach-motivo" class="select">${motivoOpts}</select></div>
              <div><label class="field-label">Nota</label><select id="modal-teach-nota" class="select">${notaOpts}</select></div>
            </div>
            <div style="display: flex; justify-content: flex-end; margin-top: 12px;">
              <button id="btn-save-modal-teach" class="btn btn-primary btn-sm">Guardar enseñanza</button>
            </div>
          </div>
        </div>
      </div>`;

    const photoImg = document.getElementById("modal-photo-img") as HTMLImageElement | null;
    if (photoImg) {
      photoImg.addEventListener("click", () => {
        Formatters.byId<HTMLImageElement>("lightbox-img").src = photoImg.src;
        Formatters.byId<HTMLDivElement>("photo-lightbox").classList.remove("hidden");
      });
    }

    const teachTipo = Formatters.byId<HTMLSelectElement>("modal-teach-tipo");
    teachTipo.addEventListener("change", () => {
      const isMotivo = teachTipo.value === "motivo_patron";
      Formatters.byId<HTMLDivElement>("modal-teach-text-wrap").classList.toggle("hidden", isMotivo);
      Formatters.byId<HTMLDivElement>("modal-teach-motivo-wrap").classList.toggle("hidden", !isMotivo);
      if (teachTipo.value === "pdv_alias") {
        void this.ensureCatalogDatalist();
      }
    });

    Formatters.byId<HTMLButtonElement>("btn-save-modal-teach").addEventListener("click", async () => {
      try {
        const tipo = teachTipo.value;
        const patron = Formatters.byId<HTMLInputElement>("modal-teach-patron").value.trim();
        if (!patron) {
          this.toast.show("Ingresa un patrón o texto", "warn");
          return;
        }
        const valor_objetivo =
          tipo === "motivo_patron"
            ? `${Formatters.byId<HTMLSelectElement>("modal-teach-motivo").value}|${Formatters.byId<HTMLSelectElement>("modal-teach-nota").value}`
            : Formatters.byId<HTMLInputElement>("modal-teach-valor").value.trim();

        await this.api.createLearning({
          tipo,
          zona: rec.zona || "",
          patron,
          valor_objetivo,
          etiqueta: `Desde solicitud #${rec.id}`,
          solicitud_id: rec.id,
        });
        this.toast.show("Regla guardada para futuras solicitudes", "ok");
        await this.onLearningCreated();
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      }
    });

    Formatters.byId<HTMLDivElement>("detail-modal").classList.remove("hidden");
  }
}

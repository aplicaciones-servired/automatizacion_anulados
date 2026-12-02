import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import { ToastManager } from "../components/ToastManager.js";
import type { ProcessOutcomeItem, ProcessWebPhotoResponse, TabId } from "../types/api.js";
import { BaseView } from "./BaseView.js";

interface QueuedWebPhoto {
  id: number;
  name: string;
  dataUrl: string;
  sizeBytes: number;
}

export interface PhotoToolViewOptions {
  api: ApiClient;
  toast: ToastManager;
  isActiveTab: () => boolean;
  onProcessed: () => Promise<void> | void;
}

export class PhotoToolView extends BaseView {
  readonly tabId: TabId = "photo";
  readonly title = "Probar y Anular desde Foto";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly isActiveTab: () => boolean;
  private readonly onProcessed: () => Promise<void> | void;

  private queue: QueuedWebPhoto[] = [];
  private nextId = 1;
  private running = false;

  constructor(opts: PhotoToolViewOptions) {
    super();
    this.api = opts.api;
    this.toast = opts.toast;
    this.isActiveTab = opts.isActiveTab;
    this.onProcessed = opts.onProcessed;
  }

  mount(): void {
    const dropzone = Formatters.byId<HTMLElement>("photo-dropzone");
    const fileInput = Formatters.byId<HTMLInputElement>("photo-file-input");

    dropzone.addEventListener("click", () => {
      if (!this.running) fileInput.click();
    });
    dropzone.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && !this.running) {
        e.preventDefault();
        fileInput.click();
      }
    });
    dropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => {
      dropzone.classList.remove("dragover");
    });
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      const files = Array.from(e.dataTransfer?.files || []);
      void this.addFiles(files);
    });

    fileInput.addEventListener("change", () => {
      const files = Array.from(fileInput.files || []);
      fileInput.value = "";
      void this.addFiles(files);
    });

    document.addEventListener("paste", (e) => {
      if (!this.isActiveTab() || this.running) return;
      const items = Array.from(e.clipboardData?.items || []);
      const imageFiles: File[] = [];
      for (const item of items) {
        if (item.kind === "file" && item.type.startsWith("image/")) {
          const f = item.getAsFile();
          if (f) imageFiles.push(f);
        }
      }
      if (imageFiles.length > 0) {
        e.preventDefault();
        void this.addFiles(imageFiles, "Captura pegada");
      }
    });

    Formatters.byId<HTMLElement>("photo-queue-list").addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const removeBtn = target?.closest(".photo-remove-btn") as HTMLElement | null;
      if (removeBtn) {
        const id = Number(removeBtn.dataset.id || 0);
        this.queue = this.queue.filter((item) => item.id !== id);
        this.renderQueue();
        return;
      }
      const img = target?.closest("img") as HTMLImageElement | null;
      if (img) {
        this.openLightbox(img.src);
      }
    });

    Formatters.byId<HTMLElement>("photo-results").addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const img = target?.closest(".photo-result-thumb") as HTMLImageElement | null;
      if (img) {
        this.openLightbox(img.src);
      }
    });

    Formatters.byId<HTMLButtonElement>("btn-photo-annul").addEventListener("click", () => {
      void this.processQueue(false);
    });
    Formatters.byId<HTMLButtonElement>("btn-photo-simulate").addEventListener("click", () => {
      void this.processQueue(true);
    });
    Formatters.byId<HTMLButtonElement>("btn-photo-clear").addEventListener("click", () => {
      if (this.running) return;
      this.queue = [];
      this.renderQueue();
    });

    this.renderQueue();
  }

  onActivate(): void {
    this.renderQueue();
  }

  private openLightbox(src: string): void {
    Formatters.byId<HTMLImageElement>("lightbox-img").src = src;
    Formatters.byId<HTMLElement>("photo-lightbox").classList.remove("hidden");
  }

  private readFileAsDataUrl(file: File): Promise<string> {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error(`No se pudo leer ${file.name || "la imagen"}.`));
      reader.readAsDataURL(file);
    });
  }

  private async addFiles(files: File[], fallbackPrefix = "Imagen"): Promise<void> {
    const valid = files.filter((f) => f.type.startsWith("image/") || /\.(jpe?g|png|webp)$/i.test(f.name));
    if (valid.length === 0) {
      this.toast.show("Selecciona o pega archivos de imagen válidos (JPG, PNG o WEBP).", "warn");
      return;
    }

    let added = 0;
    for (const file of valid) {
      if (file.size > 12 * 1024 * 1024) {
        this.toast.show(`${file.name || fallbackPrefix} supera 12 MB.`, "err");
        continue;
      }
      try {
        const dataUrl = await this.readFileAsDataUrl(file);
        if (!dataUrl.startsWith("data:image/")) {
          this.toast.show(`Formato de imagen no soportado en ${file.name || fallbackPrefix}.`, "err");
          continue;
        }
        const id = this.nextId++;
        const cleanName = file.name && file.name !== "image.png" ? file.name : `${fallbackPrefix} #${id}`;
        this.queue.push({
          id,
          name: cleanName,
          dataUrl,
          sizeBytes: file.size,
        });
        added += 1;
      } catch (err) {
        this.toast.show(err instanceof Error ? err.message : String(err), "err");
      }
    }

    if (added > 0) {
      this.toast.show(`${added} ${added === 1 ? "imagen agregada" : "imágenes agregadas"} a la cola.`, "ok");
      this.renderQueue();
    }
  }

  private renderQueue(): void {
    const listEl = Formatters.byId<HTMLElement>("photo-queue-list");
    const badgeEl = Formatters.byId<HTMLElement>("photo-queue-badge");
    const annulBtn = Formatters.byId<HTMLButtonElement>("btn-photo-annul");
    const simBtn = Formatters.byId<HTMLButtonElement>("btn-photo-simulate");
    const clearBtn = Formatters.byId<HTMLButtonElement>("btn-photo-clear");

    const count = this.queue.length;
    badgeEl.textContent = `${count} en cola`;
    badgeEl.className = `pill ${count > 0 ? "pill-info" : "pill-muted"}`;

    annulBtn.disabled = this.running || count === 0;
    simBtn.disabled = this.running || count === 0;
    clearBtn.disabled = this.running || count === 0;

    listEl.classList.toggle("hidden", count === 0);
    if (count === 0) {
      listEl.innerHTML = "";
      return;
    }

    listEl.innerHTML = this.queue
      .map((item) => {
        const kb = Math.max(1, Math.round(item.sizeBytes / 1024));
        return `
          <div class="photo-thumb-card">
            <img src="${Formatters.escapeHtml(item.dataUrl)}" alt="${Formatters.escapeHtml(item.name)}" title="Clic para ampliar" />
            <div class="photo-thumb-meta">
              <span class="truncate" title="${Formatters.escapeHtml(item.name)}">${Formatters.escapeHtml(item.name)}</span>
              <span>${kb} KB</span>
            </div>
            <button class="btn btn-xs btn-err photo-remove-btn" data-id="${item.id}" ${this.running ? "disabled" : ""}>Quitar</button>
          </div>`;
      })
      .join("");
  }

  private async processQueue(simulate: boolean): Promise<void> {
    if (this.running || this.queue.length === 0) return;

    const zona = Formatters.byId<HTMLSelectElement>("photo-zona").value;
    const texto = Formatters.byId<HTMLInputElement>("photo-texto").value.trim();
    const progressEl = Formatters.byId<HTMLElement>("photo-progress");
    const resultsEl = Formatters.byId<HTMLElement>("photo-results");

    if (resultsEl.querySelector(".muted") && resultsEl.children.length === 1 && !resultsEl.querySelector(".photo-result-card")) {
      resultsEl.innerHTML = "";
    }

    const batch = [...this.queue];
    this.running = true;
    this.renderQueue();

    let realCount = 0;
    for (let i = 0; i < batch.length; i += 1) {
      const item = batch[i];
      progressEl.textContent = `${simulate ? "Simulando" : "Procesando"} ${i + 1} de ${batch.length}...`;
      try {
        const res = await this.api.processWebPhoto({
          zona,
          texto_mensaje: texto,
          image_data_url: item.dataUrl,
          simulate,
        });
        this.prependResultCard(item, zona, res);
        this.queue = this.queue.filter((q) => q.id !== item.id);
        this.renderQueue();
        if (!simulate) {
          realCount += 1;
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        this.prependErrorCard(item, zona, simulate, msg);
        this.toast.show(msg, "err");
      }
    }

    this.running = false;
    progressEl.textContent = `Completado (${batch.length})`;
    this.renderQueue();

    if (realCount > 0) {
      await Promise.resolve(this.onProcessed()).catch(() => undefined);
    }
  }

  private prependResultCard(item: QueuedWebPhoto, zona: string, res: ProcessWebPhotoResponse): void {
    const resultsEl = Formatters.byId<HTMLElement>("photo-results");
    const outcomes: ProcessOutcomeItem[] = res.outcomes || [];
    const modePill = res.simulate
      ? `<span class="pill pill-warn">SIMULACIÓN (sin guardar)</span>`
      : `<span class="pill pill-ok">PROCESADO REAL</span>`;

    const outcomesHtml = outcomes.length
      ? outcomes
          .map((o) => {
            const form = `${o.serie || ""}${o.numero || ""}` || "No identificado";
            const valorTxt = o.valor != null ? Formatters.money(o.valor) : "N/D";
            const codeBtn = o.codigo_generado
              ? `<button class="btn btn-xs copy-code-btn" data-code="${Formatters.escapeHtml(o.codigo_generado)}" title="Copiar código">${Formatters.escapeHtml(o.codigo_generado)}</button>`
              : `<span class="muted">—</span>`;
            const recBtn = o.record_id
              ? `<button class="btn btn-xs view-rec-btn" data-id="${o.record_id}">Ver #${o.record_id}</button>`
              : "";
            const motTxt = [o.motivo, o.nota].filter(Boolean).join(" · ");
            return `
              <div class="zone-box" style="display: flex; flex-direction: column; gap: 6px;">
                <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;">
                  <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                    ${Formatters.estadoPillHtml(o.estado)}
                    <strong class="mono">${Formatters.escapeHtml(form)}</strong>
                    <span class="mono soft">${Formatters.escapeHtml(valorTxt)}</span>
                  </div>
                  <div style="display: flex; align-items: center; gap: 6px;">
                    ${codeBtn}
                    ${recBtn}
                  </div>
                </div>
                ${motTxt ? `<div style="font-size: 12.5px;"><strong>Motivo:</strong> ${Formatters.escapeHtml(motTxt)}</div>` : ""}
                ${o.observaciones ? `<div style="font-size: 12px;" class="muted"><strong>Obs:</strong> ${Formatters.escapeHtml(o.observaciones)}</div>` : ""}
                ${o.detalle ? `<div style="font-size: 12.5px;">${Formatters.escapeHtml(o.detalle)}</div>` : ""}
              </div>`;
          })
          .join("")
      : `<div class="muted" style="font-size: 12.5px;">Sin resultados devueltos.</div>`;

    const replyHtml = res.reply_text
      ? `<pre class="photo-wa-preview">${Formatters.escapeHtml(res.reply_text)}</pre>`
      : `<div class="muted" style="font-size: 12px;">Sin mensaje al grupo (silencioso: ignorado, duplicado o error técnico).</div>`;

    const card = document.createElement("div");
    card.className = "photo-result-card";
    card.innerHTML = `
      <div class="photo-result-head">
        <img class="photo-result-thumb" src="${Formatters.escapeHtml(item.dataUrl)}" alt="${Formatters.escapeHtml(item.name)}" title="Clic para ampliar" />
        <div style="flex: 1; min-width: 0;">
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;">
            <strong>${Formatters.escapeHtml(item.name)}</strong>
            ${modePill}
          </div>
          <div class="muted" style="font-size: 12px; margin-top: 2px;">${Formatters.escapeHtml(Formatters.zonaLabel(zona))}</div>
        </div>
      </div>
      ${outcomesHtml}
      ${replyHtml}
    `;
    resultsEl.prepend(card);
  }

  private prependErrorCard(item: QueuedWebPhoto, zona: string, simulate: boolean, errorMsg: string): void {
    const resultsEl = Formatters.byId<HTMLElement>("photo-results");
    const card = document.createElement("div");
    card.className = "photo-result-card";
    card.innerHTML = `
      <div class="photo-result-head">
        <img class="photo-result-thumb" src="${Formatters.escapeHtml(item.dataUrl)}" alt="${Formatters.escapeHtml(item.name)}" />
        <div style="flex: 1; min-width: 0;">
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;">
            <strong>${Formatters.escapeHtml(item.name)}</strong>
            <span class="pill pill-err">${simulate ? "ERROR EN SIMULACIÓN" : "ERROR"}</span>
          </div>
          <div class="muted" style="font-size: 12px; margin-top: 2px;">${Formatters.escapeHtml(Formatters.zonaLabel(zona))}</div>
        </div>
      </div>
      <div style="font-size: 12.5px; color: var(--err);">${Formatters.escapeHtml(errorMsg)}</div>
    `;
    resultsEl.prepend(card);
  }
}

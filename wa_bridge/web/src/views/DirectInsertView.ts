import { ToastManager } from "../components/ToastManager.js";
import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import {
  VALID_MOTIVOS,
  VALID_NOTAS,
  VALID_SERIES,
  type DirectAnalyzeResponse,
  type DirectExtractedCandidate,
  type DirectLookupInfo,
  type ProcessOutcomeItem,
  type TabId,
} from "../types/api.js";
import { BaseView } from "./BaseView.js";

export interface DirectInsertViewOptions {
  api: ApiClient;
  toast: ToastManager;
  isActiveTab: () => boolean;
  onInserted: () => Promise<void> | void;
}

export class DirectInsertView extends BaseView {
  readonly tabId: TabId = "direct";
  readonly title = "Inserción Directa a Base de Datos";

  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly isActiveTab: () => boolean;
  private readonly onInserted: () => Promise<void> | void;

  private currentDataUrl = "";
  private currentFileName = "";
  private serverFotoName = "";
  private busy = false;
  private candidates: DirectExtractedCandidate[] = [];

  constructor(opts: DirectInsertViewOptions) {
    super();
    this.api = opts.api;
    this.toast = opts.toast;
    this.isActiveTab = opts.isActiveTab;
    this.onInserted = opts.onInserted;
  }

  mount(): void {
    this.populateSelects();

    const dropzone = Formatters.byId<HTMLElement>("direct-dropzone");
    const fileInput = Formatters.byId<HTMLInputElement>("direct-file-input");

    dropzone.addEventListener("click", () => {
      if (!this.busy) fileInput.click();
    });
    dropzone.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && !this.busy) {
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
      const file = e.dataTransfer?.files?.[0];
      if (file) void this.loadFile(file);
    });

    fileInput.addEventListener("change", () => {
      const file = fileInput.files?.[0];
      fileInput.value = "";
      if (file) void this.loadFile(file);
    });

    document.addEventListener("paste", (e) => {
      if (!this.isActiveTab() || this.busy) return;
      const items = Array.from(e.clipboardData?.items || []);
      for (const item of items) {
        if (item.kind === "file" && item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (file) {
            e.preventDefault();
            void this.loadFile(file, "Captura pegada");
            break;
          }
        }
      }
    });

    Formatters.byId<HTMLImageElement>("direct-preview-img").addEventListener("click", (e) => {
      const src = (e.currentTarget as HTMLImageElement).src;
      if (!src) return;
      Formatters.byId<HTMLImageElement>("lightbox-img").src = src;
      Formatters.byId<HTMLElement>("photo-lightbox").classList.remove("hidden");
    });

    Formatters.byId<HTMLButtonElement>("btn-direct-clear-photo").addEventListener("click", () => {
      if (this.busy) return;
      this.clearPhoto();
    });

    Formatters.byId<HTMLButtonElement>("btn-direct-analyze").addEventListener("click", () => {
      void this.analyzeCurrentPhoto(false);
    });

    Formatters.byId<HTMLButtonElement>("btn-direct-quick-insert").addEventListener("click", () => {
      void this.analyzeCurrentPhoto(true);
    });

    Formatters.byId<HTMLButtonElement>("btn-direct-lookup").addEventListener("click", () => {
      void this.lookupFormOracle();
    });

    Formatters.byId<HTMLButtonElement>("btn-direct-insert").addEventListener("click", () => {
      void this.submitDirectInsert();
    });

    Formatters.byId<HTMLElement>("direct-candidates-wrap").addEventListener("click", (e) => {
      const btn = (e.target as HTMLElement | null)?.closest(".direct-cand-btn") as HTMLElement | null;
      if (!btn || this.busy) return;
      const idx = Number(btn.dataset.idx ?? -1);
      const cand = this.candidates[idx];
      if (!cand) return;
      this.applyCandidate(cand);
      if (cand.serie && cand.numero) {
        void this.lookupFormOracle();
      }
    });

    this.syncButtons();
  }

  onActivate(): void {
    this.syncButtons();
  }

  private populateSelects(): void {
    Formatters.byId<HTMLSelectElement>("direct-serie").innerHTML = VALID_SERIES.map(
      (s) => `<option value="${Formatters.escapeHtml(s)}">${Formatters.escapeHtml(s)}</option>`
    ).join("");
    Formatters.byId<HTMLSelectElement>("direct-motivo").innerHTML = [
      `<option value="">-- Selecciona motivo --</option>`,
      ...VALID_MOTIVOS.map((m) => `<option value="${Formatters.escapeHtml(m)}">${Formatters.escapeHtml(m)}</option>`),
    ].join("");
    Formatters.byId<HTMLSelectElement>("direct-nota").innerHTML = [
      `<option value="">-- Selecciona causal --</option>`,
      ...VALID_NOTAS.map((n) => `<option value="${Formatters.escapeHtml(n)}">${Formatters.escapeHtml(n)}</option>`),
    ].join("");
  }

  private setBusy(flag: boolean, statusText = "Listo"): void {
    this.busy = flag;
    Formatters.byId<HTMLElement>("direct-progress").textContent = statusText;
    this.syncButtons();
  }

  private syncButtons(): void {
    const hasPhoto = Boolean(this.currentDataUrl);
    Formatters.byId<HTMLButtonElement>("btn-direct-analyze").disabled = this.busy || !hasPhoto;
    Formatters.byId<HTMLButtonElement>("btn-direct-quick-insert").disabled = this.busy || !hasPhoto;
    Formatters.byId<HTMLButtonElement>("btn-direct-clear-photo").disabled = this.busy || !hasPhoto;
    Formatters.byId<HTMLButtonElement>("btn-direct-lookup").disabled = this.busy;
    Formatters.byId<HTMLButtonElement>("btn-direct-insert").disabled = this.busy;
  }

  private readFileAsDataUrl(file: File): Promise<string> {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error(`No se pudo leer ${file.name || "la imagen"}.`));
      reader.readAsDataURL(file);
    });
  }

  private async loadFile(file: File, fallbackName = "Imagen"): Promise<void> {
    if (!(file.type.startsWith("image/") || /\.(jpe?g|png|webp)$/i.test(file.name))) {
      this.toast.show("Selecciona o pega una imagen válida (JPG, PNG o WEBP).", "warn");
      return;
    }
    if (file.size > 12 * 1024 * 1024) {
      this.toast.show("La imagen supera el límite de 12 MB.", "err");
      return;
    }

    try {
      const dataUrl = await this.readFileAsDataUrl(file);
      if (!dataUrl.startsWith("data:image/")) {
        this.toast.show("Formato de imagen no soportado.", "err");
        return;
      }
      this.currentDataUrl = dataUrl;
      this.currentFileName = file.name && file.name !== "image.png" ? file.name : fallbackName;
      this.serverFotoName = "";

      Formatters.byId<HTMLImageElement>("direct-preview-img").src = dataUrl;
      Formatters.byId<HTMLElement>("direct-file-label").textContent = `${this.currentFileName} (${Math.max(
        1,
        Math.round(file.size / 1024)
      )} KB)`;
      Formatters.byId<HTMLElement>("direct-preview-wrap").classList.remove("hidden");
      const pill = Formatters.byId<HTMLElement>("direct-status-pill");
      pill.textContent = "Foto cargada";
      pill.className = "pill pill-info";
      this.syncButtons();

      const autoRead = Formatters.byId<HTMLInputElement>("direct-auto-read").checked;
      if (autoRead) {
        await this.analyzeCurrentPhoto(false);
      }
    } catch (err) {
      this.toast.show(err instanceof Error ? err.message : String(err), "err");
    }
  }

  private clearPhoto(): void {
    this.currentDataUrl = "";
    this.currentFileName = "";
    this.serverFotoName = "";
    this.candidates = [];
    Formatters.byId<HTMLImageElement>("direct-preview-img").src = "";
    Formatters.byId<HTMLElement>("direct-preview-wrap").classList.add("hidden");
    Formatters.byId<HTMLElement>("direct-candidates-wrap").classList.add("hidden");
    Formatters.byId<HTMLElement>("direct-candidates-wrap").innerHTML = "";
    const pill = Formatters.byId<HTMLElement>("direct-status-pill");
    pill.textContent = "Sin foto";
    pill.className = "pill pill-muted";
    this.syncButtons();
  }

  private applyCandidate(cand: DirectExtractedCandidate): void {
    if (cand.suggested_zona === "39628" || cand.suggested_zona === "39627") {
      Formatters.byId<HTMLSelectElement>("direct-zona").value = cand.suggested_zona;
    }
    if (cand.serie && VALID_SERIES.includes(cand.serie)) {
      Formatters.byId<HTMLSelectElement>("direct-serie").value = cand.serie;
    }
    Formatters.byId<HTMLInputElement>("direct-numero").value = cand.numero || "";
    Formatters.byId<HTMLSelectElement>("direct-motivo").value = VALID_MOTIVOS.includes(cand.motivo) ? cand.motivo : "";
    Formatters.byId<HTMLSelectElement>("direct-nota").value = VALID_NOTAS.includes(cand.nota) ? cand.nota : "";
    Formatters.byId<HTMLInputElement>("direct-obs").value = cand.observaciones || "";
  }

  private renderLookupSummary(
    lookup: DirectLookupInfo | null,
    opts: { error?: string; motor?: string; explicacion?: string } = {}
  ): void {
    const box = Formatters.byId<HTMLElement>("direct-lookup-box");
    if (opts.error) {
      box.className = "";
      box.style.background = "var(--err-soft)";
      box.style.color = "var(--err)";
      box.innerHTML = `<strong>Error consultando Oracle/MySQL:</strong> ${Formatters.escapeHtml(opts.error)}`;
      return;
    }

    if (!lookup) {
      box.className = "muted";
      box.style.background = "var(--surface-2)";
      box.style.color = "";
      box.innerHTML = opts.explicacion
        ? `<strong>Lectura Gemini (${Formatters.escapeHtml(opts.motor || "")}):</strong> ${Formatters.escapeHtml(opts.explicacion)}`
        : `Sin consulta Oracle todavía.`;
      return;
    }

    if (lookup.not_found || !lookup.found) {
      box.className = "";
      box.style.background = "var(--err-soft)";
      box.style.color = "var(--err)";
      box.innerHTML = `<strong>No encontrado en Oracle:</strong> El formulario <span class="mono">${Formatters.escapeHtml(
        `${lookup.serie}${lookup.numero}`
      )}</span> no figura para ${Formatters.escapeHtml(Formatters.zonaLabel(lookup.zona))}.`;
      return;
    }

    const alerts: string[] = [];
    if (lookup.already_annulled) {
      alerts.push(
        `<div style="color: var(--err); font-weight: 700; margin-top: 6px;">Ya registrado en BD: código #${Formatters.escapeHtml(
          lookup.existing_codigo || ""
        )} (${Formatters.escapeHtml(lookup.alert_message || "duplicado")})</div>`
      );
    } else if (lookup.closed) {
      alerts.push(
        `<div style="color: var(--warn); font-weight: 600; margin-top: 6px;">Aviso: Lotería marcada como cerrada en hora límite (${Formatters.escapeHtml(
          lookup.hora_final
        )}), pero inserción directa permite registrarlo en BD si aún corresponde.</div>`
      );
    }

    box.className = "";
    box.style.background = lookup.already_annulled ? "var(--err-soft)" : "var(--ok-soft)";
    box.style.color = "";
    box.innerHTML = `
      <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;">
        <strong>Oracle OK · <span class="mono">${Formatters.escapeHtml(lookup.serie_completa || `${lookup.serie}${lookup.numero}`)}</span></strong>
        <span class="pill ${lookup.already_annulled ? "pill-err" : "pill-ok"}">${Formatters.escapeHtml(
          lookup.estado_badge || "DISPONIBLE"
        )}</span>
      </div>
      <div style="margin-top: 6px; display: flex; gap: 14px; flex-wrap: wrap;">
        <span><strong>Valor:</strong> ${Formatters.money(lookup.valor)}</span>
        <span><strong>Lotería:</strong> ${Formatters.escapeHtml(lookup.loteria || "—")}</span>
        <span><strong>Cierre:</strong> ${Formatters.escapeHtml(`${lookup.fecha_sorteo} ${lookup.hora_final}`.trim() || "—")}</span>
        <span><strong>Vendedor:</strong> ${Formatters.escapeHtml(lookup.vendedor || lookup.documento || "—")}</span>
      </div>
      ${opts.explicacion ? `<div class="muted" style="margin-top: 4px; font-size: 11.5px;">${Formatters.escapeHtml(opts.explicacion)}</div>` : ""}
      ${alerts.join("")}
    `;
  }

  private renderCandidates(cands: DirectExtractedCandidate[]): void {
    const wrap = Formatters.byId<HTMLElement>("direct-candidates-wrap");
    this.candidates = cands || [];
    if (this.candidates.length <= 1) {
      wrap.classList.add("hidden");
      wrap.innerHTML = "";
      return;
    }
    wrap.classList.remove("hidden");
    wrap.innerHTML =
      `<span class="muted" style="font-size: 12px; align-self: center;">Formularios en la foto:</span>` +
      this.candidates
        .map(
          (c, idx) =>
            `<button type="button" class="btn btn-xs direct-cand-btn" data-idx="${idx}">${Formatters.escapeHtml(
              `${c.serie || "?"}${c.numero || ""}`
            )}</button>`
        )
        .join("");
  }

  private async analyzeCurrentPhoto(insertAfter: boolean): Promise<void> {
    if (!this.currentDataUrl || this.busy) return;
    const zona = Formatters.byId<HTMLSelectElement>("direct-zona").value;
    const texto = Formatters.byId<HTMLInputElement>("direct-texto").value.trim();

    this.setBusy(true, insertAfter ? "Leyendo foto e insertando..." : "Leyendo foto con Gemini y Oracle...");
    try {
      const res: DirectAnalyzeResponse = await this.api.directAnalyzePhoto({
        zona,
        image_data_url: this.currentDataUrl,
        texto_mensaje: texto,
      });
      this.serverFotoName = res.foto_name || "";
      this.renderCandidates(res.candidates || []);

      if (res.extracted) {
        this.applyCandidate(res.extracted);
      } else if (res.suggested_zona === "39628" || res.suggested_zona === "39627") {
        Formatters.byId<HTMLSelectElement>("direct-zona").value = res.suggested_zona;
      }

      if (res.suggested_observaciones) {
        Formatters.byId<HTMLInputElement>("direct-obs").value = res.suggested_observaciones;
      }

      this.renderLookupSummary(res.lookup, {
        error: res.lookup_error,
        motor: res.motor,
        explicacion: res.explicacion,
      });

      const pill = Formatters.byId<HTMLElement>("direct-status-pill");
      if (res.lookup && res.lookup.found && !res.lookup.already_annulled) {
        pill.textContent = "Listo para insertar";
        pill.className = "pill pill-ok";
      } else if (res.lookup?.already_annulled) {
        pill.textContent = "Ya existe en BD";
        pill.className = "pill pill-err";
      } else {
        pill.textContent = "Revisar datos";
        pill.className = "pill pill-warn";
      }

      if (!insertAfter) {
        this.setBusy(false, "Lectura completada");
        return;
      }

      const serie = Formatters.byId<HTMLSelectElement>("direct-serie").value.trim();
      const numero = Formatters.byId<HTMLInputElement>("direct-numero").value.trim();
      const motivo = Formatters.byId<HTMLSelectElement>("direct-motivo").value.trim();
      const nota = Formatters.byId<HTMLSelectElement>("direct-nota").value.trim();

      if (!res.lookup || !res.lookup.found) {
        this.setBusy(false, "No encontrado en Oracle");
        this.toast.show("No se pudo insertar automáticamente: revisa serie/número en Oracle.", "warn");
        return;
      }
      if (res.lookup.already_annulled) {
        this.setBusy(false, "Ya registrado");
        this.toast.show(`Ya está anulado con código #${res.lookup.existing_codigo || ""}.`, "warn");
        return;
      }
      if (!serie || !numero || !motivo || !nota) {
        this.setBusy(false, "Faltan datos");
        this.toast.show("Completa Motivo y Causal y pulsa 'Insertar directo en BD'.", "warn");
        return;
      }

      this.setBusy(false, "Insertando...");
      await this.submitDirectInsert();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.toast.show(msg, "err");
      this.setBusy(false, "Error al analizar");
    }
  }

  private async lookupFormOracle(): Promise<void> {
    if (this.busy) return;
    const zona = Formatters.byId<HTMLSelectElement>("direct-zona").value;
    const serie = Formatters.byId<HTMLSelectElement>("direct-serie").value.trim();
    const numero = Formatters.byId<HTMLInputElement>("direct-numero").value.trim();
    if (!serie || !numero) {
      this.toast.show("Ingresa serie y número para consultar Oracle.", "warn");
      return;
    }

    this.setBusy(true, "Consultando Oracle...");
    try {
      const res = await this.api.directLookup({ zona, serie, numero });
      this.renderLookupSummary(res.lookup);
      const obsEl = Formatters.byId<HTMLInputElement>("direct-obs");
      if (!obsEl.value.trim() && res.pdv_label) {
        obsEl.value = res.pdv_label;
      }
      this.setBusy(false, "Oracle consultado");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.renderLookupSummary(null, { error: msg });
      this.toast.show(msg, "err");
      this.setBusy(false, "Error Oracle");
    }
  }

  private async submitDirectInsert(): Promise<void> {
    if (this.busy) return;
    const zona = Formatters.byId<HTMLSelectElement>("direct-zona").value;
    const serie = Formatters.byId<HTMLSelectElement>("direct-serie").value.trim();
    const numero = Formatters.byId<HTMLInputElement>("direct-numero").value.trim();
    const motivo = Formatters.byId<HTMLSelectElement>("direct-motivo").value.trim();
    const nota = Formatters.byId<HTMLSelectElement>("direct-nota").value.trim();
    const observaciones = Formatters.byId<HTMLInputElement>("direct-obs").value.trim();
    const texto = Formatters.byId<HTMLInputElement>("direct-texto").value.trim();

    if (!serie || !numero || !motivo || !nota) {
      this.toast.show("Completa serie, número, motivo y causal antes de insertar.", "warn");
      return;
    }

    this.setBusy(true, "Insertando en BD...");
    try {
      const res = await this.api.directInsert({
        zona,
        serie,
        numero,
        motivo,
        nota,
        observaciones,
        texto_mensaje: texto,
        foto_name: this.serverFotoName || undefined,
        image_data_url: !this.serverFotoName && this.currentDataUrl ? this.currentDataUrl : undefined,
      });
      const out = res.outcome;
      this.prependHistory(out);
      this.toast.show(
        `Anulación insertada en BD · Código #${out?.codigo_generado || "OK"} (${out?.serie || ""}${out?.numero || ""})`,
        "ok"
      );
      this.clearPhoto();
      Formatters.byId<HTMLInputElement>("direct-numero").value = "";
      Formatters.byId<HTMLInputElement>("direct-obs").value = "";
      Formatters.byId<HTMLInputElement>("direct-texto").value = "";
      this.renderLookupSummary(null);
      this.setBusy(false, `Insertado #${out?.codigo_generado || "OK"}`);
      await Promise.resolve(this.onInserted()).catch(() => undefined);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.toast.show(msg, "err");
      this.setBusy(false, "Error al insertar");
    }
  }

  private prependHistory(out: ProcessOutcomeItem | null): void {
    if (!out) return;
    const listEl = Formatters.byId<HTMLElement>("direct-history");
    if (listEl.querySelector(".muted") && !listEl.querySelector(".photo-result-card")) {
      listEl.innerHTML = "";
    }
    const card = document.createElement("div");
    card.className = "photo-result-card";
    const codigo = out.codigo_generado
      ? `<button class="btn btn-xs mono copy-code-btn" data-code="${Formatters.escapeHtml(out.codigo_generado)}">#${Formatters.escapeHtml(out.codigo_generado)} ⧉</button>`
      : "";
    const verBtn = out.record_id
      ? `<button class="btn btn-xs btn-primary view-rec-btn" data-id="${out.record_id}">Ver #${out.record_id}</button>`
      : "";
    card.innerHTML = `
      <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;">
        <div style="display: flex; align-items: center; gap: 8px;">
          ${Formatters.estadoPillHtml(out.estado)}
          <strong class="mono">${Formatters.escapeHtml(`${out.serie || ""}${out.numero || ""}`)}</strong>
          <span>${Formatters.money(out.valor)}</span>
        </div>
        <div style="display: flex; gap: 6px; align-items: center;">
          ${codigo}
          ${verBtn}
        </div>
      </div>
      <div class="muted" style="font-size: 12px; margin-top: 6px;">
        <strong>${Formatters.escapeHtml(out.motivo || "")}</strong> · ${Formatters.escapeHtml(out.nota || "")}${
          out.observaciones ? ` · ${Formatters.escapeHtml(out.observaciones)}` : ""
        }
      </div>
      <div class="muted" style="font-size: 11.5px; margin-top: 4px;">${Formatters.escapeHtml(out.detalle || "")}</div>
    `;
    listEl.prepend(card);
  }
}

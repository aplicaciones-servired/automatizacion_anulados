import { ApiClient } from "../core/ApiClient.js";
import { Formatters } from "../core/Formatters.js";
import {
  VALID_ESTADOS,
  VALID_MOTIVOS,
  VALID_NOTAS,
  VALID_SERIES,
  type RecordItem,
  type WaReplyResult,
} from "../types/api.js";
import { ToastManager } from "./ToastManager.js";

export class RecordModal {
  private readonly api: ApiClient;
  private readonly toast: ToastManager;
  private readonly ensureCatalogDatalist: () => Promise<void>;
  private readonly onLearningCreated: () => Promise<void>;
  private readonly onRecordUpdated: () => Promise<void>;

  constructor(options: {
    api: ApiClient;
    toast: ToastManager;
    ensureCatalogDatalist: () => Promise<void>;
    onLearningCreated: () => Promise<void>;
    onRecordUpdated: () => Promise<void>;
  }) {
    this.api = options.api;
    this.toast = options.toast;
    this.ensureCatalogDatalist = options.ensureCatalogDatalist;
    this.onLearningCreated = options.onLearningCreated;
    this.onRecordUpdated = options.onRecordUpdated;
  }

  private static formatWaReplyNote(waReply?: WaReplyResult | null): string {
    if (!waReply) return "";
    if (waReply.sent) return " · Respuesta enviada a WhatsApp";
    return waReply.reason ? ` · WhatsApp: ${waReply.reason}` : "";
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

  async open(id: number | string, options?: { openEdit?: boolean }): Promise<void> {
    const rec: RecordItem = await this.api.getRecord(id);
    Formatters.byId<HTMLElement>("modal-title").textContent = `Solicitud #${rec.id} · ${rec.estado || ""}`;

    const photoUrl = rec.foto_name ? `/api/photo/${encodeURIComponent(rec.foto_name)}` : "";
    const recSerie = String(rec.serie || "").trim().toUpperCase();
    const recEstado = String(rec.estado || "").trim().toUpperCase();
    const recMotivo = String(rec.motivo || "").trim().toUpperCase();
    const recNota = String(rec.nota || "").trim();

    const serieOpts = VALID_SERIES.map(
      (s) =>
        `<option value="${Formatters.escapeHtml(s)}" ${s === recSerie ? "selected" : ""}>${Formatters.escapeHtml(s)}</option>`
    ).join("");
    const editSeriesList =
      recSerie && !VALID_SERIES.includes(recSerie) ? [recSerie, ...VALID_SERIES] : [...VALID_SERIES];
    const editSerieOpts = [
      `<option value="" ${!recSerie ? "selected" : ""}>—</option>`,
      ...editSeriesList.map(
        (s) =>
          `<option value="${Formatters.escapeHtml(s)}" ${s === recSerie ? "selected" : ""}>${Formatters.escapeHtml(s)}</option>`
      ),
    ].join("");

    const editEstadosList =
      recEstado && !VALID_ESTADOS.includes(recEstado) ? [recEstado, ...VALID_ESTADOS] : [...VALID_ESTADOS];
    const editEstadoOpts = editEstadosList
      .map(
        (st) =>
          `<option value="${Formatters.escapeHtml(st)}" ${st === recEstado ? "selected" : ""}>${Formatters.escapeHtml(st)}</option>`
      )
      .join("");

    const motivoOpts = VALID_MOTIVOS.map(
      (m) =>
        `<option value="${Formatters.escapeHtml(m)}" ${m === recMotivo ? "selected" : ""}>${Formatters.escapeHtml(m)}</option>`
    ).join("");
    const editMotivoOpts = [
      `<option value="" ${!recMotivo ? "selected" : ""}>— Sin motivo —</option>`,
      motivoOpts,
    ].join("");

    const notaOpts = VALID_NOTAS.map(
      (n) =>
        `<option value="${Formatters.escapeHtml(n)}" ${n === recNota ? "selected" : ""}>${Formatters.escapeHtml(n)}</option>`
    ).join("");
    const editNotaOpts = [
      `<option value="" ${!recNota ? "selected" : ""}>— Sin causal —</option>`,
      notaOpts,
    ].join("");

    const canSyncDbInitial = recEstado === "ANULADO" && /^\d+$/.test(String(rec.codigo_generado || "").trim());

    const editCardHtml = `
      <div class="card" style="background: var(--surface-2); padding: 14px;">
        <details id="modal-edit-details" ${options?.openEdit ? "open" : ""}>
          <summary style="cursor: pointer; font-weight: 700; font-size: 13.5px; padding: 2px 0;">
            Editar registro
          </summary>
          <div class="stack" style="gap: 10px; margin-top: 12px;">
            <div class="grid-3" style="gap: 8px;">
              <div>
                <label class="field-label" for="modal-edit-zona">Empresa / Zona</label>
                <select id="modal-edit-zona" class="select">
                  <option value="39628" ${rec.zona === "39628" ? "selected" : ""}>SERVIRED (39628)</option>
                  <option value="39627" ${rec.zona === "39627" ? "selected" : ""}>MULTIRED (39627)</option>
                </select>
              </div>
              <div>
                <label class="field-label" for="modal-edit-estado">Estado</label>
                <select id="modal-edit-estado" class="select">${editEstadoOpts}</select>
              </div>
              <div>
                <label class="field-label" for="modal-edit-codigo">Código generado</label>
                <input id="modal-edit-codigo" class="input mono" value="${Formatters.escapeHtml(
                  rec.codigo_generado || ""
                )}" placeholder="Ej: 28003" />
              </div>
            </div>
            <div class="grid-3" style="gap: 8px;">
              <div>
                <label class="field-label" for="modal-edit-serie">Serie</label>
                <select id="modal-edit-serie" class="select">${editSerieOpts}</select>
              </div>
              <div>
                <label class="field-label" for="modal-edit-numero">Número</label>
                <input id="modal-edit-numero" class="input mono" value="${Formatters.escapeHtml(
                  rec.numero || ""
                )}" placeholder="0005454690" />
              </div>
              <div>
                <label class="field-label" for="modal-edit-valor">Valor ($)</label>
                <input id="modal-edit-valor" type="number" min="0" step="100" class="input mono" value="${
                  rec.valor !== undefined && rec.valor !== null ? Math.round(Number(rec.valor)) : ""
                }" placeholder="Vacío = sin valor" />
              </div>
            </div>
            <div class="grid-2" style="gap: 8px;">
              <div>
                <label class="field-label" for="modal-edit-motivo">Motivo</label>
                <select id="modal-edit-motivo" class="select">${editMotivoOpts}</select>
              </div>
              <div>
                <label class="field-label" for="modal-edit-nota">Nota / Causal</label>
                <select id="modal-edit-nota" class="select">${editNotaOpts}</select>
              </div>
            </div>
            <div class="grid-2" style="gap: 8px;">
              <div>
                <label class="field-label" for="modal-edit-obs">Observaciones / PDV</label>
                <input id="modal-edit-obs" class="input" value="${Formatters.escapeHtml(
                  rec.observaciones || ""
                )}" placeholder="Ej: MOVIL - ESTHER JULIA" />
              </div>
              <div>
                <label class="field-label" for="modal-edit-remitente">Solicitante</label>
                <input id="modal-edit-remitente" class="input" value="${Formatters.escapeHtml(
                  rec.remitente || ""
                )}" placeholder="Nombre o número" />
              </div>
            </div>
            <div>
              <label class="field-label" for="modal-edit-texto">Texto WhatsApp</label>
              <input id="modal-edit-texto" class="input" value="${Formatters.escapeHtml(
                rec.texto_mensaje || ""
              )}" />
            </div>
            <div>
              <label class="field-label" for="modal-edit-detalle">Detalle técnico</label>
              <textarea id="modal-edit-detalle" class="input" rows="2">${Formatters.escapeHtml(
                rec.detalle || ""
              )}</textarea>
            </div>
            <div id="modal-edit-sync-wrap" class="${canSyncDbInitial ? "" : "hidden"}">
              <label style="display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; cursor: pointer;">
                <input id="modal-edit-sync-db" type="checkbox" ${canSyncDbInitial ? "checked" : ""} />
                Sincronizar Motivo, Causal y Observaciones en BD Control de Anulados (MySQL)
              </label>
            </div>
            <div style="display: flex; justify-content: flex-end;">
              <button id="btn-save-edit-record" class="btn btn-primary btn-sm">Guardar cambios</button>
            </div>
          </div>
        </details>
      </div>`;

    const estadoUpper = String(rec.estado || "").toUpperCase();
    const isPendingState = estadoUpper === "REVISION_MANUAL" || estadoUpper === "ERROR";
    const isResolved = Boolean(rec.resuelto_at);
    const resolutionHtml = isResolved
      ? `<span class="pill pill-ok">Resuelto</span> <span class="muted" style="font-size: 11.5px;">${Formatters.escapeHtml(
          Formatters.dateTime(rec.resuelto_at)
        )}${rec.resuelto_nota ? ` · ${Formatters.escapeHtml(rec.resuelto_nota)}` : ""}</span>`
      : isPendingState
        ? `<span class="pill pill-warn">Pendiente de gestión</span>`
        : "—";

    const manageCardHtml =
      estadoUpper !== "ANULADO"
        ? `
          <div class="card" style="background: var(--surface-2); padding: 14px;">
            <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px;">
              <div style="font-weight: 700;">Gestionar solicitud</div>
              ${
                isPendingState || isResolved
                  ? `<button id="btn-toggle-resolve-record" class="btn btn-xs ${
                      isResolved ? "btn-warn" : "btn-ok"
                    }">${isResolved ? "Reabrir pendiente" : "Marcar como resuelto"}</button>`
                  : ""
              }
            </div>

            <div class="stack" style="gap: 10px;">
              <div>
                <label class="field-label" for="modal-reprocess-texto">Texto para reintentar con Gemini (opcional)</label>
                <div style="display: flex; gap: 8px; flex-wrap: wrap;">
                  <input id="modal-reprocess-texto" class="input" style="flex: 1; min-width: 180px;" value="${Formatters.escapeHtml(
                    rec.texto_mensaje || ""
                  )}" placeholder="Ej: se acabo el rollo, error de loteria..." />
                  <button id="btn-reprocess-record" class="btn btn-primary btn-sm" ${
                    rec.foto_name ? "" : "disabled title='No hay foto archivada en disco'"
                  }>Reprocesar con Gemini</button>
                </div>
              </div>

              <label style="display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; cursor: pointer;">
                <input id="modal-send-wa-reply" type="checkbox" checked />
                Responder resultado en el grupo de WhatsApp
              </label>

              <details ${isPendingState ? "open" : ""}>
                <summary style="cursor: pointer; font-weight: 600; font-size: 13px; padding: 4px 0;">
                  Corregir datos y anular manualmente
                </summary>
                <div class="stack" style="gap: 10px; margin-top: 10px;">
                  <div class="grid-3" style="gap: 8px;">
                    <div>
                      <label class="field-label" for="modal-fix-serie">Serie</label>
                      <select id="modal-fix-serie" class="select">${serieOpts}</select>
                    </div>
                    <div>
                      <label class="field-label" for="modal-fix-numero">Número (10 dígitos)</label>
                      <input id="modal-fix-numero" class="input mono" value="${Formatters.escapeHtml(
                        rec.numero || ""
                      )}" placeholder="0005454690" />
                    </div>
                    <div>
                      <label class="field-label" for="modal-fix-valor">Valor foto (opcional)</label>
                      <input id="modal-fix-valor" type="number" min="0" step="100" class="input mono" value="${
                        rec.valor ? Math.round(Number(rec.valor)) : ""
                      }" placeholder="Vacío = valor BD" />
                    </div>
                  </div>
                  <div class="grid-2" style="gap: 8px;">
                    <div>
                      <label class="field-label" for="modal-fix-motivo">Motivo</label>
                      <select id="modal-fix-motivo" class="select">${motivoOpts}</select>
                    </div>
                    <div>
                      <label class="field-label" for="modal-fix-nota">Nota / Causal</label>
                      <select id="modal-fix-nota" class="select">${notaOpts}</select>
                    </div>
                  </div>
                  <div>
                    <label class="field-label" for="modal-fix-obs">Observaciones / PDV</label>
                    <input id="modal-fix-obs" class="input" value="${Formatters.escapeHtml(
                      rec.observaciones || ""
                    )}" placeholder="Ej: SE ACABO EL ROLLO - PDV 88" />
                  </div>
                  <div style="display: flex; justify-content: flex-end;">
                    <button id="btn-manual-annul" class="btn btn-ok btn-sm">Anular con datos corregidos</button>
                  </div>
                </div>
              </details>
            </div>
          </div>`
        : "";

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
            <div class="kv-item"><dt>Gestión</dt><dd>${resolutionHtml}</dd></div>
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

          ${editCardHtml}

          ${manageCardHtml}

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

    const reprocessBtn = document.getElementById("btn-reprocess-record") as HTMLButtonElement | null;
    if (reprocessBtn) {
      reprocessBtn.addEventListener("click", async () => {
        const sendWa = (document.getElementById("modal-send-wa-reply") as HTMLInputElement | null)?.checked ?? true;
        const texto = (document.getElementById("modal-reprocess-texto") as HTMLInputElement | null)?.value ?? "";
        reprocessBtn.disabled = true;
        try {
          const res = await this.api.reprocessRecord(rec.id, {
            texto_mensaje: texto,
            send_wa_reply: sendWa,
          });
          const outcomes = res.outcomes || [];
          const states = outcomes.map((o) => o.estado).join(", ") || "OK";
          const allOk = outcomes.some((o) => o.estado === "ANULADO" || o.estado === "DRY_RUN");
          this.toast.show(
            `Reproceso completado: ${states}${RecordModal.formatWaReplyNote(res.wa_reply)}`,
            allOk ? "ok" : "warn"
          );
          await this.onRecordUpdated();
          await this.open(rec.id);
        } catch (err) {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
          reprocessBtn.disabled = !rec.foto_name;
        }
      });
    }

    const toggleResolveBtn = document.getElementById("btn-toggle-resolve-record") as HTMLButtonElement | null;
    if (toggleResolveBtn) {
      toggleResolveBtn.addEventListener("click", async () => {
        toggleResolveBtn.disabled = true;
        try {
          const nextResolved = !isResolved;
          await this.api.resolveRecord(rec.id, {
            resolved: nextResolved,
            nota: nextResolved ? "Resuelto manualmente desde el panel web" : "",
          });
          this.toast.show(
            nextResolved ? "Solicitud marcada como resuelta" : "Solicitud reabierta como pendiente",
            "ok"
          );
          await this.onRecordUpdated();
          await this.open(rec.id);
        } catch (err) {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
          toggleResolveBtn.disabled = false;
        }
      });
    }

    const manualAnnulBtn = document.getElementById("btn-manual-annul") as HTMLButtonElement | null;
    if (manualAnnulBtn) {
      manualAnnulBtn.addEventListener("click", async () => {
        const serie = Formatters.byId<HTMLSelectElement>("modal-fix-serie").value.trim();
        const numero = Formatters.byId<HTMLInputElement>("modal-fix-numero").value.trim();
        const rawValor = Formatters.byId<HTMLInputElement>("modal-fix-valor").value.trim();
        const motivo = Formatters.byId<HTMLSelectElement>("modal-fix-motivo").value.trim();
        const nota = Formatters.byId<HTMLSelectElement>("modal-fix-nota").value.trim();
        const observaciones = Formatters.byId<HTMLInputElement>("modal-fix-obs").value.trim();
        const sendWa = (document.getElementById("modal-send-wa-reply") as HTMLInputElement | null)?.checked ?? true;

        if (!serie || !numero) {
          this.toast.show("Ingresa serie y número del formulario", "warn");
          return;
        }
        const parsedValor = rawValor ? Number(rawValor) : null;
        if (parsedValor !== null && (!Number.isFinite(parsedValor) || parsedValor < 0)) {
          this.toast.show("El valor ingresado no es válido", "warn");
          return;
        }

        manualAnnulBtn.disabled = true;
        try {
          const res = await this.api.manualAnnulRecord(rec.id, {
            serie,
            numero,
            motivo,
            nota,
            observaciones,
            valor_foto: parsedValor && parsedValor > 0 ? Math.round(parsedValor) : null,
            send_wa_reply: sendWa,
          });
          const out = res.outcome;
          const okState = out && (out.estado === "ANULADO" || out.estado === "DRY_RUN");
          this.toast.show(
            `Resultado (${out?.estado || "OK"}): ${out?.detalle || ""}${RecordModal.formatWaReplyNote(res.wa_reply)}`,
            okState ? "ok" : "warn"
          );
          await this.onRecordUpdated();
          await this.open(rec.id);
        } catch (err) {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
          manualAnnulBtn.disabled = false;
        }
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

    const editEstadoSel = document.getElementById("modal-edit-estado") as HTMLSelectElement | null;
    const editCodigoInp = document.getElementById("modal-edit-codigo") as HTMLInputElement | null;
    const editSyncWrap = document.getElementById("modal-edit-sync-wrap") as HTMLDivElement | null;
    const editSyncChk = document.getElementById("modal-edit-sync-db") as HTMLInputElement | null;
    const syncVisibility = (): void => {
      if (!editEstadoSel || !editCodigoInp || !editSyncWrap) return;
      const canSync =
        editEstadoSel.value.trim().toUpperCase() === "ANULADO" &&
        /^\d+$/.test(editCodigoInp.value.trim());
      editSyncWrap.classList.toggle("hidden", !canSync);
      if (!canSync && editSyncChk) {
        editSyncChk.checked = false;
      }
    };
    editEstadoSel?.addEventListener("change", () => {
      syncVisibility();
      if (
        editEstadoSel.value.trim().toUpperCase() === "ANULADO" &&
        /^\d+$/.test((editCodigoInp?.value || "").trim()) &&
        editSyncChk
      ) {
        editSyncChk.checked = true;
      }
    });
    editCodigoInp?.addEventListener("input", syncVisibility);

    const saveEditBtn = document.getElementById("btn-save-edit-record") as HTMLButtonElement | null;
    if (saveEditBtn) {
      saveEditBtn.addEventListener("click", async () => {
        const rawValor = Formatters.byId<HTMLInputElement>("modal-edit-valor").value.trim();
        let valorVal: number | null = null;
        if (rawValor !== "") {
          const parsedVal = Number(rawValor);
          if (!Number.isFinite(parsedVal) || parsedVal < 0) {
            this.toast.show("El valor ingresado no es válido", "warn");
            return;
          }
          valorVal = parsedVal;
        }
        const estadoVal = Formatters.byId<HTMLSelectElement>("modal-edit-estado").value.trim();
        const codigoVal = Formatters.byId<HTMLInputElement>("modal-edit-codigo").value.trim();
        const canSync = estadoVal.toUpperCase() === "ANULADO" && /^\d+$/.test(codigoVal);
        const syncDb = canSync && Boolean(editSyncChk?.checked);

        saveEditBtn.disabled = true;
        try {
          const res = await this.api.updateRecord(rec.id, {
            zona: Formatters.byId<HTMLSelectElement>("modal-edit-zona").value.trim(),
            estado: estadoVal,
            codigo_generado: codigoVal,
            serie: Formatters.byId<HTMLSelectElement>("modal-edit-serie").value.trim(),
            numero: Formatters.byId<HTMLInputElement>("modal-edit-numero").value.trim(),
            valor: valorVal,
            motivo: Formatters.byId<HTMLSelectElement>("modal-edit-motivo").value.trim(),
            nota: Formatters.byId<HTMLSelectElement>("modal-edit-nota").value.trim(),
            observaciones: Formatters.byId<HTMLInputElement>("modal-edit-obs").value.trim(),
            remitente: Formatters.byId<HTMLInputElement>("modal-edit-remitente").value.trim(),
            texto_mensaje: Formatters.byId<HTMLInputElement>("modal-edit-texto").value.trim(),
            detalle: Formatters.byId<HTMLTextAreaElement>("modal-edit-detalle").value.trim(),
            sync_db: syncDb,
          });
          const msg = res.db_message
            ? `Registro #${rec.id} actualizado. ${res.db_message}`
            : `Registro #${rec.id} actualizado`;
          this.toast.show(msg, "ok");
          await this.onRecordUpdated();
          await this.open(rec.id);
        } catch (err) {
          this.toast.show(err instanceof Error ? err.message : String(err), "err");
          saveEditBtn.disabled = false;
        }
      });
    }

    Formatters.byId<HTMLDivElement>("detail-modal").classList.remove("hidden");
    if (options?.openEdit) {
      window.requestAnimationFrame(() => {
        document.getElementById("modal-edit-details")?.scrollIntoView({ block: "nearest" });
      });
    }
  }
}

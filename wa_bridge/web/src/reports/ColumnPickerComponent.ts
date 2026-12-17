import { Formatters } from "../core/Formatters.js";
import type { ReportFieldMeta } from "../types/api.js";
import { ReportQueryState } from "./ReportState.js";

export class ColumnPickerComponent {
  private readonly selectedEl: HTMLElement;
  private readonly catalogEl: HTMLElement;
  private readonly countEl: HTMLElement;
  private readonly searchInput: HTMLInputElement;
  private readonly state: ReportQueryState;
  private readonly onChanged: () => void;

  private draggedKey = "";

  constructor(params: {
    selectedEl: HTMLElement;
    catalogEl: HTMLElement;
    countEl: HTMLElement;
    searchInput: HTMLInputElement;
    state: ReportQueryState;
    onChanged: () => void;
  }) {
    this.selectedEl = params.selectedEl;
    this.catalogEl = params.catalogEl;
    this.countEl = params.countEl;
    this.searchInput = params.searchInput;
    this.state = params.state;
    this.onChanged = params.onChanged;
  }

  bind(): void {
    this.searchInput.addEventListener("input", () => this.render());

    this.selectedEl.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      const moveBtn = target?.closest("[data-col-move]") as HTMLElement | null;
      if (moveBtn) {
        const key = moveBtn.dataset.colMove || "";
        const dir = Number(moveBtn.dataset.dir || "0") as -1 | 1;
        if (key && (dir === -1 || dir === 1)) {
          this.state.moveColumn(key, dir);
          this.render();
          this.onChanged();
        }
        return;
      }
      const removeBtn = target?.closest("[data-col-remove]") as HTMLElement | null;
      if (removeBtn) {
        const key = removeBtn.dataset.colRemove || "";
        if (key) {
          this.state.toggleColumn(key);
          this.render();
          this.onChanged();
        }
      }
    });

    this.selectedEl.addEventListener("dragstart", (e) => {
      const chip = (e.target as HTMLElement | null)?.closest("[data-col-key]") as HTMLElement | null;
      if (!chip) return;
      this.draggedKey = chip.dataset.colKey || "";
      chip.classList.add("dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", this.draggedKey);
      }
    });

    this.selectedEl.addEventListener("dragend", (e) => {
      const chip = (e.target as HTMLElement | null)?.closest("[data-col-key]") as HTMLElement | null;
      chip?.classList.remove("dragging");
      this.draggedKey = "";
    });

    this.selectedEl.addEventListener("dragover", (e) => {
      if (this.draggedKey) e.preventDefault();
    });

    this.selectedEl.addEventListener("drop", (e) => {
      e.preventDefault();
      const targetChip = (e.target as HTMLElement | null)?.closest("[data-col-key]") as HTMLElement | null;
      const targetKey = targetChip?.dataset.colKey || "";
      if (this.draggedKey && targetKey && this.draggedKey !== targetKey) {
        this.state.reorderColumn(this.draggedKey, targetKey);
        this.draggedKey = "";
        this.render();
        this.onChanged();
      }
    });

    this.catalogEl.addEventListener("change", (e) => {
      const input = e.target as HTMLInputElement | null;
      if (!input || !input.dataset.fieldKey) return;
      this.state.toggleColumn(input.dataset.fieldKey);
      this.render();
      this.onChanged();
    });
  }

  render(): void {
    const available = this.state.getAvailableFields();
    const byKey = new Map<string, ReportFieldMeta>(available.map((f) => [f.key, f]));
    const activeKeys = this.state.getActiveColumnKeys().filter((k) => byKey.has(k));

    this.countEl.textContent = `${activeKeys.length} / ${available.length} seleccionadas`;

    if (activeKeys.length === 0) {
      this.selectedEl.innerHTML =
        '<span class="muted" style="font-size: 12.5px;">Sin campos seleccionados (al generar se usarán los esenciales por defecto).</span>';
    } else {
      this.selectedEl.innerHTML = activeKeys
        .map((key, idx) => {
          const meta = byKey.get(key)!;
          return `
            <span class="report-col-chip" draggable="true" data-col-key="${Formatters.escapeHtml(key)}" title="Arrastra para reordenar">
              <span class="report-col-order">${idx + 1}</span>
              <span>${Formatters.escapeHtml(meta.label)}</span>
              <button type="button" class="report-chip-btn" data-col-move="${Formatters.escapeHtml(key)}" data-dir="-1" ${idx === 0 ? "disabled" : ""} title="Mover a la izquierda">←</button>
              <button type="button" class="report-chip-btn" data-col-move="${Formatters.escapeHtml(key)}" data-dir="1" ${idx === activeKeys.length - 1 ? "disabled" : ""} title="Mover a la derecha">→</button>
              <button type="button" class="report-chip-btn remove" data-col-remove="${Formatters.escapeHtml(key)}" title="Quitar columna">×</button>
            </span>`;
        })
        .join("");
    }

    const q = this.searchInput.value.trim().toLowerCase();
    const grouped = new Map<string, ReportFieldMeta[]>();
    for (const field of available) {
      if (q && !field.label.toLowerCase().includes(q) && !field.key.toLowerCase().includes(q)) {
        continue;
      }
      const list = grouped.get(field.category) || [];
      list.push(field);
      grouped.set(field.category, list);
    }

    if (grouped.size === 0) {
      this.catalogEl.innerHTML = '<div class="muted" style="font-size: 12.5px;">Ningún campo coincide con la búsqueda.</div>';
      return;
    }

    const activeSet = new Set(activeKeys);
    this.catalogEl.innerHTML = Array.from(grouped.entries())
      .map(
        ([category, items]) => `
          <div class="report-field-group">
            <div class="report-field-group-title">${Formatters.escapeHtml(category)}</div>
            <div class="report-field-grid">
              ${items
                .map(
                  (f) => `
                    <label class="report-field-check ${activeSet.has(f.key) ? "checked" : ""}">
                      <input type="checkbox" data-field-key="${Formatters.escapeHtml(f.key)}" ${activeSet.has(f.key) ? "checked" : ""} />
                      <span>${Formatters.escapeHtml(f.label)}</span>
                    </label>`
                )
                .join("")}
            </div>
          </div>`
      )
      .join("");
  }
}

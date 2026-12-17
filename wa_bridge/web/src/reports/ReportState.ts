import type {
  CustomReportQuery,
  ReportDrilldownTarget,
  ReportFieldMeta,
  ReportMetadataResponse,
  ReportSourceId,
  ReportTypeId,
} from "../types/api.js";

function toLocalIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function addDays(base: Date, delta: number): Date {
  const copy = new Date(base.getFullYear(), base.getMonth(), base.getDate());
  copy.setDate(copy.getDate() + delta);
  return copy;
}

export interface ActiveFilterBadge {
  key: string;
  label: string;
  value?: string;
}

export class ReportQueryState {
  source: ReportSourceId = "bot";
  reportType: ReportTypeId = "detail";
  datePreset = "today";
  dateFrom = "";
  dateTo = "";
  zona = "";
  motivos: string[] = [];
  notas: string[] = [];
  estados: string[] = [];
  pdv = "";
  subzona = "";
  cedulaAsesora = "";
  nombreAsesora = "";
  loteria = "";
  serie = "";
  creador = "";
  search = "";
  valorMin: number | null = null;
  valorMax: number | null = null;
  fields: string[] = [];
  metrics: string[] = [];
  sortBy = "";
  sortDir: "asc" | "desc" = "desc";
  limit = 100;
  offset = 0;

  private drilldownSnapshot: CustomReportQuery | null = null;
  private metadata: ReportMetadataResponse | null = null;

  constructor() {
    this.applyDatePreset("today");
  }

  setMetadata(meta: ReportMetadataResponse): void {
    this.metadata = meta;
    if (this.fields.length === 0) {
      this.selectDefaultColumns("detail");
    }
    if (this.metrics.length === 0) {
      this.selectDefaultColumns("grouped");
    }
  }

  isGroupedMode(): boolean {
    return this.reportType !== "detail";
  }

  hasDrilldownReturn(): boolean {
    return this.drilldownSnapshot !== null;
  }

  getActiveColumnKeys(): string[] {
    return this.isGroupedMode() ? this.metrics : this.fields;
  }

  setActiveColumnKeys(keys: string[]): void {
    if (this.isGroupedMode()) {
      this.metrics = [...keys];
    } else {
      this.fields = [...keys];
    }
  }

  getAvailableFields(): ReportFieldMeta[] {
    if (!this.metadata) return [];
    if (this.isGroupedMode()) {
      return this.metadata.metric_fields;
    }
    return this.metadata.detail_fields.filter((f) => f.sources.includes(this.source));
  }

  ensureValidColumns(): void {
    const validKeys = new Set(this.getAvailableFields().map((f) => f.key));
    const current = this.getActiveColumnKeys().filter((k) => validKeys.has(k));
    if (current.length > 0) {
      this.setActiveColumnKeys(current);
      return;
    }
    this.selectDefaultColumns(this.isGroupedMode() ? "grouped" : "detail");
  }

  selectDefaultColumns(mode: "detail" | "grouped" = this.isGroupedMode() ? "grouped" : "detail"): void {
    if (!this.metadata) return;
    if (mode === "grouped") {
      this.metrics = this.metadata.metric_fields.filter((f) => f.default_selected).map((f) => f.key);
      return;
    }
    this.fields = this.metadata.detail_fields
      .filter((f) => f.default_selected && f.sources.includes(this.source))
      .map((f) => f.key);
  }

  selectAllColumns(): void {
    this.setActiveColumnKeys(this.getAvailableFields().map((f) => f.key));
  }

  clearColumns(): void {
    this.setActiveColumnKeys([]);
  }

  toggleColumn(key: string): void {
    const active = [...this.getActiveColumnKeys()];
    const idx = active.indexOf(key);
    if (idx >= 0) {
      active.splice(idx, 1);
    } else {
      active.push(key);
    }
    this.setActiveColumnKeys(active);
  }

  moveColumn(key: string, delta: -1 | 1): void {
    const active = [...this.getActiveColumnKeys()];
    const idx = active.indexOf(key);
    const target = idx + delta;
    if (idx < 0 || target < 0 || target >= active.length) return;
    const [item] = active.splice(idx, 1);
    active.splice(target, 0, item);
    this.setActiveColumnKeys(active);
  }

  reorderColumn(sourceKey: string, targetKey: string): void {
    if (sourceKey === targetKey) return;
    const active = [...this.getActiveColumnKeys()];
    const fromIdx = active.indexOf(sourceKey);
    const toIdx = active.indexOf(targetKey);
    if (fromIdx < 0 || toIdx < 0) return;
    const [item] = active.splice(fromIdx, 1);
    active.splice(toIdx, 0, item);
    this.setActiveColumnKeys(active);
  }

  applyDatePreset(preset: string): void {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    let from = today;
    let to = today;

    if (preset === "yesterday") {
      from = addDays(today, -1);
      to = addDays(today, -1);
    } else if (preset === "7d") {
      from = addDays(today, -6);
    } else if (preset === "30d") {
      from = addDays(today, -29);
    } else if (preset === "month") {
      from = new Date(today.getFullYear(), today.getMonth(), 1);
    } else if (preset === "all") {
      this.datePreset = "all";
      this.dateFrom = "";
      this.dateTo = "";
      this.offset = 0;
      return;
    }

    this.datePreset = preset;
    this.dateFrom = toLocalIsoDate(from);
    this.dateTo = toLocalIsoDate(to);
    this.offset = 0;
  }

  toggleMultiFilter(kind: "motivos" | "estados", value: string): void {
    const list = kind === "motivos" ? [...this.motivos] : [...this.estados];
    const idx = list.indexOf(value);
    if (idx >= 0) {
      list.splice(idx, 1);
    } else {
      list.push(value);
    }
    if (kind === "motivos") this.motivos = list;
    else this.estados = list;
    this.offset = 0;
  }

  toggleSort(columnKey: string): void {
    if (this.sortBy === columnKey) {
      this.sortDir = this.sortDir === "desc" ? "asc" : "desc";
    } else {
      this.sortBy = columnKey;
      this.sortDir = "desc";
    }
    this.offset = 0;
  }

  pushDrilldown(target: ReportDrilldownTarget): void {
    this.drilldownSnapshot = this.toQuery();
    this.reportType = "detail";
    this.sortBy = "fecha";
    this.sortDir = "desc";
    this.offset = 0;

    const val = String(target.value || "").trim();
    const isUnknown = !val || val === "Sin especificar";
    switch (target.filter_key) {
      case "motivo":
        if (!isUnknown) this.motivos = [val];
        if (target.nota && target.nota !== "Sin especificar") {
          this.notas = [target.nota];
        }
        break;
      case "pdv":
        if (!isUnknown) this.pdv = val;
        break;
      case "cedula_asesora":
        if (!isUnknown) {
          if (/^\d+$/.test(val)) this.cedulaAsesora = val;
          else this.nombreAsesora = val;
        }
        break;
      case "fecha":
        if (!isUnknown) {
          this.datePreset = "";
          this.dateFrom = val;
          this.dateTo = val;
        }
        break;
      case "empresa":
        if (val.toUpperCase().includes("SERVIRED")) this.zona = "39628";
        else if (val.toUpperCase().includes("MULTIRED")) this.zona = "39627";
        break;
      case "loteria":
        if (!isUnknown) this.loteria = val;
        break;
      case "estado":
        if (!isUnknown) this.estados = [val];
        break;
    }
    this.ensureValidColumns();
  }

  popDrilldown(): boolean {
    if (!this.drilldownSnapshot) return false;
    const snap = this.drilldownSnapshot;
    this.drilldownSnapshot = null;
    this.applyQueryObject(snap);
    return true;
  }

  applyTemplate(partial: Partial<CustomReportQuery>): void {
    this.drilldownSnapshot = null;
    if (partial.source) this.source = partial.source;
    if (partial.report_type) this.reportType = partial.report_type;
    if (partial.zona !== undefined) this.zona = partial.zona;
    this.motivos = Array.isArray(partial.motivos) ? [...partial.motivos] : [];
    this.notas = Array.isArray(partial.notas) ? [...partial.notas] : [];
    this.estados = Array.isArray(partial.estados) ? [...partial.estados] : [];
    this.pdv = partial.pdv ?? "";
    this.subzona = partial.subzona ?? "";
    this.cedulaAsesora = partial.cedula_asesora ?? "";
    this.nombreAsesora = partial.nombre_asesora ?? "";
    this.loteria = partial.loteria ?? "";
    this.serie = partial.serie ?? "";
    this.creador = partial.creador ?? "";
    this.search = partial.search ?? "";
    this.valorMin = partial.valor_min ?? null;
    this.valorMax = partial.valor_max ?? null;
    if (Array.isArray(partial.fields) && partial.fields.length > 0) {
      this.fields = [...partial.fields];
    }
    if (Array.isArray(partial.metrics) && partial.metrics.length > 0) {
      this.metrics = [...partial.metrics];
    }
    this.sortBy = partial.sort_by ?? "";
    this.sortDir = partial.sort_dir ?? "desc";
    this.offset = 0;
    this.ensureValidColumns();
  }

  private applyQueryObject(q: CustomReportQuery): void {
    this.source = q.source;
    this.reportType = q.report_type;
    this.dateFrom = q.date_from;
    this.dateTo = q.date_to;
    this.zona = q.zona;
    this.motivos = [...q.motivos];
    this.notas = [...q.notas];
    this.estados = [...q.estados];
    this.pdv = q.pdv;
    this.subzona = q.subzona;
    this.cedulaAsesora = q.cedula_asesora;
    this.nombreAsesora = q.nombre_asesora;
    this.loteria = q.loteria;
    this.serie = q.serie;
    this.creador = q.creador;
    this.search = q.search;
    this.valorMin = q.valor_min;
    this.valorMax = q.valor_max;
    this.fields = [...q.fields];
    this.metrics = [...q.metrics];
    this.sortBy = q.sort_by;
    this.sortDir = q.sort_dir;
    this.limit = q.limit;
    this.offset = q.offset;
  }

  resetFilters(): void {
    this.drilldownSnapshot = null;
    this.applyDatePreset("today");
    this.zona = "";
    this.motivos = [];
    this.notas = [];
    this.estados = [];
    this.pdv = "";
    this.subzona = "";
    this.cedulaAsesora = "";
    this.nombreAsesora = "";
    this.loteria = "";
    this.serie = "";
    this.creador = "";
    this.search = "";
    this.valorMin = null;
    this.valorMax = null;
    this.sortBy = "";
    this.sortDir = "desc";
    this.offset = 0;
  }

  removeBadge(key: string, value?: string): void {
    if (key === "zona") this.zona = "";
    else if (key === "motivo" && value) this.motivos = this.motivos.filter((m) => m !== value);
    else if (key === "nota") this.notas = [];
    else if (key === "estado" && value) this.estados = this.estados.filter((e) => e !== value);
    else if (key === "pdv") this.pdv = "";
    else if (key === "subzona") this.subzona = "";
    else if (key === "cedula_asesora") this.cedulaAsesora = "";
    else if (key === "nombre_asesora") this.nombreAsesora = "";
    else if (key === "loteria") this.loteria = "";
    else if (key === "serie") this.serie = "";
    else if (key === "creador") this.creador = "";
    else if (key === "search") this.search = "";
    else if (key === "valor_min") this.valorMin = null;
    else if (key === "valor_max") this.valorMax = null;
    this.offset = 0;
  }

  activeBadges(): ActiveFilterBadge[] {
    const badges: ActiveFilterBadge[] = [];
    if (this.zona) {
      badges.push({
        key: "zona",
        label: `Empresa: ${this.zona === "39628" ? "SERVIRED" : "MULTIRED"}`,
      });
    }
    for (const m of this.motivos) badges.push({ key: "motivo", value: m, label: `Motivo: ${m}` });
    for (const n of this.notas) badges.push({ key: "nota", label: `Causal: ${n}` });
    for (const e of this.estados) badges.push({ key: "estado", value: e, label: `Estado: ${e}` });
    if (this.pdv) badges.push({ key: "pdv", label: `PDV: ${this.pdv}` });
    if (this.subzona) badges.push({ key: "subzona", label: `Subzona: ${this.subzona}` });
    if (this.cedulaAsesora) badges.push({ key: "cedula_asesora", label: `Cédula: ${this.cedulaAsesora}` });
    if (this.nombreAsesora) badges.push({ key: "nombre_asesora", label: `Asesora: ${this.nombreAsesora}` });
    if (this.loteria) badges.push({ key: "loteria", label: `Lotería: ${this.loteria}` });
    if (this.serie) badges.push({ key: "serie", label: `Serie: ${this.serie}` });
    if (this.creador) badges.push({ key: "creador", label: `Usuario: ${this.creador}` });
    if (this.valorMin !== null) badges.push({ key: "valor_min", label: `Valor >= ${this.valorMin}` });
    if (this.valorMax !== null) badges.push({ key: "valor_max", label: `Valor <= ${this.valorMax}` });
    if (this.search) badges.push({ key: "search", label: `Buscar: ${this.search}` });
    return badges;
  }

  toQuery(): CustomReportQuery {
    return {
      source: this.source,
      report_type: this.reportType,
      date_from: this.dateFrom,
      date_to: this.dateTo,
      zona: this.zona,
      motivos: [...this.motivos],
      notas: [...this.notas],
      estados: [...this.estados],
      pdv: this.pdv,
      subzona: this.subzona,
      cedula_asesora: this.cedulaAsesora,
      nombre_asesora: this.nombreAsesora,
      loteria: this.loteria,
      serie: this.serie,
      creador: this.creador,
      search: this.search,
      valor_min: this.valorMin,
      valor_max: this.valorMax,
      fields: [...this.fields],
      metrics: [...this.metrics],
      sort_by: this.sortBy,
      sort_dir: this.sortDir,
      limit: this.limit,
      offset: this.offset,
    };
  }
}

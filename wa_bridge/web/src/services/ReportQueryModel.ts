import type {
  CustomReportQuery,
  ReportDrilldownTarget,
  ReportFieldMeta,
  ReportMetadataResponse,
  ReportSourceId,
  ReportTypeId,
} from "../types/api";
import { FormatService } from "./FormatService";

export interface ActiveFilterBadge {
  key: string;
  label: string;
  value?: string;
}

export class ReportQueryModel {
  readonly source: ReportSourceId;
  readonly reportType: ReportTypeId;
  readonly datePreset: string;
  readonly dateFrom: string;
  readonly dateTo: string;
  readonly zona: string;
  readonly motivos: string[];
  readonly notas: string[];
  readonly estados: string[];
  readonly pdv: string;
  readonly subzona: string;
  readonly cedulaAsesora: string;
  readonly nombreAsesora: string;
  readonly loteria: string;
  readonly serie: string;
  readonly creador: string;
  readonly search: string;
  readonly valorMin: number | null;
  readonly valorMax: number | null;
  readonly fields: string[];
  readonly metrics: string[];
  readonly sortBy: string;
  readonly sortDir: "asc" | "desc";
  readonly limit: number;
  readonly offset: number;
  readonly drilldownSnapshot: ReportQueryModel | null;

  constructor(init?: Partial<ReportQueryModel>) {
    const now = new Date();
    const todayIso = FormatService.toLocalIsoDate(new Date(now.getFullYear(), now.getMonth(), now.getDate()));
    this.source = init?.source ?? "bot";
    this.reportType = init?.reportType ?? "detail";
    this.datePreset = init?.datePreset ?? "today";
    this.dateFrom = init?.dateFrom ?? todayIso;
    this.dateTo = init?.dateTo ?? todayIso;
    this.zona = init?.zona ?? "";
    this.motivos = init?.motivos ? [...init.motivos] : [];
    this.notas = init?.notas ? [...init.notas] : [];
    this.estados = init?.estados ? [...init.estados] : [];
    this.pdv = init?.pdv ?? "";
    this.subzona = init?.subzona ?? "";
    this.cedulaAsesora = init?.cedulaAsesora ?? "";
    this.nombreAsesora = init?.nombreAsesora ?? "";
    this.loteria = init?.loteria ?? "";
    this.serie = init?.serie ?? "";
    this.creador = init?.creador ?? "";
    this.search = init?.search ?? "";
    this.valorMin = init?.valorMin ?? null;
    this.valorMax = init?.valorMax ?? null;
    this.fields = init?.fields ? [...init.fields] : [];
    this.metrics = init?.metrics ? [...init.metrics] : [];
    this.sortBy = init?.sortBy ?? "";
    this.sortDir = init?.sortDir ?? "desc";
    this.limit = init?.limit ?? 100;
    this.offset = init?.offset ?? 0;
    this.drilldownSnapshot = init?.drilldownSnapshot ?? null;
  }

  isGroupedMode(): boolean {
    return this.reportType !== "detail";
  }

  getActiveColumnKeys(): string[] {
    return this.isGroupedMode() ? this.metrics : this.fields;
  }

  clone(patch: Partial<ReportQueryModel>): ReportQueryModel {
    return new ReportQueryModel({ ...this, ...patch });
  }

  withMetadataDefaults(meta: ReportMetadataResponse): ReportQueryModel {
    const nextFields =
      this.fields.length > 0
        ? this.fields
        : meta.detail_fields
            .filter((f) => f.default_selected && f.sources.includes(this.source))
            .map((f) => f.key);
    const nextMetrics =
      this.metrics.length > 0
        ? this.metrics
        : meta.metric_fields.filter((f) => f.default_selected).map((f) => f.key);
    return this.clone({ fields: nextFields, metrics: nextMetrics }).ensureValidColumns(meta);
  }

  getAvailableFields(meta: ReportMetadataResponse | null): ReportFieldMeta[] {
    if (!meta) return [];
    if (this.isGroupedMode()) return meta.metric_fields;
    return meta.detail_fields.filter((f) => f.sources.includes(this.source));
  }

  ensureValidColumns(meta: ReportMetadataResponse | null): ReportQueryModel {
    if (!meta) return this;
    const available = this.getAvailableFields(meta);
    const validSet = new Set(available.map((f) => f.key));
    const current = this.getActiveColumnKeys().filter((k) => validSet.has(k));
    const nextCols =
      current.length > 0 ? current : available.filter((f) => f.default_selected).map((f) => f.key);
    return this.isGroupedMode() ? this.clone({ metrics: nextCols }) : this.clone({ fields: nextCols });
  }

  withDatePreset(preset: string): ReportQueryModel {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    let from = today;
    let to = today;

    if (preset === "yesterday") {
      from = FormatService.addDays(today, -1);
      to = FormatService.addDays(today, -1);
    } else if (preset === "7d") {
      from = FormatService.addDays(today, -6);
    } else if (preset === "30d") {
      from = FormatService.addDays(today, -29);
    } else if (preset === "month") {
      from = new Date(today.getFullYear(), today.getMonth(), 1);
    } else if (preset === "all") {
      return this.clone({ datePreset: "all", dateFrom: "", dateTo: "", offset: 0 });
    }

    return this.clone({
      datePreset: preset,
      dateFrom: FormatService.toLocalIsoDate(from),
      dateTo: FormatService.toLocalIsoDate(to),
      offset: 0,
    });
  }

  withToggledColumn(key: string): ReportQueryModel {
    const active = [...this.getActiveColumnKeys()];
    const idx = active.indexOf(key);
    if (idx >= 0) active.splice(idx, 1);
    else active.push(key);
    return this.isGroupedMode() ? this.clone({ metrics: active }) : this.clone({ fields: active });
  }

  withMovedColumn(key: string, delta: -1 | 1): ReportQueryModel {
    const active = [...this.getActiveColumnKeys()];
    const idx = active.indexOf(key);
    const target = idx + delta;
    if (idx < 0 || target < 0 || target >= active.length) return this;
    const [item] = active.splice(idx, 1);
    active.splice(target, 0, item);
    return this.isGroupedMode() ? this.clone({ metrics: active }) : this.clone({ fields: active });
  }

  withReorderedColumn(sourceKey: string, targetKey: string): ReportQueryModel {
    if (sourceKey === targetKey) return this;
    const active = [...this.getActiveColumnKeys()];
    const fromIdx = active.indexOf(sourceKey);
    const toIdx = active.indexOf(targetKey);
    if (fromIdx < 0 || toIdx < 0) return this;
    const [item] = active.splice(fromIdx, 1);
    active.splice(toIdx, 0, item);
    return this.isGroupedMode() ? this.clone({ metrics: active }) : this.clone({ fields: active });
  }

  withToggledMulti(kind: "motivos" | "estados", value: string): ReportQueryModel {
    const list = kind === "motivos" ? [...this.motivos] : [...this.estados];
    const idx = list.indexOf(value);
    if (idx >= 0) list.splice(idx, 1);
    else list.push(value);
    return kind === "motivos"
      ? this.clone({ motivos: list, offset: 0 })
      : this.clone({ estados: list, offset: 0 });
  }

  withSort(colKey: string): ReportQueryModel {
    if (this.sortBy === colKey) {
      return this.clone({ sortDir: this.sortDir === "desc" ? "asc" : "desc", offset: 0 });
    }
    return this.clone({ sortBy: colKey, sortDir: "desc", offset: 0 });
  }

  withDrilldown(target: ReportDrilldownTarget, meta: ReportMetadataResponse | null): ReportQueryModel {
    const val = String(target.value || "").trim();
    const isUnknown = !val || val === "Sin especificar";
    const patch: { -readonly [K in keyof ReportQueryModel]?: ReportQueryModel[K] } = {
      drilldownSnapshot: this,
      reportType: "detail",
      sortBy: "fecha",
      sortDir: "desc",
      offset: 0,
    };

    if (!isUnknown) {
      switch (target.filter_key) {
        case "motivo":
          patch.motivos = [val];
          if (target.nota && target.nota !== "Sin especificar") patch.notas = [target.nota];
          break;
        case "pdv":
          patch.pdv = val;
          break;
        case "cedula_asesora":
          if (/^\d+$/.test(val)) patch.cedulaAsesora = val;
          else patch.nombreAsesora = val;
          break;
        case "fecha":
          patch.datePreset = "";
          patch.dateFrom = val;
          patch.dateTo = val;
          break;
        case "empresa":
          if (val.toUpperCase().includes("SERVIRED")) patch.zona = "39628";
          else if (val.toUpperCase().includes("MULTIRED")) patch.zona = "39627";
          break;
        case "loteria":
          patch.loteria = val;
          break;
        case "estado":
          patch.estados = [val];
          break;
      }
    }

    return this.clone(patch).ensureValidColumns(meta);
  }

  withTemplate(partial: Partial<CustomReportQuery>, meta: ReportMetadataResponse | null): ReportQueryModel {
    return this.clone({
      drilldownSnapshot: null,
      source: partial.source ?? this.source,
      reportType: partial.report_type ?? this.reportType,
      zona: partial.zona ?? "",
      motivos: Array.isArray(partial.motivos) ? [...partial.motivos] : [],
      notas: Array.isArray(partial.notas) ? [...partial.notas] : [],
      estados: Array.isArray(partial.estados) ? [...partial.estados] : [],
      pdv: partial.pdv ?? "",
      subzona: partial.subzona ?? "",
      cedulaAsesora: partial.cedula_asesora ?? "",
      nombreAsesora: partial.nombre_asesora ?? "",
      loteria: partial.loteria ?? "",
      serie: partial.serie ?? "",
      creador: partial.creador ?? "",
      search: partial.search ?? "",
      valorMin: partial.valor_min ?? null,
      valorMax: partial.valor_max ?? null,
      fields: Array.isArray(partial.fields) && partial.fields.length ? [...partial.fields] : this.fields,
      metrics: Array.isArray(partial.metrics) && partial.metrics.length ? [...partial.metrics] : this.metrics,
      sortBy: partial.sort_by ?? "",
      sortDir: partial.sort_dir ?? "desc",
      offset: 0,
    }).ensureValidColumns(meta);
  }

  withRemovedBadge(key: string, value?: string): ReportQueryModel {
    if (key === "zona") return this.clone({ zona: "", offset: 0 });
    if (key === "motivo" && value) return this.clone({ motivos: this.motivos.filter((m) => m !== value), offset: 0 });
    if (key === "nota") return this.clone({ notas: [], offset: 0 });
    if (key === "estado" && value) return this.clone({ estados: this.estados.filter((e) => e !== value), offset: 0 });
    if (key === "pdv") return this.clone({ pdv: "", offset: 0 });
    if (key === "subzona") return this.clone({ subzona: "", offset: 0 });
    if (key === "cedula_asesora") return this.clone({ cedulaAsesora: "", offset: 0 });
    if (key === "nombre_asesora") return this.clone({ nombreAsesora: "", offset: 0 });
    if (key === "loteria") return this.clone({ loteria: "", offset: 0 });
    if (key === "serie") return this.clone({ serie: "", offset: 0 });
    if (key === "creador") return this.clone({ creador: "", offset: 0 });
    if (key === "search") return this.clone({ search: "", offset: 0 });
    if (key === "valor_min") return this.clone({ valorMin: null, offset: 0 });
    if (key === "valor_max") return this.clone({ valorMax: null, offset: 0 });
    return this;
  }

  activeBadges(): ActiveFilterBadge[] {
    const badges: ActiveFilterBadge[] = [];
    if (this.zona) {
      badges.push({ key: "zona", label: `Empresa: ${this.zona === "39628" ? "SERVIRED" : "MULTIRED"}` });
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

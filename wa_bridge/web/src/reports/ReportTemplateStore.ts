import type { CustomReportQuery, SavedReportTemplate } from "../types/api.js";

const STORAGE_KEY = "bot_anulados_report_templates_v1";

const BUILTIN_TEMPLATES: SavedReportTemplate[] = [
  {
    id: "builtin_detail_ops",
    name: "Detalle operativo completo",
    builtin: true,
    query: {
      report_type: "detail",
      fields: [
        "fecha",
        "hora",
        "empresa",
        "codigo_generado",
        "serie_completa",
        "motivo",
        "nota",
        "punto_venta",
        "cedula_asesora",
        "nombre_asesora",
        "valor",
        "estado",
      ],
      sort_by: "fecha",
      sort_dir: "desc",
    },
  },
  {
    id: "builtin_by_motivo_nota",
    name: "Motivo y Causal",
    builtin: true,
    query: {
      report_type: "by_motivo_nota",
      metrics: ["cantidad", "anulados", "valor_total", "porcentaje"],
      sort_by: "valor_total",
      sort_dir: "desc",
    },
  },
  {
    id: "builtin_ranking_pdv",
    name: "Ranking Puntos de Venta",
    builtin: true,
    query: {
      report_type: "by_pdv",
      metrics: ["cantidad", "anulados", "valor_anulado", "promedio", "motivo_principal"],
      sort_by: "valor_anulado",
      sort_dir: "desc",
    },
  },
  {
    id: "builtin_auditoria_asesora",
    name: "Auditoría por Asesora",
    builtin: true,
    query: {
      report_type: "by_asesora",
      metrics: ["cantidad", "anulados", "fallos", "valor_total", "motivo_principal"],
      sort_by: "cantidad",
      sort_dir: "desc",
    },
  },
  {
    id: "builtin_fallos_bot",
    name: "Fallos y Rechazos",
    builtin: true,
    query: {
      source: "bot",
      report_type: "detail",
      estados: ["REVISION_MANUAL", "RECHAZADO", "ERROR"],
      fields: [
        "fecha",
        "hora",
        "empresa",
        "serie_completa",
        "punto_venta",
        "cedula_asesora",
        "motivo",
        "valor",
        "estado",
        "detalle",
        "resuelto_at",
      ],
      sort_by: "fecha",
      sort_dir: "desc",
    },
  },
  {
    id: "builtin_resumen_diario",
    name: "Evolución Diaria",
    builtin: true,
    query: {
      report_type: "by_day",
      metrics: ["cantidad", "anulados", "fallos", "valor_anulado", "promedio"],
      sort_by: "fecha",
      sort_dir: "desc",
    },
  },
];

export class ReportTemplateStore {
  getBuiltinTemplates(): SavedReportTemplate[] {
    return BUILTIN_TEMPLATES.map((t) => ({ ...t, query: { ...t.query } }));
  }

  getCustomTemplates(): SavedReportTemplate[] {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed.filter(
        (item): item is SavedReportTemplate =>
          Boolean(item && typeof item === "object" && typeof item.id === "string" && typeof item.name === "string")
      );
    } catch {
      return [];
    }
  }

  getAllTemplates(): SavedReportTemplate[] {
    return [...this.getBuiltinTemplates(), ...this.getCustomTemplates()];
  }

  saveCustomTemplate(name: string, query: CustomReportQuery): SavedReportTemplate {
    const cleanName = name.trim();
    if (!cleanName) {
      throw new Error("Escribe un nombre para guardar la plantilla.");
    }
    const existing = this.getCustomTemplates();
    const tpl: SavedReportTemplate = {
      id: `custom_${Date.now()}`,
      name: cleanName,
      builtin: false,
      query: { ...query, offset: 0 },
    };
    const next = [...existing.filter((t) => t.name.toLowerCase() !== cleanName.toLowerCase()), tpl];
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    return tpl;
  }

  deleteCustomTemplate(id: string): void {
    const next = this.getCustomTemplates().filter((t) => t.id !== id);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  }
}

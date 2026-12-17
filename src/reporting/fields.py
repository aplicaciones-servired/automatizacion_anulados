"""Catálogo y registro OOP de columnas y métricas disponibles para reportes."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ReportField:
    """Metadatos inmutables de una columna o métrica seleccionable en un informe."""

    key: str
    label: str
    category: str
    data_type: str = "text"  # text | money | number | date | status | code
    default_selected: bool = False
    sortable: bool = True
    export_width: int = 18
    sources: tuple[str, ...] = ("bot", "mysql")

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["sources"] = list(self.sources)
        return data


DETAIL_FIELDS: tuple[ReportField, ...] = (
    ReportField("fecha", "Fecha", "Identificación", "date", True, True, 13),
    ReportField("hora", "Hora", "Identificación", "text", False, True, 11),
    ReportField("empresa", "Empresa", "Identificación", "text", True, True, 14),
    ReportField("zona", "Zona", "Identificación", "text", False, True, 10),
    ReportField("codigo_generado", "Código anulación", "Identificación", "code", True, True, 16),
    ReportField("serie_completa", "Formulario", "Identificación", "code", True, True, 20),
    ReportField("serie", "Serie", "Identificación", "text", False, True, 9),
    ReportField("numero", "Número", "Identificación", "text", False, True, 14),
    ReportField("consecutivo", "Consecutivo MYS", "Identificación", "text", False, True, 18),
    ReportField("motivo", "Motivo", "Clasificación", "text", True, True, 18),
    ReportField("nota", "Causal (Nota)", "Clasificación", "text", True, True, 34),
    ReportField("punto_venta", "Punto de Venta", "Punto de Venta", "text", True, True, 28),
    ReportField("codigo_pdv", "Código PDV", "Punto de Venta", "text", True, True, 13),
    ReportField("subzona", "Subzona PDV", "Punto de Venta", "text", False, True, 18),
    ReportField("cedula_asesora", "Cédula Asesora", "Asesora", "text", True, True, 16),
    ReportField("nombre_asesora", "Nombre Asesora", "Asesora", "text", True, True, 28),
    ReportField("valor", "Valor", "Valores y Sorteo", "money", True, True, 15),
    ReportField("utilidad", "Utilidad", "Valores y Sorteo", "money", False, True, 14),
    ReportField("loteria", "Lotería", "Valores y Sorteo", "text", True, True, 14),
    ReportField("fecha_sorteo", "Fecha Sorteo", "Valores y Sorteo", "date", False, True, 14, ("bot",)),
    ReportField("hora_final", "Hora Cierre", "Valores y Sorteo", "text", False, True, 12),
    ReportField("estado", "Estado", "Auditoría", "status", True, True, 18),
    ReportField("estado_entrega", "Entrega", "Auditoría", "text", False, True, 10),
    ReportField("creador", "Usuario / Creador", "Auditoría", "text", False, True, 18),
    ReportField("grupo", "Grupo WhatsApp", "Auditoría", "text", False, True, 24, ("bot",)),
    ReportField("remitente", "Remitente WA", "Auditoría", "text", False, True, 22, ("bot",)),
    ReportField("observaciones", "Observaciones", "Auditoría", "text", False, True, 34),
    ReportField("detalle", "Detalle / Motivo rechazo", "Auditoría", "text", False, True, 38, ("bot",)),
    ReportField("resuelto_at", "Resuelto en", "Auditoría", "date", False, True, 18, ("bot",)),
    ReportField("id", "ID Solicitud", "Auditoría", "number", False, True, 12, ("bot",)),
)

GROUPED_METRIC_FIELDS: tuple[ReportField, ...] = (
    ReportField("cantidad", "Total registros", "Métricas", "number", True, True, 16),
    ReportField("anulados", "Anulados", "Métricas", "number", True, True, 13),
    ReportField("fallos", "Revisión / Rechazos", "Métricas", "number", True, True, 19),
    ReportField("valor_total", "Valor total", "Métricas", "money", True, True, 16),
    ReportField("valor_anulado", "Valor anulado", "Métricas", "money", True, True, 16),
    ReportField("promedio", "Valor promedio", "Métricas", "money", True, True, 16),
    ReportField("porcentaje", "% del valor", "Métricas", "number", True, True, 13),
    ReportField("motivo_principal", "Motivo principal", "Métricas", "text", False, True, 20),
)


class ReportFieldRegistry:
    """Registro central de columnas de detalle y métricas para reportes."""

    def __init__(self) -> None:
        self._detail_by_key: dict[str, ReportField] = {f.key: f for f in DETAIL_FIELDS}
        self._metric_by_key: dict[str, ReportField] = {f.key: f for f in GROUPED_METRIC_FIELDS}

    def list_detail_fields(self, source: str = "bot") -> list[ReportField]:
        src = (source or "bot").strip().lower()
        return [f for f in DETAIL_FIELDS if src in f.sources]

    def list_metric_fields(self) -> list[ReportField]:
        return list(GROUPED_METRIC_FIELDS)

    def get_field(self, key: str) -> ReportField | None:
        return self._detail_by_key.get(key) or self._metric_by_key.get(key)

    def resolve_detail_columns(self, requested: list[str] | tuple[str, ...], source: str = "bot") -> list[ReportField]:
        """Resuelve las columnas solicitadas en el orden exacto elegido por el usuario."""
        src = (source or "bot").strip().lower()
        available = {f.key: f for f in self.list_detail_fields(src)}
        resolved: list[ReportField] = []
        seen: set[str] = set()
        for raw_key in requested or ():
            key = str(raw_key or "").strip()
            if key in available and key not in seen:
                seen.add(key)
                resolved.append(available[key])
        if resolved:
            return resolved
        return [f for f in self.list_detail_fields(src) if f.default_selected]

    def resolve_metric_columns(self, requested: list[str] | tuple[str, ...]) -> list[ReportField]:
        """Resuelve las métricas solicitadas para reportes agrupados preservando el orden."""
        resolved: list[ReportField] = []
        seen: set[str] = set()
        for raw_key in requested or ():
            key = str(raw_key or "").strip()
            field = self._metric_by_key.get(key)
            if field is not None and key not in seen:
                seen.add(key)
                resolved.append(field)
        if resolved:
            return resolved
        return [f for f in GROUPED_METRIC_FIELDS if f.default_selected]

    def to_metadata_dict(self) -> dict[str, object]:
        return {
            "detail_fields": [f.to_dict() for f in DETAIL_FIELDS],
            "metric_fields": [f.to_dict() for f in GROUPED_METRIC_FIELDS],
        }

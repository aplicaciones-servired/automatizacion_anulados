"""Estrategias OOP para informes en detalle o agrupados."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import Counter
from typing import Any

from src.reporting.fields import ReportField, ReportFieldRegistry
from src.reporting.query import ReportFilter, ReportRow


def _sort_key_value(val: Any, data_type: str) -> tuple[int, Any]:
    if val is None or val == "":
        return (1, "")
    if data_type in {"money", "number"}:
        try:
            return (0, float(val))
        except (TypeError, ValueError):
            return (1, 0.0)
    return (0, str(val).lower())


class BaseReportStrategy(ABC):
    """Contrato común para ejecutar un tipo de reporte."""

    @abstractmethod
    def execute(
        self,
        rows: list[ReportRow],
        flt: ReportFilter,
        registry: ReportFieldRegistry,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
        """Retorna `(columns_meta, projected_rows, total_rows)`."""


class DetailReportStrategy(BaseReportStrategy):
    """Genera el reporte detallado fila por fila con columnas elegidas por el usuario."""

    def execute(
        self,
        rows: list[ReportRow],
        flt: ReportFilter,
        registry: ReportFieldRegistry,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
        columns = registry.resolve_detail_columns(flt.fields, source=flt.source)
        col_keys = [col.key for col in columns]

        sort_col = registry.get_field(flt.sort_by) if flt.sort_by in col_keys else None
        if sort_col is not None:
            reverse = flt.sort_dir == "desc"
            ordered = sorted(
                rows,
                key=lambda r: _sort_key_value(r.get(sort_col.key), sort_col.data_type),
                reverse=reverse,
            )
        elif flt.sort_by in {"fecha", "created_at", ""}:
            ordered = sorted(
                rows,
                key=lambda r: (r.fecha, r.hora, r.id or 0),
                reverse=(flt.sort_dir != "asc"),
            )
        else:
            ordered = list(rows)

        total = len(ordered)
        sliced = ordered[flt.offset : flt.offset + flt.limit]
        projected: list[dict[str, Any]] = []
        for row in sliced:
            item = row.project(col_keys)
            if row.id is not None:
                item["_record_id"] = row.id
            projected.append(item)

        return ([col.to_dict() for col in columns], projected, total)


class GroupedReportStrategy(BaseReportStrategy):
    """Agrupa por dimensión elegida (motivo, PDV, asesora, día, etc.) con métricas configurables."""

    def __init__(
        self,
        *,
        dimension_fields: tuple[ReportField, ...],
        drilldown_key: str,
    ) -> None:
        self.dimension_fields = dimension_fields
        self.drilldown_key = drilldown_key

    def _extract_group_key(self, row: ReportRow) -> tuple[tuple[str, ...], dict[str, Any], str]:
        dim_values: dict[str, Any] = {}
        key_parts: list[str] = []
        for field in self.dimension_fields:
            raw = str(row.get(field.key) or "").strip()
            dim_values[field.key] = raw or "Sin especificar"
            key_parts.append(raw.upper() or "SIN ESPECIFICAR")

        drill_val = str(row.get(self.dimension_fields[0].key) or "").strip()
        if self.drilldown_key == "cedula_asesora" and not drill_val:
            drill_val = str(row.nombre_asesora or "").strip()
        return (tuple(key_parts), dim_values, drill_val)

    def execute(
        self,
        rows: list[ReportRow],
        flt: ReportFilter,
        registry: ReportFieldRegistry,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
        metric_cols = registry.resolve_metric_columns(flt.metrics)
        all_columns: list[ReportField] = [*self.dimension_fields, *metric_cols]

        buckets: dict[tuple[str, ...], dict[str, Any]] = {}
        grand_value = sum(r.valor for r in rows)

        for row in rows:
            g_key, dim_values, drill_val = self._extract_group_key(row)
            bucket = buckets.get(g_key)
            if bucket is None:
                bucket = {
                    "dims": dim_values,
                    "drill_val": drill_val,
                    "cantidad": 0,
                    "anulados": 0,
                    "fallos": 0,
                    "valor_total": 0.0,
                    "valor_anulado": 0.0,
                    "motivos": Counter(),
                }
                buckets[g_key] = bucket

            bucket["cantidad"] += 1
            bucket["valor_total"] += row.valor
            if row.is_annulled():
                bucket["anulados"] += 1
                bucket["valor_anulado"] += row.valor
            if row.is_failure():
                bucket["fallos"] += 1
            if row.motivo:
                bucket["motivos"][row.motivo] += 1

        records: list[dict[str, Any]] = []
        for bucket in buckets.values():
            qty = int(bucket["cantidad"])
            val_tot = float(bucket["valor_total"])
            avg = round(val_tot / qty, 2) if qty > 0 else 0.0
            pct = round((val_tot / grand_value) * 100.0, 1) if grand_value > 0 else 0.0
            top_motivo = bucket["motivos"].most_common(1)[0][0] if bucket["motivos"] else "—"

            computed: dict[str, Any] = {
                **bucket["dims"],
                "cantidad": qty,
                "anulados": int(bucket["anulados"]),
                "fallos": int(bucket["fallos"]),
                "valor_total": round(val_tot, 2),
                "valor_anulado": round(float(bucket["valor_anulado"]), 2),
                "promedio": avg,
                "porcentaje": pct,
                "motivo_principal": top_motivo,
            }
            projected = {col.key: computed.get(col.key, "") for col in all_columns}
            drilldown_payload: dict[str, str] = {
                "filter_key": self.drilldown_key,
                "value": bucket["drill_val"],
            }
            if self.dimension_fields[0].key == "motivo" and "nota" in bucket["dims"]:
                drilldown_payload["nota"] = str(bucket["dims"]["nota"] or "")
            projected["_drilldown"] = drilldown_payload
            records.append(projected)

        col_map = {col.key: col for col in all_columns}
        sort_key = flt.sort_by if flt.sort_by in col_map else (
            "fecha" if self.dimension_fields[0].key == "fecha" else (
                "valor_total" if "valor_total" in col_map else all_columns[-1].key
            )
        )
        sort_col = col_map[sort_key]
        reverse = flt.sort_dir == "desc"
        records.sort(
            key=lambda item: _sort_key_value(item.get(sort_key), sort_col.data_type),
            reverse=reverse,
        )

        total = len(records)
        sliced = records[flt.offset : flt.offset + flt.limit]
        return ([col.to_dict() for col in all_columns], sliced, total)


class ReportStrategyFactory:
    """Instancia la estrategia OOP correspondiente al `report_type` solicitado."""

    _DIM_MOTIVO = ReportField("motivo", "Motivo", "Dimensión", "text", True, True, 20)
    _DIM_NOTA = ReportField("nota", "Causal (Nota)", "Dimensión", "text", True, True, 34)
    _DIM_PDV = ReportField("punto_venta", "Punto de Venta", "Dimensión", "text", True, True, 28)
    _DIM_COD_PDV = ReportField("codigo_pdv", "Código PDV", "Dimensión", "text", True, True, 13)
    _DIM_SUBZONA = ReportField("subzona", "Subzona", "Dimensión", "text", True, True, 18)
    _DIM_CEDULA = ReportField("cedula_asesora", "Cédula Asesora", "Dimensión", "text", True, True, 16)
    _DIM_NOMBRE = ReportField("nombre_asesora", "Nombre Asesora", "Dimensión", "text", True, True, 28)
    _DIM_FECHA = ReportField("fecha", "Fecha", "Dimensión", "date", True, True, 13)
    _DIM_EMPRESA = ReportField("empresa", "Empresa", "Dimensión", "text", True, True, 16)
    _DIM_LOTERIA = ReportField("loteria", "Lotería", "Dimensión", "text", True, True, 16)
    _DIM_ESTADO = ReportField("estado", "Estado", "Dimensión", "status", True, True, 18)

    @classmethod
    def create(cls, report_type: str) -> BaseReportStrategy:
        rt = (report_type or "detail").strip().lower()
        mapping: dict[str, BaseReportStrategy] = {
            "detail": DetailReportStrategy(),
            "by_motivo": GroupedReportStrategy(
                dimension_fields=(cls._DIM_MOTIVO,),
                drilldown_key="motivo",
            ),
            "by_motivo_nota": GroupedReportStrategy(
                dimension_fields=(cls._DIM_MOTIVO, cls._DIM_NOTA),
                drilldown_key="motivo",
            ),
            "by_pdv": GroupedReportStrategy(
                dimension_fields=(cls._DIM_PDV, cls._DIM_COD_PDV, cls._DIM_SUBZONA),
                drilldown_key="pdv",
            ),
            "by_asesora": GroupedReportStrategy(
                dimension_fields=(cls._DIM_CEDULA, cls._DIM_NOMBRE),
                drilldown_key="cedula_asesora",
            ),
            "by_day": GroupedReportStrategy(
                dimension_fields=(cls._DIM_FECHA,),
                drilldown_key="fecha",
            ),
            "by_zona": GroupedReportStrategy(
                dimension_fields=(cls._DIM_EMPRESA,),
                drilldown_key="empresa",
            ),
            "by_loteria": GroupedReportStrategy(
                dimension_fields=(cls._DIM_LOTERIA,),
                drilldown_key="loteria",
            ),
            "by_estado": GroupedReportStrategy(
                dimension_fields=(cls._DIM_ESTADO,),
                drilldown_key="estado",
            ),
        }
        return mapping.get(rt, DetailReportStrategy())

"""Servicio Facade OOP para generación y exportación de reportes personalizados."""

from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Any

from src.business.puntos_venta import PuntosVentaCatalog
from src.business.rules import _now_bogota
from src.core.models import VALID_MOTIVOS, VALID_NOTAS, VALID_SERIES
from src.infrastructure.storage import AuditStorage, VALID_RECORD_ESTADOS
from src.reporting.exporters import ReportExporterFactory
from src.reporting.fields import ReportFieldRegistry
from src.reporting.query import REPORT_TYPES, REPORT_TYPE_LABELS, ReportFilter, ReportResult, ReportRow
from src.reporting.sources import ReportDataSourceFactory
from src.reporting.strategies import ReportStrategyFactory


def _norm_text(val: Any) -> str:
    nfd = unicodedata.normalize("NFD", str(val or ""))
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.upper().split())


class ReportService:
    """Orquesta metadatos, consulta, filtrado, agrupación y exportación de reportes."""

    def __init__(
        self,
        *,
        storage: AuditStorage,
        db_client: Any = None,
        puntos_venta: PuntosVentaCatalog | None = None,
        registry: ReportFieldRegistry | None = None,
    ) -> None:
        self.storage = storage
        self.db_client = db_client
        self.puntos_venta = puntos_venta
        self.registry = registry or ReportFieldRegistry()
        self.source_factory = ReportDataSourceFactory(
            storage=storage,
            db_client=db_client,
            puntos_venta=puntos_venta,
        )

    def get_metadata(self) -> dict[str, Any]:
        """Retorna todo el catálogo interactivo para construir el menú web de reportes."""
        mysql_available = hasattr(self.db_client, "_connect_mysql")
        pdvs: list[dict[str, str]] = []
        subzonas_set: set[str] = set()
        if self.puntos_venta is not None:
            for pv in self.puntos_venta.items:
                pdvs.append(
                    {
                        "zona": pv.zona,
                        "codigo_pdv": pv.codigo_pdv,
                        "nombre_pdv": pv.nombre_pdv,
                        "subzona": pv.subzona,
                    }
                )
                if pv.subzona:
                    subzonas_set.add(pv.subzona)

        return {
            "sources": [
                {
                    "id": "bot",
                    "label": "Bitácora del Bot (SQLite)",
                    "description": "Incluye anulados, pendientes, rechazados, errores y datos WhatsApp.",
                    "available": True,
                },
                {
                    "id": "mysql",
                    "label": "BD Producción (MySQL ANULADOS_NEW_*)",
                    "description": "Registros oficiales de Jamundí y Yumbo (bot + manuales).",
                    "available": mysql_available,
                },
            ],
            "report_types": list(REPORT_TYPES),
            **self.registry.to_metadata_dict(),
            "motivos": list(VALID_MOTIVOS),
            "notas": list(VALID_NOTAS),
            "estados_bot": list(VALID_RECORD_ESTADOS),
            "estados_mysql": ["REGISTRADO", "PENDIENTE", "APROBADO", "RECHAZADO"],
            "series": list(VALID_SERIES),
            "subzonas": sorted(subzonas_set),
            "pdvs": pdvs,
        }

    @staticmethod
    def _matches_filter(row: ReportRow, flt: ReportFilter) -> bool:
        if flt.zona and row.zona != flt.zona:
            return False

        if flt.motivos and row.motivo.upper() not in flt.motivos:
            return False

        if flt.notas:
            nota_norm = _norm_text(row.nota)
            if not any(_norm_text(target) == nota_norm for target in flt.notas):
                return False

        if flt.estados and row.estado.upper() not in flt.estados:
            return False

        if flt.serie and row.serie.upper() != flt.serie:
            return False

        if flt.pdv:
            q_pdv = _norm_text(flt.pdv)
            hay_pdv = f"{_norm_text(row.punto_venta)} {_norm_text(row.codigo_pdv)} {_norm_text(row.observaciones)}"
            if q_pdv not in hay_pdv:
                return False

        if flt.subzona:
            if _norm_text(flt.subzona) not in _norm_text(row.subzona):
                return False

        if flt.cedula_asesora:
            q_ced = flt.cedula_asesora.strip()
            if q_ced not in row.cedula_asesora:
                return False

        if flt.nombre_asesora:
            if _norm_text(flt.nombre_asesora) not in _norm_text(row.nombre_asesora):
                return False

        if flt.loteria:
            if _norm_text(flt.loteria) not in _norm_text(row.loteria):
                return False

        if flt.creador:
            q_cre = _norm_text(flt.creador)
            if q_cre not in _norm_text(row.creador) and q_cre not in _norm_text(row.remitente):
                return False

        if flt.valor_min is not None and row.valor < flt.valor_min:
            return False
        if flt.valor_max is not None and row.valor > flt.valor_max:
            return False

        if flt.search:
            q = _norm_text(flt.search)
            haystack = " ".join(
                _norm_text(part)
                for part in (
                    row.codigo_generado,
                    row.serie_completa,
                    row.consecutivo,
                    row.motivo,
                    row.nota,
                    row.punto_venta,
                    row.codigo_pdv,
                    row.cedula_asesora,
                    row.nombre_asesora,
                    row.loteria,
                    row.grupo,
                    row.remitente,
                    row.observaciones,
                    row.detalle,
                )
                if part
            )
            if q not in haystack:
                return False

        return True

    @staticmethod
    def _build_summary(rows: list[ReportRow]) -> dict[str, Any]:
        total = len(rows)
        anulados = sum(1 for r in rows if r.is_annulled())
        fallos = sum(1 for r in rows if r.is_failure())
        valor_total = round(sum(r.valor for r in rows), 2)
        valor_anulado = round(sum(r.valor for r in rows if r.is_annulled()), 2)
        unique_pdvs = len({(r.codigo_pdv or r.punto_venta).strip() for r in rows if (r.codigo_pdv or r.punto_venta).strip()})
        unique_asesoras = len(
            {(r.cedula_asesora or r.nombre_asesora).strip() for r in rows if (r.cedula_asesora or r.nombre_asesora).strip()}
        )
        return {
            "total_records": total,
            "anulados": anulados,
            "fallos": fallos,
            "valor_total": valor_total,
            "valor_anulado": valor_anulado,
            "unique_pdvs": unique_pdvs,
            "unique_asesoras": unique_asesoras,
        }

    @staticmethod
    def _build_chart(rows: list[ReportRow], report_type: str) -> list[dict[str, Any]]:
        if not rows:
            return []

        key_map = {
            "detail": ("motivo", "motivo"),
            "by_motivo": ("motivo", "motivo"),
            "by_motivo_nota": ("nota", "motivo"),
            "by_pdv": ("punto_venta", "pdv"),
            "by_asesora": ("nombre_asesora", "cedula_asesora"),
            "by_day": ("fecha", "fecha"),
            "by_zona": ("empresa", "empresa"),
            "by_loteria": ("loteria", "loteria"),
            "by_estado": ("estado", "estado"),
        }
        attr, filter_key = key_map.get(report_type, ("motivo", "motivo"))

        agg: dict[str, dict[str, Any]] = {}
        for r in rows:
            label = str(r.get(attr) or "").strip() or "Sin especificar"
            filter_val = str(r.get("cedula_asesora" if filter_key == "cedula_asesora" else attr) or "").strip() or label
            entry = agg.get(label)
            if entry is None:
                entry = {"label": label, "value": 0.0, "count": 0, "filter_key": filter_key, "filter_value": filter_val}
                agg[label] = entry
            entry["value"] += r.valor
            entry["count"] += 1

        ranked = sorted(agg.values(), key=lambda x: (x["value"], x["count"]), reverse=True)[:10]
        for item in ranked:
            item["value"] = round(float(item["value"]), 2)
        return ranked

    def generate(self, raw_query: dict[str, Any] | None, *, for_export: bool = False) -> ReportResult:
        flt = ReportFilter.from_dict(raw_query)
        if not flt.date_from and not flt.date_to:
            today_iso = _now_bogota().strftime("%Y-%m-%d")
            flt.date_from = today_iso
            flt.date_to = today_iso
        if for_export:
            flt.offset = 0
            flt.limit = 20000

        source = self.source_factory.create(flt.source)
        raw_rows = source.fetch_rows(flt)
        filtered = [row for row in raw_rows if self._matches_filter(row, flt)]

        strategy = ReportStrategyFactory.create(flt.report_type)
        columns, result_rows, total_matching = strategy.execute(filtered, flt, self.registry)

        return ReportResult(
            source=flt.source,
            report_type=flt.report_type,
            report_label=REPORT_TYPE_LABELS.get(flt.report_type, flt.report_type),
            date_from=flt.date_from,
            date_to=flt.date_to,
            total_matching=total_matching,
            returned_rows=len(result_rows),
            offset=flt.offset,
            limit=flt.limit,
            columns=columns,
            rows=result_rows,
            summary=self._build_summary(filtered),
            chart=self._build_chart(filtered, flt.report_type),
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    def export(self, raw_query: dict[str, Any] | None, fmt: str) -> tuple[bytes, str, str]:
        result = self.generate(raw_query, for_export=True)
        exporter = ReportExporterFactory.create(fmt)
        return exporter.export(result)

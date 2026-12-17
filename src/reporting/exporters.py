"""Exportadores OOP de reportes (CSV UTF-8 BOM, Excel XLSX nativo y JSON)."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from abc import ABC, abstractmethod
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from src.reporting.query import ReportResult

_INVALID_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_text(value: Any) -> str:
    cleaned = _INVALID_XML_CHARS_RE.sub("", str(value if value is not None else ""))
    return xml_escape(cleaned)


def _col_letter(idx_one_based: int) -> str:
    result = ""
    n = idx_one_based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


class BaseReportExporter(ABC):
    """Contrato común para serializar un `ReportResult` en formato descargable."""

    @abstractmethod
    def export(self, result: ReportResult) -> tuple[bytes, str, str]:
        """Retorna `(content_bytes, content_type, filename)`."""

    @staticmethod
    def _build_filename(result: ReportResult, ext: str) -> str:
        from_part = result.date_from or "inicio"
        to_part = result.date_to or "hoy"
        return f"reporte_{result.source}_{result.report_type}_{from_part}_a_{to_part}.{ext}"


class CsvReportExporter(BaseReportExporter):
    """Exportador CSV con BOM UTF-8 compatible directamente con Excel."""

    def export(self, result: ReportResult) -> tuple[bytes, str, str]:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\r\n")
        cols = result.columns
        writer.writerow([col["label"] for col in cols])
        for row in result.rows:
            writer.writerow([row.get(col["key"], "") for col in cols])
        content = ("\ufeff" + buf.getvalue()).encode("utf-8")
        return (
            content,
            "text/csv; charset=utf-8",
            self._build_filename(result, "csv"),
        )


class JsonReportExporter(BaseReportExporter):
    """Exportador JSON estructurado con resumen, columnas elegidas y filas."""

    def export(self, result: ReportResult) -> tuple[bytes, str, str]:
        clean_rows = [
            {k: v for k, v in row.items() if not str(k).startswith("_")}
            for row in result.rows
        ]
        payload = {
            **result.to_dict(),
            "rows": clean_rows,
        }
        content = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        return (
            content,
            "application/json; charset=utf-8",
            self._build_filename(result, "json"),
        )


class XlsxReportExporter(BaseReportExporter):
    """Generador nativo OOXML `.xlsx` (2 hojas: Datos y Resumen) sin dependencias externas."""

    @staticmethod
    def _cell_xml(ref: str, value: Any, data_type: str, style_idx: int) -> str:
        if data_type in {"money", "number"} and value not in ("", None):
            try:
                num = float(value)
                num_str = str(int(num)) if num.is_integer() else f"{num:.2f}"
                return f'<c r="{ref}" s="{style_idx}"><v>{num_str}</v></c>'
            except (TypeError, ValueError):
                pass
        return f'<c r="{ref}" t="inlineStr" s="{style_idx}"><is><t>{_xml_text(value)}</t></is></c>'

    @classmethod
    def _build_data_sheet_xml(cls, result: ReportResult) -> str:
        cols = result.columns
        col_widths_xml = "".join(
            f'<col min="{i}" max="{i}" width="{max(12, min(int(col.get("export_width") or 18), 48))}" customWidth="1"/>'
            for i, col in enumerate(cols, 1)
        )

        rows_xml: list[str] = []
        header_cells = "".join(
            f'<c r="{_col_letter(c_idx)}1" t="inlineStr" s="1"><is><t>{_xml_text(col["label"])}</t></is></c>'
            for c_idx, col in enumerate(cols, 1)
        )
        rows_xml.append(f'<row r="1" ht="24" customHeight="1">{header_cells}</row>')

        for r_idx, row in enumerate(result.rows, 2):
            cells: list[str] = []
            for c_idx, col in enumerate(cols, 1):
                key = str(col["key"])
                dtype = str(col.get("data_type") or "text")
                style = 2 if dtype == "money" else 0
                cells.append(cls._cell_xml(f"{_col_letter(c_idx)}{r_idx}", row.get(key, ""), dtype, style))
            rows_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

        last_col = _col_letter(max(1, len(cols)))
        last_row = max(1, len(result.rows) + 1)
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            f"<cols>{col_widths_xml}</cols>"
            f"<sheetData>{''.join(rows_xml)}</sheetData>"
            f'<autoFilter ref="A1:{last_col}{last_row}"/>'
            "</worksheet>"
        )

    @classmethod
    def _build_summary_sheet_xml(cls, result: ReportResult) -> str:
        s = result.summary or {}
        pairs = [
            ("Informe", result.report_label, "text"),
            ("Fuente", "Bitácora Bot (SQLite)" if result.source == "bot" else "BD Producción (MySQL)", "text"),
            ("Fecha desde", result.date_from or "Sin límite", "text"),
            ("Fecha hasta", result.date_to or "Sin límite", "text"),
            ("Generado", result.generated_at, "text"),
            ("Registros filtrados", s.get("total_records", 0), "number"),
            ("Anulados", s.get("anulados", 0), "number"),
            ("Revisión / Rechazos / Error", s.get("fallos", 0), "number"),
            ("Valor total", s.get("valor_total", 0.0), "money"),
            ("Valor anulado", s.get("valor_anulado", 0.0), "money"),
            ("Puntos de venta únicos", s.get("unique_pdvs", 0), "number"),
            ("Asesoras únicas", s.get("unique_asesoras", 0), "number"),
        ]
        rows_xml = [
            '<row r="1" ht="24" customHeight="1">'
            '<c r="A1" t="inlineStr" s="1"><is><t>Indicador</t></is></c>'
            '<c r="B1" t="inlineStr" s="1"><is><t>Valor</t></is></c>'
            "</row>"
        ]
        for idx, (label, val, dtype) in enumerate(pairs, 2):
            c1 = f'<c r="A{idx}" t="inlineStr" s="0"><is><t>{_xml_text(label)}</t></is></c>'
            c2 = cls._cell_xml(f"B{idx}", val, dtype, 2 if dtype == "money" else 0)
            rows_xml.append(f'<row r="{idx}">{c1}{c2}</row>')

        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<cols><col min="1" max="1" width="30" customWidth="1"/><col min="2" max="2" width="34" customWidth="1"/></cols>'
            f"<sheetData>{''.join(rows_xml)}</sheetData>"
            "</worksheet>"
        )

    def export(self, result: ReportResult) -> tuple[bytes, str, str]:
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>"
        )
        rels_root = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        )
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            "<sheets>"
            '<sheet name="Datos" sheetId="1" r:id="rId1"/>'
            '<sheet name="Resumen" sheetId="2" r:id="rId2"/>'
            "</sheets>"
            "</workbook>"
        )
        workbook_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>"
        )
        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<numFmts count="1"><numFmt numFmtId="164" formatCode="$#,##0"/></numFmts>'
            '<fonts count="2">'
            '<font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font>'
            "</fonts>"
            '<fills count="3">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF1E293B"/></patternFill></fill>'
            "</fills>"
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="3">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
            '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            "</cellXfs>"
            "</styleSheet>"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
            zf.writestr("_rels/.rels", rels_root.encode("utf-8"))
            zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels.encode("utf-8"))
            zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
            zf.writestr("xl/worksheets/sheet1.xml", self._build_data_sheet_xml(result).encode("utf-8"))
            zf.writestr("xl/worksheets/sheet2.xml", self._build_summary_sheet_xml(result).encode("utf-8"))

        return (
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            self._build_filename(result, "xlsx"),
        )


class ReportExporterFactory:
    """Instancia el exportador correspondiente al formato elegido."""

    @staticmethod
    def create(fmt: str) -> BaseReportExporter:
        norm = (fmt or "csv").strip().lower()
        if norm == "xlsx":
            return XlsxReportExporter()
        if norm == "json":
            return JsonReportExporter()
        if norm == "csv":
            return CsvReportExporter()
        raise ValueError(f"Formato de exportación no soportado: {fmt}. Use csv, xlsx o json.")

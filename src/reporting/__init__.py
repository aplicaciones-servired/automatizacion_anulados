"""Paquete OOP para generación interactiva y exportación de reportes personalizados."""

from src.reporting.fields import ReportField, ReportFieldRegistry
from src.reporting.query import REPORT_TYPES, ReportFilter, ReportResult, ReportRow
from src.reporting.service import ReportService

__all__ = [
    "REPORT_TYPES",
    "ReportField",
    "ReportFieldRegistry",
    "ReportFilter",
    "ReportResult",
    "ReportRow",
    "ReportService",
]

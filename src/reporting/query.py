"""Objetos de consulta, fila canónica y resultado del generador de reportes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

REPORT_TYPES: tuple[dict[str, str], ...] = (
    {
        "id": "detail",
        "label": "Detalle personalizado",
        "description": "Listado fila por fila con exactamente las columnas que selecciones y ordenes.",
        "mode": "detail",
    },
    {
        "id": "by_motivo",
        "label": "Por Motivo",
        "description": "Totales, cantidades y porcentaje agrupados por motivo de anulación.",
        "mode": "grouped",
    },
    {
        "id": "by_motivo_nota",
        "label": "Por Motivo y Causal",
        "description": "Desglose combinado de motivo + causal exacta (nota).",
        "mode": "grouped",
    },
    {
        "id": "by_pdv",
        "label": "Por Punto de Venta",
        "description": "Ranking de puntos de venta con código, subzona y motivo principal.",
        "mode": "grouped",
    },
    {
        "id": "by_asesora",
        "label": "Por Asesora / Cédula",
        "description": "Auditoría por cédula y nombre de asesora con valor y motivos frecuentes.",
        "mode": "grouped",
    },
    {
        "id": "by_day",
        "label": "Por Día",
        "description": "Evolución diaria de anulaciones, fallos y montos en el periodo.",
        "mode": "grouped",
    },
    {
        "id": "by_zona",
        "label": "Por Empresa / Zona",
        "description": "Comparativo consolidado entre SERVIRED (39628) y MULTIRED (39627).",
        "mode": "grouped",
    },
    {
        "id": "by_loteria",
        "label": "Por Lotería",
        "description": "Distribución de anulaciones y montos por lotería / sorteo.",
        "mode": "grouped",
    },
    {
        "id": "by_estado",
        "label": "Por Estado",
        "description": "Conteo y valor por estado (ANULADO, RECHAZADO, REVISION_MANUAL, etc.).",
        "mode": "grouped",
    },
)

REPORT_TYPE_LABELS: dict[str, str] = {item["id"]: item["label"] for item in REPORT_TYPES}


def _normalize_iso_date(raw: Any) -> str:
    clean = str(raw or "").strip()
    if not clean:
        return ""
    if len(clean) >= 10 and clean[4:5] == "-" and clean[7:8] == "-":
        try:
            return datetime.strptime(clean[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            return ""
    for fmt in ("%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(clean[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _parse_float_opt(raw: Any) -> float | None:
    if raw is None:
        return None
    clean = str(raw).strip()
    if not clean:
        return None
    clean = clean.replace("$", "").replace(" ", "").replace(",", "")
    try:
        return float(clean)
    except ValueError:
        return None


def _str_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",")]
        return [item for item in items if item]
    if isinstance(raw, (list, tuple, set)):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


@dataclass
class ReportFilter:
    """Especificación normalizada de consulta enviada desde la web o Python."""

    source: str = "bot"
    report_type: str = "detail"
    date_from: str = ""
    date_to: str = ""
    zona: str = ""
    motivos: list[str] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    estados: list[str] = field(default_factory=list)
    pdv: str = ""
    subzona: str = ""
    cedula_asesora: str = ""
    nombre_asesora: str = ""
    loteria: str = ""
    serie: str = ""
    creador: str = ""
    search: str = ""
    valor_min: float | None = None
    valor_max: float | None = None
    fields: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    sort_by: str = ""
    sort_dir: str = "desc"
    limit: int = 100
    offset: int = 0

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ReportFilter":
        payload = raw if isinstance(raw, dict) else {}
        source = str(payload.get("source") or "bot").strip().lower()
        if source not in {"bot", "mysql"}:
            source = "bot"

        report_type = str(payload.get("report_type") or "detail").strip().lower()
        if report_type not in REPORT_TYPE_LABELS:
            report_type = "detail"

        d_from = _normalize_iso_date(payload.get("date_from") or payload.get("from"))
        d_to = _normalize_iso_date(payload.get("date_to") or payload.get("to"))
        if d_from and d_to and d_from > d_to:
            d_from, d_to = d_to, d_from

        v_min = _parse_float_opt(payload.get("valor_min"))
        v_max = _parse_float_opt(payload.get("valor_max"))
        if v_min is not None and v_max is not None and v_min > v_max:
            v_min, v_max = v_max, v_min

        sort_dir = str(payload.get("sort_dir") or "desc").strip().lower()
        if sort_dir not in {"asc", "desc"}:
            sort_dir = "desc"

        try:
            limit_val = int(payload.get("limit") or 100)
        except (TypeError, ValueError):
            limit_val = 100
        limit_val = max(1, min(limit_val, 20000))

        try:
            offset_val = int(payload.get("offset") or 0)
        except (TypeError, ValueError):
            offset_val = 0
        offset_val = max(0, offset_val)

        return cls(
            source=source,
            report_type=report_type,
            date_from=d_from,
            date_to=d_to,
            zona=str(payload.get("zona") or "").strip(),
            motivos=[m.upper() for m in _str_list(payload.get("motivos"))],
            notas=_str_list(payload.get("notas")),
            estados=[e.upper() for e in _str_list(payload.get("estados"))],
            pdv=str(payload.get("pdv") or "").strip(),
            subzona=str(payload.get("subzona") or "").strip(),
            cedula_asesora=str(payload.get("cedula_asesora") or "").strip(),
            nombre_asesora=str(payload.get("nombre_asesora") or "").strip(),
            loteria=str(payload.get("loteria") or "").strip(),
            serie=str(payload.get("serie") or "").strip().upper(),
            creador=str(payload.get("creador") or "").strip(),
            search=str(payload.get("search") or "").strip(),
            valor_min=v_min,
            valor_max=v_max,
            fields=_str_list(payload.get("fields")),
            metrics=_str_list(payload.get("metrics")),
            sort_by=str(payload.get("sort_by") or "").strip(),
            sort_dir=sort_dir,
            limit=limit_val,
            offset=offset_val,
        )


@dataclass
class ReportRow:
    """Registro normalizado independiente de la fuente de datos (`bot` o `mysql`)."""

    id: int | None = None
    source: str = "bot"
    fecha: str = ""
    hora: str = ""
    created_at: str = ""
    zona: str = ""
    empresa: str = ""
    codigo_generado: str = ""
    serie: str = ""
    numero: str = ""
    serie_completa: str = ""
    consecutivo: str = ""
    motivo: str = ""
    nota: str = ""
    punto_venta: str = ""
    codigo_pdv: str = ""
    subzona: str = ""
    cedula_asesora: str = ""
    nombre_asesora: str = ""
    valor: float = 0.0
    utilidad: float = 0.0
    loteria: str = ""
    fecha_sorteo: str = ""
    hora_final: str = ""
    estado: str = ""
    estado_entrega: str = ""
    creador: str = ""
    grupo: str = ""
    remitente: str = ""
    observaciones: str = ""
    detalle: str = ""
    resuelto_at: str = ""

    def get(self, key: str) -> Any:
        return getattr(self, key, "")

    def project(self, keys: list[str]) -> dict[str, Any]:
        return {key: self.get(key) for key in keys}

    def is_annulled(self) -> bool:
        if self.source == "mysql":
            return True
        return self.estado.upper() == "ANULADO"

    def is_failure(self) -> bool:
        if self.source == "mysql":
            return False
        return self.estado.upper() in {"REVISION_MANUAL", "RECHAZADO", "ERROR"}


@dataclass
class ReportResult:
    """Salida serializable de una ejecución de reporte personalizado."""

    source: str
    report_type: str
    report_label: str
    date_from: str
    date_to: str
    total_matching: int
    returned_rows: int
    offset: int
    limit: int
    columns: list[dict[str, Any]]
    rows: list[dict[str, Any]]
    summary: dict[str, Any]
    chart: list[dict[str, Any]]
    generated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

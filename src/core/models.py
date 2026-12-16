"""Modelos de datos y constantes del dominio Control de Anulados."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

ZONA_NAMES: dict[str, str] = {
    "39628": "SERVIRED",
    "39627": "MULTIRED",
}

ZONA_POR_SERIE: dict[str, str] = {
    "G1S": "39628",
    "G1M": "39627",
}

EXEMPT_LOTTERY_CODES: set[str] = {"306", "308"}

VALID_SERIES: tuple[str, ...] = ("G1S", "G1M", "100", "200")

VALID_MOTIVOS: tuple[str, ...] = (
    "EN BLANCO",
    "BIEN IMPRESO",
    "MAL IMPRESO",
    "NO IMPRESO",
    "PROMOCIONAL",
)

VALID_NOTAS: tuple[str, ...] = (
    "Error en el valor del formulario",
    "Error en el numero de serie",
    "Error en la loteria",
    "Formulario impreso en papel blanco",
    "Impresion incompleta (termino de rollo)",
    "Serie ilegible",
    "Serie duplicada",
    "Informacion remontada",
    "Informacion incompleta",
    "No imprimio la serie",
    "Formulario no llego fisico",
    "Formulario cortado o danado",
    "Impreso en lapiz",
    "Otros",
)

PRINT_DEFECT_NOTAS: frozenset[str] = frozenset(
    {
        "Impresion incompleta (termino de rollo)",
        "Serie ilegible",
        "Serie duplicada",
        "Informacion remontada",
        "Informacion incompleta",
        "Formulario cortado o danado",
        "Impreso en lapiz",
    }
)


def normalize_numero(raw_numero: str) -> str:
    """Normaliza el consecutivo numérico a 10 dígitos con ceros a la izquierda."""
    digits = "".join(ch for ch in (raw_numero or "") if ch.isdigit())
    if not digits:
        return ""
    if len(digits) > 10:
        return digits[-10:]
    return digits.zfill(10)


class ExtractedTicket(BaseModel):
    """Resultado estructurado extraído de la foto y del mensaje."""

    es_anulacion: bool = Field(
        default=True,
        description="True si corresponde a una anulación de colilla/formulario; False si es otro trámite.",
    )
    tiene_marca_anulado: bool = Field(
        default=False,
        description="True si en la foto aparece escrita o sellada la palabra ANULADO/ANULADA/ANULADOS/ANULAR sobre el formulario.",
    )
    serie: Optional[str] = Field(default=None, description="Prefijo de serie: G1S, G1M, 100 o 200.")
    numero: Optional[str] = Field(default=None, description="Número de 10 dígitos del formulario (sin prefijo de serie).")
    motivo: Optional[str] = Field(default=None, description="Uno de: EN BLANCO, BIEN IMPRESO, MAL IMPRESO, NO IMPRESO.")
    nota: Optional[str] = Field(default=None, description="Causal exacta del aplicativo Control de Anulados.")
    observaciones: str = Field(default="", description="Detalle adicional legible o manuscrito para Observación del registro.")
    valor_foto: Optional[int] = Field(default=None, description="Valor en pesos visto en la foto o texto, si es legible.")
    cedula_foto: Optional[str] = Field(default=None, description="Cédula del colocador/vendedor vista en la foto o texto, si es legible.")
    loteria_foto: Optional[str] = Field(default=None, description="Lotería vista en la foto o texto, si es legible.")
    punto_venta_foto: Optional[str] = Field(default=None, description="Nombre o número del punto de venta visto en la foto o texto, si aparece.")
    confianza: float = Field(default=0.0, ge=0.0, le=1.0, description="Confianza global de lectura de 0.0 a 1.0.")
    explicacion: str = Field(default="", description="Resumen breve de lo observado en la foto y el mensaje.")
    motor: str = Field(default="unknown", description="Motor usado para la extracción (gemini / rapidocr / manual).")


class ExtractedBatch(BaseModel):
    """Resultado de extracción que puede contener 1 o varios formularios en una misma foto."""

    es_anulacion: bool = True
    explicacion: str = ""
    formularios: list[ExtractedTicket] = Field(default_factory=list)
    motor: str = "unknown"


class LookupResult(BaseModel):
    """Resultado de consultar un formulario en `buscar-central.php`."""

    found: bool = False
    can_annul: bool = False
    already_annulled: bool = False
    closed: bool = False
    not_found: bool = False
    zona: str = ""
    serie: str = ""
    numero: str = ""
    fecha: str = ""
    hora: str = ""
    serie_completa: str = ""
    consecutivo: str = ""
    loteria: str = ""
    fecha_sorteo: str = ""
    hora_final: str = ""
    valor: Optional[float] = None
    utilidad: Optional[float] = None
    documento: str = ""
    vendedor: str = ""
    hora_consulta: str = ""
    estado_badge: str = ""
    existing_codigo: Optional[str] = None
    alert_message: str = ""
    modal_fields: dict[str, str] = Field(default_factory=dict)


class ValidationResult(BaseModel):
    """Resultado de validar reglas de negocio y consistencia antes de anular."""

    ok: bool
    status_on_fail: Literal["RECHAZADO", "REVISION_MANUAL", "DUPLICADO"] = "RECHAZADO"
    reason: str = ""
    motivo: str = ""
    nota: str = ""
    observaciones: str = ""


class ProcessOutcome(BaseModel):
    """Resultado final del procesamiento de una solicitud."""

    record_id: Optional[int] = None
    estado: Literal["ANULADO", "RECHAZADO", "REVISION_MANUAL", "DUPLICADO", "DRY_RUN", "IGNORADO", "ERROR"]
    zona: str
    empresa: str
    serie: str = ""
    numero: str = ""
    motivo: str = ""
    nota: str = ""
    observaciones: str = ""
    valor: Optional[float] = None
    fecha_sorteo: str = ""
    hora_final: str = ""
    codigo_generado: Optional[str] = None
    detalle: str = ""
    reply_text: str = ""
    payload_simulado: dict[str, str] = Field(default_factory=dict)

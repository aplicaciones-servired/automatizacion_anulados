"""Validación de reglas de negocio y coherencia entre foto y aplicativo."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from src.core.config import split_wa_phones

from src.core.models import (
    EXEMPT_LOTTERY_CODES,
    ExtractedTicket,
    LookupResult,
    PRINT_DEFECT_NOTAS,
    VALID_MOTIVOS,
    VALID_NOTAS,
    VALID_SERIES,
    ValidationResult,
    ZONA_NAMES,
    ZONA_POR_SERIE,
    normalize_numero,
)

try:
    _BOGOTA_TZ = ZoneInfo("America/Bogota")
except Exception:  # pragma: no cover
    _BOGOTA_TZ = timezone(timedelta(hours=-5))


def _now_bogota() -> datetime:
    return datetime.now(_BOGOTA_TZ).replace(tzinfo=None)


_ANO_NUEVO_CODE_RE = re.compile(r"\bAN[34]\b")
_QZO_CODE_RE = re.compile(r"\bQZO\b")
_DOM_CODE_RE = re.compile(r"\b4DM\b")


def _norm_upper_no_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.upper().split())


def parse_fecha_sorteo_date(fecha_sorteo: str) -> date | None:
    """Parsea `fecha_sorteo` (`dd/mm/yyyy` o `yyyy-mm-dd`) a `date`."""
    fecha = (fecha_sorteo or "").strip()
    if not fecha:
        return None
    for dfmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(fecha, dfmt).date()
        except ValueError:
            continue
    return None


def is_online_lottery(lookup: LookupResult, extracted: ExtractedTicket | None = None) -> bool:
    """Identifica colillas de lotería en línea (ej. LOTERIA DEL VALLE EN LINEA)."""
    parts = [
        str(lookup.loteria or ""),
        str(lookup.modal_fields.get("nombre_loteria", "")),
    ]
    if extracted is not None:
        parts.extend(
            [
                str(extracted.loteria_foto or ""),
                str(extracted.observaciones or ""),
            ]
        )
    combined = _norm_upper_no_accents(" ".join(parts))
    return "EN LINEA" in combined


def detect_special_draw_product(
    lookup: LookupResult,
    extracted: ExtractedTicket | None = None,
) -> str | None:
    """Identifica sorteos especiales (Año Nuevo, Quincenazo, Dominguero) que solo se anulan el día anterior."""
    cod_lot = str(lookup.modal_fields.get("codigo_loteria", "")).strip()
    oracle_text = _norm_upper_no_accents(
        f"{lookup.modal_fields.get('nombre_loteria', '')} {lookup.loteria}"
    )
    extracted_text = _norm_upper_no_accents(
        f"{extracted.loteria_foto or ''} {extracted.observaciones or ''} {extracted.explicacion or ''}"
        if extracted
        else ""
    )
    combined_text = f"{oracle_text} {extracted_text}".strip()

    if "ANO NUEVO" in combined_text or "FIN DE ANO" in combined_text or _ANO_NUEVO_CODE_RE.search(combined_text):
        return "Año Nuevo"
    if cod_lot == "308" or "DOMINGUERO" in combined_text or _DOM_CODE_RE.search(extracted_text):
        return "Dominguero"
    if cod_lot == "306" or "QUINCENAZO" in combined_text or _QZO_CODE_RE.search(extracted_text):
        return "Quincenazo"
    if is_exempt_minimum(lookup):
        return "Quincenazo / Dominguero"
    return None


def _has_explicit_value_error_text(text: str) -> bool:
    """Detecta menciones explícitas de error en el valor en observaciones/texto."""
    norm = _norm_upper_no_accents(text).lower()
    if not norm:
        return False
    return any(
        k in norm
        for k in (
            "error en el valor",
            "error en valor",
            "error valor",
            "err val",
            "valor equivoc",
            "valor incorrect",
            "mal valor",
        )
    )


def is_exempt_minimum(lookup: LookupResult) -> bool:
    """Replica `ca_es_producto_exento_minimo` de `anulados_reglas.php`."""
    flag = str(lookup.modal_fields.get("es_exento_minimo", "")).strip()
    if flag != "":
        return flag == "1"

    cod_lot = str(lookup.modal_fields.get("codigo_loteria", "")).strip()
    if cod_lot in EXEMPT_LOTTERY_CODES:
        return True

    nombre = _norm_upper_no_accents(str(lookup.modal_fields.get("nombre_loteria") or lookup.loteria or ""))
    return "DOMINGUERO" in nombre or "QUINCENAZO" in nombre or "ANO NUEVO" in nombre or "FIN DE ANO" in nombre


def validate_series_for_zona(serie: str, zona: str) -> str | None:
    """Valida que la serie pertenezca a la zona del grupo (ej. G1S->SERVIRED, G1M->MULTIRED)."""
    serie_norm = (serie or "").strip().upper()
    zona_norm = (zona or "").strip()
    expected_zona = ZONA_POR_SERIE.get(serie_norm)
    if expected_zona and zona_norm and expected_zona != zona_norm:
        empresa_ok = ZONA_NAMES.get(expected_zona, expected_zona)
        empresa_act = ZONA_NAMES.get(zona_norm, zona_norm)
        return (
            f"La serie {serie_norm} solo está habilitada para {empresa_ok} ({expected_zona}), "
            f"no para {empresa_act} ({zona_norm})."
        )
    return None


def parse_cierre_datetime(
    fecha_sorteo: str,
    hora_final: str,
    dia_cierre: str | int | None = None,
    ref_dt: datetime | None = None,
) -> datetime | None:
    """Replica `ca_evaluar_cierre_anulado` usando `fecha_sorteo` o `dia_cierre` (1=Dom .. 7=Sáb)."""
    hora = (hora_final or "").strip()
    if not hora:
        return None

    parsed_time = None
    for tfmt in ("%H:%M:%S", "%H:%M"):
        try:
            parsed_time = datetime.strptime(hora, tfmt).time()
            break
        except ValueError:
            continue
    if parsed_time is None:
        return None

    fecha = (fecha_sorteo or "").strip()
    for dfmt in ("%d/%m/%Y", "%Y-%m-%d"):
        if fecha:
            try:
                d = datetime.strptime(fecha, dfmt).date()
                return datetime.combine(d, parsed_time)
            except ValueError:
                continue

    base = ref_dt or _now_bogota()
    if dia_cierre is not None and str(dia_cierre).strip().isdigit():
        dia_oracle = int(str(dia_cierre).strip())
        if 1 <= dia_oracle <= 7:
            objetivo_w = dia_oracle - 1  # 0=Dom .. 6=Sáb
            actual_w = int(base.strftime("%w"))
            salto = (objetivo_w - actual_w + 7) % 7
            return datetime.combine((base + timedelta(days=salto)).date(), parsed_time)

    return datetime.combine(base.date(), parsed_time)


def validate_ticket_for_annulment(
    extracted: ExtractedTicket,
    lookup: LookupResult,
    *,
    zona: str = "",
    min_confidence: float = 0.75,
    require_price_match: bool = True,
    price_tolerance_cop: float = 0.0,
    require_anulado_mark: bool = True,
    now: datetime | None = None,
) -> ValidationResult:
    """Valida lectura, coincidencia de serie/precio y reglas de `anulados_reglas.php`."""
    if extracted.confianza < min_confidence:
        return ValidationResult(
            ok=False,
            status_on_fail="REVISION_MANUAL",
            reason=(
                f"Foto o mensaje poco claros (confianza {extracted.confianza:.2f} < {min_confidence:.2f}). "
                "Envíe una foto más nítida."
            ),
        )

    serie = (extracted.serie or "").strip().upper()
    numero = normalize_numero(extracted.numero or "")
    if serie not in VALID_SERIES or not numero:
        return ValidationResult(
            ok=False,
            status_on_fail="REVISION_MANUAL",
            reason="No se pudo leer con seguridad la serie y el número del formulario en la foto.",
        )

    zona_efectiva = (zona or lookup.zona or "").strip()
    serie_zona_err = validate_series_for_zona(serie, zona_efectiva)
    if serie_zona_err:
        return ValidationResult(ok=False, status_on_fail="RECHAZADO", reason=serie_zona_err)

    if lookup.already_annulled:
        cod_txt = f" (código #{lookup.existing_codigo})" if lookup.existing_codigo else ""
        return ValidationResult(
            ok=False,
            status_on_fail="DUPLICADO",
            reason=f"El formulario {serie}{numero} ya aparece REGISTRADO / ANULADO en el aplicativo{cod_txt}.",
        )

    if require_anulado_mark and not extracted.tiene_marca_anulado:
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason=(
                'El formulario no tiene escrita la palabra "ANULADO" o "ANULAR" en la foto. '
                'Por favor escriba "ANULADO" sobre el formulario y envíe nuevamente la foto.'
            ),
        )

    motivo = (extracted.motivo or "").strip().upper()
    if motivo not in VALID_MOTIVOS:
        return ValidationResult(
            ok=False,
            status_on_fail="REVISION_MANUAL",
            reason="No se identificó un motivo válido (EN BLANCO, BIEN IMPRESO, MAL IMPRESO, NO IMPRESO o PROMOCIONAL).",
        )

    nota_raw = (extracted.nota or "").strip()
    nota = next((n for n in VALID_NOTAS if n.lower() == nota_raw.lower()), None)
    if not nota:
        return ValidationResult(
            ok=False,
            status_on_fail="REVISION_MANUAL",
            reason="No se identificó la causal (NOTA) obligatoria para la anulación.",
        )

    if motivo in {"PROMOCIONAL", "BIEN IMPRESO"} and nota in PRINT_DEFECT_NOTAS:
        motivo = "MAL IMPRESO"
    elif motivo in {"PROMOCIONAL", "BIEN IMPRESO"} and nota == "Formulario impreso en papel blanco":
        motivo = "EN BLANCO"

    online_lottery = is_online_lottery(lookup, extracted)
    if online_lottery and motivo != "MAL IMPRESO":
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason=(
                "Las loterías en línea solo se pueden anular cuando están MAL IMPRESAS "
                "(ej. información remontada, incompleta o daño de impresión)."
            ),
        )

    special_product = None if online_lottery else detect_special_draw_product(lookup, extracted)
    if special_product is not None and motivo == "BIEN IMPRESO":
        motivo = "PROMOCIONAL"
    if (
        special_product is not None
        and motivo == "PROMOCIONAL"
        and nota == "Error en el valor del formulario"
        and not _has_explicit_value_error_text(extracted.observaciones or "")
    ):
        nota = "Otros"

    if lookup.not_found or not lookup.found:
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason=(
                f"El formulario {serie}{numero} no existe, su sorteo ya venció o no pertenece a la zona seleccionada. "
                "Por favor rectifique la serie o envíe una foto donde se vea la información clara."
            ),
        )

    if lookup.closed:
        msg = lookup.alert_message or (
            f"La lotería {lookup.loteria} ya superó la hora de cierre ({lookup.fecha_sorteo} {lookup.hora_final})."
        )
        return ValidationResult(ok=False, status_on_fail="RECHAZADO", reason=msg)

    expected_full_serie = f"{serie}{numero}"
    if lookup.serie_completa and lookup.serie_completa.strip().upper() != expected_full_serie:
        return ValidationResult(
            ok=False,
            status_on_fail="REVISION_MANUAL",
            reason=(
                f"La serie consultada ({expected_full_serie}) no coincide exactamente con la devuelta por "
                f"el aplicativo ({lookup.serie_completa}). No se anula hasta verificar."
            ),
        )

    if lookup.valor is None or lookup.valor <= 0:
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason="El valor del formulario en el aplicativo debe ser mayor a cero para procesar la anulación.",
        )

    # Validación estricta de precio foto/mensaje vs aplicativo antes de anular
    if require_price_match and extracted.valor_foto is None:
        return ValidationResult(
            ok=False,
            status_on_fail="REVISION_MANUAL",
            reason="No se pudo leer el precio en la foto/mensaje. Por favor verifique y vuelva a enviarlo.",
        )

    if extracted.valor_foto is not None:
        diff = abs(float(extracted.valor_foto) - float(lookup.valor))
        if diff > price_tolerance_cop:
            return ValidationResult(
                ok=False,
                status_on_fail="REVISION_MANUAL",
                reason=(
                    f"El precio leído en la foto (${extracted.valor_foto:,}) no coincide. "
                    "Por favor verifique y vuelva a enviarlo."
                ).replace(",", "."),
            )

    current_time = now.replace(tzinfo=None) if now else _now_bogota()
    if special_product is not None and motivo in {"BIEN IMPRESO", "PROMOCIONAL"}:
        sorteo_date = parse_fecha_sorteo_date(lookup.fecha_sorteo)
        if sorteo_date is not None:
            allowed_date = sorteo_date - timedelta(days=1)
            allowed_str = allowed_date.strftime("%d/%m/%Y")
            sorteo_str = sorteo_date.strftime("%d/%m/%Y")
            if current_time.date() < allowed_date:
                return ValidationResult(
                    ok=False,
                    status_on_fail="RECHAZADO",
                    reason=(
                        f"No se puede anular este formulario de {special_product} todavía: "
                        f"solo se permite anular el día anterior al sorteo ({allowed_str}; fecha de sorteo: {sorteo_str})."
                    ),
                )
            if current_time.date() > allowed_date:
                return ValidationResult(
                    ok=False,
                    status_on_fail="RECHAZADO",
                    reason=(
                        f"No se puede anular este formulario de {special_product}: "
                        f"solo se permitía anular el día anterior al sorteo ({allowed_str}; fecha de sorteo: {sorteo_str})."
                    ),
                )

    dia_cierre = lookup.modal_fields.get("dia_cierre")
    cierre_dt = parse_cierre_datetime(lookup.fecha_sorteo, lookup.hora_final, dia_cierre=dia_cierre, ref_dt=current_time)
    if cierre_dt is not None and current_time >= cierre_dt:
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason=f"Lotería cerrada: el límite fue {lookup.fecha_sorteo} a las {lookup.hora_final}.",
        )

    exento = is_exempt_minimum(lookup)
    if motivo == "PROMOCIONAL" and not (exento or special_product is not None):
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason="El motivo PROMOCIONAL solo está habilitado para formularios de Domingueros, Quincenazos y Año Nuevo.",
        )

    if motivo == "BIEN IMPRESO" and not exento and lookup.valor < 6000:
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason=(
                f"Para motivo BIEN IMPRESO el valor del formulario (${int(lookup.valor):,}) "
                "debe ser mayor o igual a $6.000 (excepto Domingueros y Quincenazos)."
            ).replace(",", "."),
        )

    if not lookup.can_annul:
        return ValidationResult(
            ok=False,
            status_on_fail="RECHAZADO",
            reason=lookup.alert_message or "El aplicativo no habilitó el botón de registro para este formulario.",
        )

    return ValidationResult(
        ok=True,
        motivo=motivo,
        nota=nota,
        observaciones=(extracted.observaciones or "").strip(),
    )


def is_primary_alert_schedule(now: datetime | None = None) -> bool:
    """Retorna True en horario principal: Lunes a Sábado de 08:00-12:00 y 14:00-18:00 (Colombia)."""
    current = now.replace(tzinfo=None) if now else _now_bogota()
    if current.weekday() > 5:  # 6 = Domingo
        return False
    minutes = current.hour * 60 + current.minute
    return (8 * 60 <= minutes < 12 * 60) or (14 * 60 <= minutes < 18 * 60)


def resolve_alert_phones(
    zona: str,
    phones: dict[str, str],
    now: datetime | None = None,
) -> tuple[list[str], str]:
    """Resuelve los números de WhatsApp de alerta según horario (principal vs fuera de horario/domingo por zona)."""
    primary_list = split_wa_phones(phones.get("primary"))
    off_39628_list = split_wa_phones(phones.get("offhours_39628"))
    off_39627_list = split_wa_phones(phones.get("offhours_39627"))
    zona_clean = (zona or "").strip()

    if is_primary_alert_schedule(now) and primary_list:
        return (primary_list, "Horario principal (L-S 8am-12pm / 2pm-6pm)")

    if zona_clean == "39628" and off_39628_list:
        return (off_39628_list, "Fuera de horario / Domingo -> Jamundí (39628)")
    if zona_clean == "39627" and off_39627_list:
        return (off_39627_list, "Fuera de horario / Domingo -> Yumbo (39627)")

    fallback = primary_list or off_39628_list or off_39627_list
    return (fallback, "Respaldo disponible")


def resolve_alert_phone(
    zona: str,
    phones: dict[str, str],
    now: datetime | None = None,
) -> tuple[str, str]:
    """Resuelve el destinatario principal (o cadena separada por coma) según horario y zona."""
    resolved, route = resolve_alert_phones(zona, phones, now=now)
    return (",".join(resolved), route)

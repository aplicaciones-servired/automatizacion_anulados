"""Orquestador principal: extracción, consulta, validación, registro y respuesta."""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from src.core.config import Settings
from src.infrastructure.control_anulados import ControlAnuladosClient
from src.core.models import (
    ExtractedTicket,
    LookupResult,
    ProcessOutcome,
    VALID_MOTIVOS,
    VALID_NOTAS,
    ZONA_NAMES,
    ZONA_POR_SERIE,
    normalize_numero,
)
from src.business.puntos_venta import PuntosVentaCatalog, format_observacion
from src.business.rules import _now_bogota, parse_cierre_datetime, validate_series_for_zona, validate_ticket_for_annulment
from src.infrastructure.storage import (
    AuditStorage,
    _UNSET,
    _norm_learning_pattern,
    is_visual_dependent_motivo_pattern,
)
from src.extraction.vision import extract_ticket_info, extract_tickets_batch, retry_ticket_with_zoom

logger = logging.getLogger(__name__)


def format_whatsapp_reply(outcome: ProcessOutcome) -> str:
    """Construye el mensaje exacto que el bot responde citando al usuario en WhatsApp."""
    # Los errores técnicos (Gemini/BD/backend) no se envían al grupo; quedan en log [python], BD y alerta privada.
    if outcome.estado in {"IGNORADO", "DUPLICADO", "ERROR"}:
        return ""
    form_code = f"{outcome.serie}{outcome.numero}" if outcome.serie or outcome.numero else "No identificado"
    valor_txt = f"${int(outcome.valor):,}".replace(",", ".") if outcome.valor is not None else "N/D"

    if outcome.estado == "ANULADO":
        obs_line = f"\n• *Observación:* {outcome.observaciones}" if outcome.observaciones else ""
        return (
            "✅ *ANULADO*\n"
            f"• *ID / Código:* {outcome.codigo_generado}\n"
            f"• *Empresa:* {outcome.empresa}\n"
            f"• *Formulario:* {form_code}\n"
            f"• *Valor:* {valor_txt}\n"
            f"• *Motivo:* {outcome.motivo}\n"
            f"• *Causal:* {outcome.nota}"
            f"{obs_line}"
        )
    if outcome.estado == "DRY_RUN":
        obs_line = f"\n• *Observación:* {outcome.observaciones}" if outcome.observaciones else ""
        return (
            "🧪 *SIMULACIÓN (DRY_RUN) — LISTO PARA ANULAR*\n"
            f"• *Empresa:* {outcome.empresa}\n"
            f"• *Formulario:* {form_code}\n"
            f"• *Valor:* {valor_txt}\n"
            f"• *Motivo:* {outcome.motivo}\n"
            f"• *Causal:* {outcome.nota}"
            f"{obs_line}"
        )
    if outcome.estado == "RECHAZADO":
        return (
            "❌ *NO SE PUDO ANULAR*\n"
            f"• *Empresa:* {outcome.empresa}\n"
            f"• *Formulario:* {form_code}\n"
            f"• *Motivo rechazo:* {outcome.detalle}"
        )
    if outcome.estado == "REVISION_MANUAL":
        header = "⚠️ *PRECIO NO COINCIDE*" if "precio" in (outcome.detalle or "").lower() else "⚠️ *REQUIERE REVISIÓN MANUAL*"
        return (
            f"{header}\n"
            f"• *Empresa:* {outcome.empresa}\n"
            f"• *Formulario:* {form_code}\n"
            f"• *Detalle:* {outcome.detalle}"
        )
    return ""


def format_batch_whatsapp_reply(outcomes: list[ProcessOutcome]) -> str:
    """Consolida la respuesta para 1 o varios formularios en el mismo mensaje."""
    visible = [o for o in outcomes if o.estado not in {"IGNORADO", "DUPLICADO", "ERROR"} and o.reply_text]
    if not visible:
        return ""
    if len(visible) == 1:
        return visible[0].reply_text
    total = len(visible)
    return "\n\n".join(f"*({idx}/{total})*\n{item.reply_text}" for idx, item in enumerate(visible, 1))


def format_alert_message(
    outcomes: list[ProcessOutcome],
    *,
    grupo: str,
    remitente: str,
    texto_mensaje: str = "",
    now_dt: datetime | None = None,
) -> str:
    """Construye la alerta privada para el responsable cuando un formulario no se pudo anular."""
    failed = [o for o in outcomes if o.estado in {"RECHAZADO", "REVISION_MANUAL", "ERROR"}]
    if not failed:
        return ""

    ref_now = now_dt or _now_bogota()
    header_lines = [
        "🚨 *ALERTA — NO SE PUDO ANULAR*",
        f"• *Grupo:* {grupo}",
        f"• *Solicitante:* {remitente}",
    ]
    msg_clean = " ".join((texto_mensaje or "").split())
    if msg_clean:
        header_lines.append(f"• *Mensaje:* {msg_clean[:160]}")

    item_blocks: list[str] = []
    total = len(failed)
    for idx, item in enumerate(failed, 1):
        form_code = f"{item.serie}{item.numero}" if item.serie or item.numero else "No identificado"
        lines: list[str] = []
        if total > 1:
            lines.append(f"*({idx}/{total})*")
        lines.append(f"• *Empresa:* {item.empresa}")
        lines.append(f"• *Formulario:* {form_code}")
        lines.append(f"• *Estado:* {item.estado}")
        if item.valor is not None:
            valor_txt = f"${int(item.valor):,}".replace(",", ".")
            lines.append(f"• *Valor:* {valor_txt}")
        if item.fecha_sorteo and item.hora_final:
            cierre_dt = parse_cierre_datetime(item.fecha_sorteo, item.hora_final, ref_dt=ref_now)
            if cierre_dt is not None:
                mins_left = int((cierre_dt - ref_now).total_seconds() // 60)
                if mins_left <= 0:
                    lines.append(f"• *Cierre:* ⛔ Lotería ya cerrada ({item.hora_final})")
                elif mins_left <= 30:
                    lines.append(f"• *Cierre:* 🚨 URGENTE: cierra en {mins_left} min ({item.hora_final})")
                else:
                    lines.append(f"• *Cierre:* ⏰ {item.hora_final} (faltan {mins_left} min)")
        lines.append(f"• *Motivo:* {item.detalle}")
        item_blocks.append("\n".join(lines))

    return "\n".join(header_lines) + "\n\n" + "\n\n".join(item_blocks)


def _is_non_annulment_text(texto_mensaje: str) -> bool:
    """Detecta mensajes que claramente son de otro trámite (ej. devolución de loterías físicas)."""
    norm = "".join(
        ch for ch in unicodedata.normalize("NFD", (texto_mensaje or "").lower()) if unicodedata.category(ch) != "Mn"
    )
    if not norm:
        return False
    has_annul_kw = any(
        kw in norm for kw in ("anula", "g1s", "g1m", "quincenazo", "dominguero", "ano nuevo", "fin de ano", "en linea", "no imprim", "rollo", "mal impreso", "bien impreso", "remont")
    )
    if has_annul_kw:
        return False
    return "devolucion de loter" in norm or "fraccion" in norm


_NOISE_PHRASES_RE = re.compile(
    r"\b(?:hola|buenos\s+dias|buenas\s+tardes|buenas\s+noches|por\s*favor|para\s+anular|"
    r"me\s+colabora[ns]?|me\s+ayuda[ns]?|gracias|valor|precio|cedula|c\.?c\.?)\b",
    flags=re.IGNORECASE,
)


def _normalize_direct_datetime(
    fecha_insercion: str,
    hora_insercion: str,
) -> tuple[str | None, str | None]:
    """Valida y normaliza fecha (`YYYY-MM-DD`/`DD/MM/YYYY` -> `DD/MM/YYYY`) y hora (`HH:MM`/`HH:MM:SS` -> `HH:MM:SS`)."""
    fecha_raw = (fecha_insercion or "").strip()
    hora_raw = (hora_insercion or "").strip()

    fecha_norm: str | None = None
    if fecha_raw:
        parsed_date = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                parsed_date = datetime.strptime(fecha_raw, fmt)
                break
            except ValueError:
                continue
        if parsed_date is None:
            raise ValueError(f"Fecha de inserción inválida: '{fecha_raw}'. Use YYYY-MM-DD o DD/MM/YYYY.")
        fecha_norm = parsed_date.strftime("%d/%m/%Y")

    hora_norm: str | None = None
    if hora_raw:
        m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", hora_raw)
        if not m:
            raise ValueError(f"Hora de inserción inválida: '{hora_raw}'. Use HH:MM o HH:MM:SS.")
        hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or "0")
        if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
            raise ValueError(f"Hora de inserción fuera de rango: '{hora_raw}'.")
        hora_norm = f"{hh:02d}:{mm:02d}:{ss:02d}"

    return (fecha_norm, hora_norm)


def _extract_clean_motivo_phrase(texto_mensaje: str) -> str:
    """Extrae una frase útil de motivo desde el texto de WhatsApp, filtrando saludos y códigos."""
    if not texto_mensaje:
        return ""
    norm = "".join(
        ch for ch in unicodedata.normalize("NFD", texto_mensaje) if unicodedata.category(ch) != "Mn"
    )
    cleaned = re.sub(r"\b(?:G1S|G1M|100|200)\s*-?\s*\d{4,10}\b", " ", norm, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d{4,12}\b", " ", cleaned)
    cleaned = _NOISE_PHRASES_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 6 or len(cleaned) > 120 or not any(ch.isalpha() for ch in cleaned):
        return ""
    return cleaned.upper()


class AnnulmentProcessor:
    """Coordina la lectura de foto, validación y registro en `controlanulados2`."""

    def __init__(
        self,
        settings: Settings,
        client: ControlAnuladosClient,
        storage: AuditStorage,
    ) -> None:
        self.settings = settings
        self.client = client
        self.storage = storage
        self.puntos_venta = PuntosVentaCatalog.from_csv(settings.puntos_venta_path)

    def process_message(
        self,
        *,
        zona: str,
        grupo: str,
        remitente: str,
        texto_mensaje: str,
        foto_path: Path,
        wa_message_id: str | None = None,
        persist: bool = True,
        dry_run_override: bool | None = None,
    ) -> tuple[list[ProcessOutcome], str]:
        """Procesa una foto que puede contener 1 o varios formularios y retorna `(outcomes, reply_text)`."""
        empresa = ZONA_NAMES.get(zona, zona)

        if wa_message_id and self.storage.is_message_processed(wa_message_id):
            dup = ProcessOutcome(
                estado="DUPLICADO",
                zona=zona,
                empresa=empresa,
                detalle="Este mensaje de WhatsApp ya fue procesado anteriormente.",
            )
            dup.reply_text = format_whatsapp_reply(dup)
            return ([dup], "")

        if _is_non_annulment_text(texto_mensaje) or self.storage.find_ignore_pattern(texto_mensaje, zona):
            ignored = ProcessOutcome(
                estado="IGNORADO",
                zona=zona,
                empresa=empresa,
                detalle="Mensaje ignorado: no corresponde a anulación de formulario.",
            )
            if persist:
                self._save(ignored, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return ([ignored], "")

        try:
            learning_ctx = self.storage.build_gemini_learning_context(zona, record_instruction_hits=True)
            extract_kwargs: dict[str, object] = {
                "gemini_api_key": self.settings.gemini_api_key,
                "gemini_model": self.settings.gemini_model,
                "verify_unmarked": self.settings.require_anulado_mark,
            }
            if learning_ctx:
                extract_kwargs["learning_context"] = learning_ctx
            batch = extract_tickets_batch(
                foto_path,
                texto_mensaje,
                **extract_kwargs,
            )
        except Exception as exc:
            err = ProcessOutcome(
                estado="ERROR",
                zona=zona,
                empresa=empresa,
                detalle=str(exc),
            )
            err.reply_text = format_whatsapp_reply(err)
            if persist:
                self._save(err, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return ([err], err.reply_text)

        if not batch.es_anulacion:
            ignored = ProcessOutcome(
                estado="IGNORADO",
                zona=zona,
                empresa=empresa,
                detalle=batch.explicacion or "Foto/mensaje ignorado: no es una solicitud de anulación.",
            )
            if persist:
                self._save(ignored, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return ([ignored], "")

        if not batch.formularios:
            rev = ProcessOutcome(
                estado="REVISION_MANUAL",
                zona=zona,
                empresa=empresa,
                detalle=batch.explicacion or "No se pudo leer ningún formulario en la foto.",
            )
            rev.reply_text = format_whatsapp_reply(rev)
            if persist:
                self._save(rev, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return ([rev], rev.reply_text)

        outcomes: list[ProcessOutcome] = []
        for idx, ticket in enumerate(batch.formularios, 1):
            item_msg_id = None
            if wa_message_id:
                item_msg_id = wa_message_id if idx == 1 else f"{wa_message_id}#{idx}"
            outcome = self.process_request(
                zona=zona,
                grupo=grupo,
                remitente=remitente,
                texto_mensaje=texto_mensaje,
                foto_path=foto_path,
                wa_message_id=item_msg_id,
                override_extraction=ticket,
                persist=persist,
                dry_run_override=dry_run_override,
                is_multi_ticket=len(batch.formularios) > 1,
            )
            outcomes.append(outcome)

        return (outcomes, format_batch_whatsapp_reply(outcomes))

    def _classify_zoom_retry_focus(
        self,
        extracted: ExtractedTicket,
        lookup: LookupResult,
        validation: Any,
        *,
        serie_zona_err: str | None = None,
    ) -> str | None:
        if lookup.already_annulled or lookup.closed:
            return None
        if serie_zona_err:
            return "series"
        serie = (extracted.serie or "").strip().upper()
        numero = normalize_numero(extracted.numero or "")
        if not serie or not numero:
            return "series"
        if lookup.not_found or not lookup.found:
            return "series"
        if self.settings.require_anulado_mark and not extracted.tiene_marca_anulado:
            return "anulado_mark"
        if not validation.ok:
            reason_low = (validation.reason or "").lower()
            if "precio" in reason_low:
                return "price"
            if (
                extracted.confianza < self.settings.min_confidence
                or "motivo" in reason_low
                or "causal" in reason_low
                or "bien impreso" in reason_low
                or "día anterior al sorteo" in reason_low
            ):
                return "motivo"
        return None

    def process_request(
        self,
        *,
        zona: str,
        grupo: str,
        remitente: str,
        texto_mensaje: str,
        foto_path: Path | None = None,
        wa_message_id: str | None = None,
        override_extraction: ExtractedTicket | None = None,
        persist: bool = True,
        require_price_match_override: bool | None = None,
        dry_run_override: bool | None = None,
        is_multi_ticket: bool = False,
    ) -> ProcessOutcome:
        empresa = ZONA_NAMES.get(zona, zona)

        if wa_message_id and self.storage.is_message_processed(wa_message_id):
            outcome = ProcessOutcome(
                estado="DUPLICADO",
                zona=zona,
                empresa=empresa,
                detalle="Este mensaje de WhatsApp ya fue procesado anteriormente.",
            )
            outcome.reply_text = format_whatsapp_reply(outcome)
            return outcome

        if override_extraction is None and (
            _is_non_annulment_text(texto_mensaje) or self.storage.find_ignore_pattern(texto_mensaje, zona)
        ):
            outcome = ProcessOutcome(
                estado="IGNORADO",
                zona=zona,
                empresa=empresa,
                detalle="Mensaje ignorado: no corresponde a anulación de formulario.",
            )
            outcome.reply_text = ""
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        try:
            if override_extraction is not None:
                extracted = override_extraction
            elif foto_path is not None:
                learning_ctx = self.storage.build_gemini_learning_context(zona, record_instruction_hits=True)
                extract_kwargs: dict[str, object] = {
                    "gemini_api_key": self.settings.gemini_api_key,
                    "gemini_model": self.settings.gemini_model,
                    "verify_unmarked": self.settings.require_anulado_mark,
                }
                if learning_ctx:
                    extract_kwargs["learning_context"] = learning_ctx
                extracted = extract_ticket_info(
                    foto_path,
                    texto_mensaje,
                    **extract_kwargs,
                )
            else:
                raise RuntimeError("No se recibió imagen ni datos extraídos para procesar.")
        except Exception as exc:
            outcome = ProcessOutcome(
                estado="ERROR",
                zona=zona,
                empresa=empresa,
                detalle=str(exc),
            )
            outcome.reply_text = format_whatsapp_reply(outcome)
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        if not extracted.es_anulacion:
            outcome = ProcessOutcome(
                estado="IGNORADO",
                zona=zona,
                empresa=empresa,
                detalle=extracted.explicacion or "Foto/mensaje ignorado: no es una solicitud de anulación.",
            )
            outcome.reply_text = ""
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        zoom_retry_used = False
        can_zoom_retry = (
            foto_path is not None
            and foto_path.exists()
            and bool(self.settings.gemini_api_key)
            and not is_multi_ticket
            and (override_extraction is None or (override_extraction.motor or "") != "manual:web")
        )
        serie = (extracted.serie or "").strip().upper()
        numero = normalize_numero(extracted.numero or "")

        serie_zona_err = validate_series_for_zona(serie, zona) if serie else None
        if serie_zona_err and can_zoom_retry:
            zoom_retry_used = True
            retried = retry_ticket_with_zoom(
                foto_path,
                texto_mensaje,
                focus="series",
                previous_ticket=extracted,
                api_key=self.settings.gemini_api_key,
                model=self.settings.gemini_model,
                zona=zona,
                failure_reason=serie_zona_err,
            )
            if retried is not None:
                cand_serie = (retried.serie or "").strip().upper()
                cand_numero = normalize_numero(retried.numero or "")
                cand_err = validate_series_for_zona(cand_serie, zona) if cand_serie else "sin serie"
                if not cand_err and cand_numero:
                    logger.info(
                        "Zoom automático rescató serie por zona: %s%s -> %s%s",
                        serie,
                        numero,
                        cand_serie,
                        cand_numero,
                    )
                    extracted = retried
                    serie = cand_serie
                    numero = cand_numero
                    serie_zona_err = None

        if serie_zona_err:
            outcome = ProcessOutcome(
                estado="RECHAZADO",
                zona=zona,
                empresa=empresa,
                serie=serie,
                numero=numero,
                motivo=extracted.motivo or "",
                nota=extracted.nota or "",
                observaciones=extracted.observaciones or "",
                detalle=serie_zona_err,
            )
            outcome.reply_text = format_whatsapp_reply(outcome)
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        if serie and numero:
            existing_code = self.storage.get_annulled_code(zona, serie, numero)
            if existing_code is not None:
                outcome = ProcessOutcome(
                    estado="DUPLICADO",
                    zona=zona,
                    empresa=empresa,
                    serie=serie,
                    numero=numero,
                    motivo=extracted.motivo or "",
                    nota=extracted.nota or "",
                    codigo_generado=existing_code,
                    detalle=f"El formulario {serie}{numero} ya fue anulado por el bot (Código: {existing_code or 'registrado'}).",
                )
                outcome.reply_text = format_whatsapp_reply(outcome)
                if persist:
                    self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
                return outcome

        lookup = LookupResult(zona=zona, serie=serie, numero=numero)
        if serie and numero:
            try:
                lookup = self.client.buscar_formulario(zona=zona, serie=serie, numero=numero)
            except Exception as exc:
                outcome = ProcessOutcome(
                    estado="ERROR",
                    zona=zona,
                    empresa=empresa,
                    serie=serie,
                    numero=numero,
                    detalle=f"Error consultando el aplicativo: {exc}",
                )
                outcome.reply_text = format_whatsapp_reply(outcome)
                if persist:
                    self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
                return outcome

        if override_extraction is None or (override_extraction.motor or "") != "manual:web":
            learned_mot = self.storage.find_motivo_pattern(texto_mensaje, zona, record_hit=False)
            if learned_mot is None and extracted.observaciones:
                learned_mot = self.storage.find_motivo_pattern(extracted.observaciones, zona, record_hit=False)
            if learned_mot:
                updates: dict[str, str] = {}
                mot_rule = str(learned_mot.get("motivo") or "").strip()
                nota_rule = str(learned_mot.get("nota") or "").strip()
                patron_rule = str(learned_mot.get("patron") or "").strip()
                is_manual_rule = str(learned_mot.get("origen") or "").lower() == "manual"
                preserve_visual_no_impreso = (
                    (extracted.motivo or "").strip().upper() == "NO IMPRESO"
                    and is_visual_dependent_motivo_pattern(patron_rule)
                    and mot_rule.upper() != "NO IMPRESO"
                )
                if not preserve_visual_no_impreso:
                    if is_manual_rule:
                        if mot_rule:
                            updates["motivo"] = mot_rule
                        if nota_rule:
                            updates["nota"] = nota_rule
                        if updates:
                            extracted = extracted.model_copy(update=updates)
                        self.storage.increment_learning_hit(int(learned_mot["id"]))
                    else:
                        if not extracted.motivo and mot_rule:
                            updates["motivo"] = mot_rule
                        if not extracted.nota and nota_rule:
                            updates["nota"] = nota_rule
                        if updates:
                            extracted = extracted.model_copy(update=updates)
                            self.storage.increment_learning_hit(int(learned_mot["id"]))
                        elif (extracted.motivo or "").strip().upper() == mot_rule.upper() and (
                            (extracted.nota or "").strip().lower() == nota_rule.lower() or not nota_rule
                        ):
                            self.storage.increment_learning_hit(int(learned_mot["id"]))

        effective_require_price = (
            self.settings.require_price_match
            if require_price_match_override is None
            else require_price_match_override
        )
        validation = validate_ticket_for_annulment(
            extracted,
            lookup,
            zona=zona,
            min_confidence=self.settings.min_confidence,
            require_price_match=effective_require_price,
            price_tolerance_cop=self.settings.price_tolerance_cop,
            require_anulado_mark=self.settings.require_anulado_mark,
        )

        if not validation.ok and can_zoom_retry and not zoom_retry_used:
            zoom_focus = self._classify_zoom_retry_focus(extracted, lookup, validation)
            if zoom_focus is not None:
                zoom_retry_used = True
                retried = retry_ticket_with_zoom(
                    foto_path,
                    texto_mensaje,
                    focus=zoom_focus,
                    previous_ticket=extracted,
                    api_key=self.settings.gemini_api_key,
                    model=self.settings.gemini_model,
                    zona=zona,
                    failure_reason=validation.reason,
                )
                if retried is not None:
                    prev_serie, prev_numero = serie, numero
                    new_serie = (retried.serie or "").strip().upper()
                    new_numero = normalize_numero(retried.numero or "")
                    extracted = retried
                    serie = new_serie
                    numero = new_numero
                    series_changed = bool(new_serie and new_numero and (new_serie != prev_serie or new_numero != prev_numero))
                    if series_changed:
                        new_zone_err = validate_series_for_zona(new_serie, zona)
                        if new_zone_err:
                            outcome = ProcessOutcome(
                                estado="RECHAZADO",
                                zona=zona,
                                empresa=empresa,
                                serie=new_serie,
                                numero=new_numero,
                                motivo=extracted.motivo or "",
                                nota=extracted.nota or "",
                                observaciones=extracted.observaciones or "",
                                detalle=new_zone_err,
                            )
                            outcome.reply_text = format_whatsapp_reply(outcome)
                            if persist:
                                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
                            return outcome
                        existing_code = self.storage.get_annulled_code(zona, new_serie, new_numero)
                        if existing_code is not None:
                            outcome = ProcessOutcome(
                                estado="DUPLICADO",
                                zona=zona,
                                empresa=empresa,
                                serie=new_serie,
                                numero=new_numero,
                                motivo=extracted.motivo or "",
                                nota=extracted.nota or "",
                                codigo_generado=existing_code,
                                detalle=f"El formulario {new_serie}{new_numero} ya fue anulado por el bot (Código: {existing_code or 'registrado'}).",
                            )
                            outcome.reply_text = format_whatsapp_reply(outcome)
                            if persist:
                                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
                            return outcome
                        try:
                            lookup = self.client.buscar_formulario(zona=zona, serie=new_serie, numero=new_numero)
                        except Exception as exc:
                            outcome = ProcessOutcome(
                                estado="ERROR",
                                zona=zona,
                                empresa=empresa,
                                serie=new_serie,
                                numero=new_numero,
                                detalle=f"Error consultando el aplicativo: {exc}",
                            )
                            outcome.reply_text = format_whatsapp_reply(outcome)
                            if persist:
                                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
                            return outcome

                    validation = validate_ticket_for_annulment(
                        extracted,
                        lookup,
                        zona=zona,
                        min_confidence=self.settings.min_confidence,
                        require_price_match=effective_require_price,
                        price_tolerance_cop=self.settings.price_tolerance_cop,
                        require_anulado_mark=self.settings.require_anulado_mark,
                    )
                    if validation.ok:
                        logger.info(
                            "Reintento automático con zoom (%s) rescató y aprobó %s%s.",
                            zoom_focus,
                            serie,
                            numero,
                        )

        if not validation.ok:
            outcome = ProcessOutcome(
                estado=validation.status_on_fail,
                zona=zona,
                empresa=empresa,
                serie=serie,
                numero=numero,
                motivo=extracted.motivo or "",
                nota=extracted.nota or "",
                observaciones=extracted.observaciones or "",
                valor=lookup.valor,
                fecha_sorteo=lookup.fecha_sorteo,
                hora_final=lookup.hora_final,
                codigo_generado=lookup.existing_codigo,
                detalle=validation.reason,
            )
            outcome.reply_text = format_whatsapp_reply(outcome)
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        pdv_code_db = (
            lookup.modal_fields.get("ubcneg_trtrio_codigo")
            or lookup.modal_fields.get("codigo_pdv")
            or lookup.modal_fields.get("id_punto")
            or ""
        ).strip()
        pv_raw = (extracted.punto_venta_foto or "").strip() or None
        matched_pv = None
        if pdv_code_db:
            matched_in_zona = self.puntos_venta.get_by_codigo(pdv_code_db, zona=zona)
            matched_any = self.puntos_venta.get_by_codigo(pdv_code_db)
            if matched_in_zona is None and matched_any is not None and matched_any.zona and matched_any.zona != zona:
                empresa_ok = ZONA_NAMES.get(matched_any.zona, matched_any.zona)
                outcome = ProcessOutcome(
                    estado="RECHAZADO",
                    zona=zona,
                    empresa=empresa,
                    serie=serie,
                    numero=numero,
                    motivo=validation.motivo,
                    nota=validation.nota,
                    observaciones=validation.observaciones,
                    valor=lookup.valor,
                    fecha_sorteo=lookup.fecha_sorteo,
                    hora_final=lookup.hora_final,
                    detalle=(
                        f"El punto de venta {matched_any.nombre_pdv} (código {pdv_code_db}) "
                        f"pertenece a {empresa_ok} ({matched_any.zona}), no a {empresa} ({zona})."
                    ),
                )
                outcome.reply_text = format_whatsapp_reply(outcome)
                if persist:
                    self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
                return outcome

            if matched_in_zona is not None:
                matched_pv = matched_in_zona
            else:
                logger.warning("Código PDV %s no encontrado en puntos_venta.csv; usando respaldo.", pdv_code_db)
                matched_pv = (
                    self.puntos_venta.match(pv_raw, zona=zona)
                    if pv_raw
                    else self.puntos_venta.match_in_text(texto_mensaje, zona=zona)
                )
                if matched_pv is None and not pv_raw:
                    pv_raw = f"PDV {pdv_code_db}"
        else:
            matched_pv = (
                self.puntos_venta.match(pv_raw, zona=zona)
                if pv_raw
                else self.puntos_venta.match_in_text(texto_mensaje, zona=zona)
            )
        if matched_pv is None:
            learned_pdv = self.storage.find_pdv_alias(pv_raw or texto_mensaje, zona)
            if learned_pdv:
                codigo_obj = str(learned_pdv.get("valor_objetivo") or "").strip()
                if codigo_obj:
                    matched_pv = self.puntos_venta.get_by_codigo(codigo_obj, zona=zona) or self.puntos_venta.get_by_codigo(codigo_obj)
        elif pv_raw or texto_mensaje:
            learned_pdv = self.storage.find_pdv_alias(pv_raw or texto_mensaje, zona, record_hit=False)
            if learned_pdv and str(learned_pdv.get("valor_objetivo") or "").strip() == matched_pv.codigo_pdv:
                self.storage.increment_learning_hit(int(learned_pdv["id"]))
        obs_final = format_observacion(validation.observaciones, pv_raw, matched_pv)

        effective_dry_run = self.settings.dry_run if dry_run_override is None else bool(dry_run_override)
        try:
            ok, codigo, payload, msg = self.client.registrar_anulacion(
                lookup,
                motivo=validation.motivo,
                nota=validation.nota,
                observaciones=obs_final,
                dry_run=effective_dry_run,
            )
        except Exception as exc:
            outcome = ProcessOutcome(
                estado="ERROR",
                zona=zona,
                empresa=empresa,
                serie=serie,
                numero=numero,
                motivo=validation.motivo,
                nota=validation.nota,
                observaciones=obs_final,
                valor=lookup.valor,
                fecha_sorteo=lookup.fecha_sorteo,
                hora_final=lookup.hora_final,
                detalle=f"Error al registrar en insert-central.php: {exc}",
            )
            outcome.reply_text = format_whatsapp_reply(outcome)
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        estado = "DRY_RUN" if effective_dry_run else ("ANULADO" if ok else "ERROR")
        outcome = ProcessOutcome(
            estado=estado,
            zona=zona,
            empresa=empresa,
            serie=serie,
            numero=numero,
            motivo=validation.motivo,
            nota=validation.nota,
            observaciones=obs_final,
            valor=lookup.valor,
            fecha_sorteo=lookup.fecha_sorteo,
            hora_final=lookup.hora_final,
            codigo_generado=codigo,
            detalle=msg,
            payload_simulado=payload,
        )
        outcome.reply_text = format_whatsapp_reply(outcome)
        saved_id: int | None = None
        if persist:
            saved_id = self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            self._auto_learn(
                zona=zona,
                estado=estado,
                pdv_code_db=pdv_code_db,
                pv_raw=pv_raw,
                matched_pv=matched_pv,
                texto_mensaje=texto_mensaje,
                motivo=validation.motivo,
                nota=validation.nota,
                saved_id=saved_id,
            )
        return outcome

    def _auto_learn(
        self,
        *,
        zona: str,
        estado: str,
        pdv_code_db: str,
        pv_raw: str | None,
        matched_pv,
        texto_mensaje: str,
        motivo: str,
        nota: str,
        saved_id: int | None,
    ) -> None:
        """Aprende silenciosamente alias de PDV y patrones de motivo desde casos validados."""
        try:
            if pdv_code_db and matched_pv is not None and pv_raw and len(pv_raw.strip()) >= 4:
                raw_norm = _norm_learning_pattern(pv_raw)
                official_norm = _norm_learning_pattern(matched_pv.nombre_pdv)
                code_norm = _norm_learning_pattern(matched_pv.codigo_pdv)
                if raw_norm and raw_norm not in {official_norm, code_norm} and not raw_norm.startswith("PDV "):
                    self.storage.upsert_learning(
                        tipo="pdv_alias",
                        origen="auto",
                        zona=zona,
                        patron=pv_raw,
                        valor_objetivo=matched_pv.codigo_pdv,
                        etiqueta=matched_pv.nombre_pdv,
                        solicitud_id=saved_id,
                    )

            if estado == "ANULADO" and motivo and nota:
                phrase = _extract_clean_motivo_phrase(texto_mensaje)
                if phrase and not is_visual_dependent_motivo_pattern(phrase):
                    self.storage.upsert_learning(
                        tipo="motivo_patron",
                        origen="auto",
                        zona=zona,
                        patron=phrase,
                        valor_objetivo=f"{motivo}|{nota}",
                        etiqueta="Auto-aprendido",
                        solicitud_id=saved_id,
                    )
        except Exception as exc:
            logger.debug("Auto-aprendizaje omitido sin afectar operación: %s", exc)

    def _load_manageable_record(self, record_id: int) -> dict[str, Any]:
        rec = self.storage.get_solicitud(int(record_id))
        if not rec:
            raise ValueError("Solicitud no encontrada.")
        if str(rec.get("estado") or "").upper() == "ANULADO":
            raise ValueError("Esta solicitud ya fue anulada.")
        return rec

    def reprocess_record(
        self,
        record_id: int,
        *,
        texto_mensaje: str | None = None,
    ) -> tuple[list[ProcessOutcome], str, dict[str, Any]]:
        """Reintenta la lectura con Gemini y todas las reglas de negocio sobre una solicitud previa."""
        rec = self._load_manageable_record(record_id)
        foto_path_str = str(rec.get("foto_path") or "").strip()
        if not foto_path_str or not Path(foto_path_str).is_file():
            raise ValueError("La foto original ya no existe en disco.")

        texto_final = str(rec.get("texto_mensaje") or "") if texto_mensaje is None else str(texto_mensaje)
        retry_msg_id = f"retry:{record_id}:{uuid4().hex[:8]}"

        outcomes, reply_text = self.process_message(
            zona=str(rec["zona"]),
            grupo=str(rec["grupo"]),
            remitente=str(rec.get("remitente") or ""),
            texto_mensaje=texto_final,
            foto_path=Path(foto_path_str),
            wa_message_id=retry_msg_id,
            persist=True,
        )

        if any(o.estado in {"ANULADO", "DRY_RUN", "DUPLICADO", "IGNORADO"} for o in outcomes):
            states_txt = ", ".join(o.estado for o in outcomes)
            first_id = next((o.record_id for o in outcomes if o.record_id is not None), None)
            self.storage.mark_solicitud_resolved(
                int(record_id),
                nota=f"Reprocesado -> {states_txt}",
                resuelto_por_id=first_id,
                resolved=True,
                include_attempts=True,
            )

        updated_rec = self.storage.get_solicitud(int(record_id)) or rec
        return (outcomes, reply_text, updated_rec)

    def manual_annul_record(
        self,
        record_id: int,
        *,
        serie: str,
        numero: str,
        motivo: str,
        nota: str,
        observaciones: str = "",
        valor_foto: int | None = None,
    ) -> tuple[ProcessOutcome, str, dict[str, Any]]:
        """Ejecuta una anulación validando los datos corregidos manualmente desde el panel web."""
        rec = self._load_manageable_record(record_id)

        serie_clean = (serie or "").strip().upper()
        numero_clean = normalize_numero(numero or "")
        motivo_clean = (motivo or "").strip().upper()
        nota_clean = (nota or "").strip()
        obs_clean = (observaciones or "").strip()

        if valor_foto is not None and int(valor_foto) > 0:
            valor_int: int | None = int(valor_foto)
            require_price_override: bool | None = None
        else:
            valor_int = None
            require_price_override = False

        ticket = ExtractedTicket(
            es_anulacion=True,
            tiene_marca_anulado=True,
            serie=serie_clean or None,
            numero=numero_clean or None,
            motivo=motivo_clean or None,
            nota=nota_clean or None,
            observaciones=obs_clean,
            valor_foto=valor_int,
            confianza=1.0,
            explicacion=f"Corrección manual desde panel web (origen #{record_id})",
            motor="manual:web",
        )

        foto_path_str = str(rec.get("foto_path") or "").strip()
        outcome = self.process_request(
            zona=str(rec["zona"]),
            grupo=str(rec["grupo"]),
            remitente=str(rec.get("remitente") or ""),
            texto_mensaje=str(rec.get("texto_mensaje") or ""),
            foto_path=Path(foto_path_str) if foto_path_str else None,
            wa_message_id=f"manual:{record_id}:{uuid4().hex[:8]}",
            override_extraction=ticket,
            persist=True,
            require_price_match_override=require_price_override,
        )

        if outcome.estado in {"ANULADO", "DRY_RUN", "DUPLICADO", "IGNORADO"}:
            self.storage.mark_solicitud_resolved(
                int(record_id),
                nota=f"Corrección manual -> {outcome.estado}",
                resuelto_por_id=outcome.record_id,
                resolved=True,
                include_attempts=True,
            )

        updated_rec = self.storage.get_solicitud(int(record_id)) or rec
        return (outcome, outcome.reply_text, updated_rec)

    def update_record(
        self,
        record_id: int,
        *,
        zona: Any = _UNSET,
        serie: Any = _UNSET,
        numero: Any = _UNSET,
        motivo: Any = _UNSET,
        nota: Any = _UNSET,
        observaciones: Any = _UNSET,
        valor: Any = _UNSET,
        estado: Any = _UNSET,
        codigo_generado: Any = _UNSET,
        detalle: Any = _UNSET,
        texto_mensaje: Any = _UNSET,
        remitente: Any = _UNSET,
        sync_db: bool = False,
    ) -> tuple[dict[str, Any], bool, str]:
        """Actualiza los campos de un registro en SQLite y opcionalmente en MySQL si está ANULADO."""
        rid = int(record_id)
        existing = self.storage.get_solicitud(rid)
        if existing is None:
            raise ValueError("Solicitud no encontrada.")

        eff_zona = str(existing.get("zona") or "").strip() if zona is _UNSET else str(zona or "").strip()
        eff_estado = (
            str(existing.get("estado") or "").strip().upper()
            if estado is _UNSET
            else str(estado or "").strip().upper()
        )
        eff_codigo = (
            str(existing.get("codigo_generado") or "").strip()
            if codigo_generado is _UNSET
            else str(codigo_generado or "").strip()
        )
        eff_motivo = (
            str(existing.get("motivo") or "").strip().upper()
            if motivo is _UNSET
            else str(motivo or "").strip().upper()
        )
        eff_nota = str(existing.get("nota") or "").strip() if nota is _UNSET else str(nota or "").strip()
        eff_obs = (
            str(existing.get("observaciones") or "").strip()
            if observaciones is _UNSET
            else str(observaciones or "").strip()
        )

        db_synced = False
        db_message = ""
        if sync_db:
            if eff_estado != "ANULADO":
                raise ValueError("Solo se puede sincronizar con la BD externa cuando el estado es ANULADO.")
            if not eff_codigo or not eff_codigo.isdigit():
                raise ValueError("Se requiere un código generado numérico para sincronizar con la BD externa.")
            if not eff_motivo or eff_motivo not in VALID_MOTIVOS:
                raise ValueError("Motivo inválido o vacío para sincronizar con la BD externa.")
            if not eff_nota or eff_nota not in VALID_NOTAS:
                raise ValueError("Causal (nota) inválida o vacía para sincronizar con la BD externa.")

            updater = getattr(self.client, "actualizar_anulacion", None)
            if callable(updater):
                ok_db, db_message = updater(
                    zona=eff_zona,
                    codigo=eff_codigo,
                    motivo=eff_motivo,
                    nota=eff_nota,
                    observaciones=eff_obs,
                    dry_run=self.settings.dry_run,
                )
                if not ok_db and not self.settings.dry_run:
                    raise ValueError(db_message or "No se pudo actualizar la anulación en la BD externa.")
                db_synced = bool(ok_db)
            else:
                db_message = "Sincronización externa solo disponible en modo BD directo."

        updated = self.storage.update_solicitud(
            rid,
            zona=zona,
            serie=serie,
            numero=numero,
            motivo=motivo,
            nota=nota,
            observaciones=observaciones,
            valor=valor,
            estado=estado,
            codigo_generado=codigo_generado,
            detalle=detalle,
            texto_mensaje=texto_mensaje,
            remitente=remitente,
        )
        if updated is None:
            raise ValueError("Solicitud no encontrada.")
        return (updated, db_synced, db_message)

    @staticmethod
    def _lookup_to_summary(lookup: LookupResult) -> dict[str, Any]:
        return {
            "found": bool(lookup.found),
            "can_annul": bool(lookup.can_annul),
            "already_annulled": bool(lookup.already_annulled),
            "existing_codigo": lookup.existing_codigo,
            "closed": bool(lookup.closed),
            "not_found": bool(lookup.not_found),
            "zona": str(lookup.zona or ""),
            "serie": str(lookup.serie or ""),
            "numero": str(lookup.numero or ""),
            "serie_completa": str(lookup.serie_completa or ""),
            "loteria": str(lookup.loteria or ""),
            "fecha_sorteo": str(lookup.fecha_sorteo or ""),
            "hora_final": str(lookup.hora_final or ""),
            "valor": lookup.valor,
            "vendedor": str(lookup.vendedor or ""),
            "documento": str(lookup.documento or ""),
            "estado_badge": str(lookup.estado_badge or ""),
            "alert_message": str(lookup.alert_message or ""),
            "ubcneg_trtrio_codigo": str(
                lookup.modal_fields.get("ubcneg_trtrio_codigo")
                or lookup.modal_fields.get("codigo_pdv")
                or lookup.modal_fields.get("id_punto")
                or ""
            ).strip(),
        }

    def _resolve_pdv_for_direct(
        self,
        *,
        zona: str,
        pdv_code_db: str,
        pv_raw: str | None = None,
        texto_mensaje: str = "",
    ) -> tuple[Any, str | None]:
        code = (pdv_code_db or "").strip()
        if code:
            matched = self.puntos_venta.get_by_codigo(code, zona=zona) or self.puntos_venta.get_by_codigo(code)
            if matched is not None:
                return (matched, pv_raw)
            if not pv_raw:
                pv_raw = f"PDV {code}"
        matched_txt = (
            self.puntos_venta.match(pv_raw, zona=zona)
            if pv_raw
            else self.puntos_venta.match_in_text(texto_mensaje, zona=zona)
        )
        return (matched_txt, pv_raw)

    def analyze_photo_for_direct_insert(
        self,
        *,
        zona: str,
        foto_path: Path,
        texto_mensaje: str = "",
    ) -> dict[str, Any]:
        """Extrae datos con Gemini y pre-consulta Oracle/MySQL para inserción directa desde el panel web."""
        zona_norm = (zona or "").strip()
        if zona_norm not in ZONA_NAMES:
            raise ValueError(f"Zona inválida: {zona_norm}")

        learning_ctx = self.storage.build_gemini_learning_context(zona_norm, record_instruction_hits=False)
        extract_kwargs: dict[str, object] = {
            "gemini_api_key": self.settings.gemini_api_key,
            "gemini_model": self.settings.gemini_model,
            "verify_unmarked": False,
        }
        if learning_ctx:
            extract_kwargs["learning_context"] = learning_ctx
        batch = extract_tickets_batch(foto_path, texto_mensaje, **extract_kwargs)

        candidates: list[dict[str, Any]] = []
        for t in batch.formularios:
            t_serie = (t.serie or "").strip().upper()
            t_num = normalize_numero(t.numero or "")
            t_zona = ZONA_POR_SERIE.get(t_serie, zona_norm) if t_serie else zona_norm
            candidates.append(
                {
                    "serie": t_serie,
                    "numero": t_num,
                    "motivo": t.motivo or "",
                    "nota": t.nota or "",
                    "observaciones": t.observaciones or "",
                    "valor_foto": t.valor_foto,
                    "confianza": t.confianza,
                    "tiene_marca_anulado": bool(t.tiene_marca_anulado),
                    "explicacion": t.explicacion or "",
                    "punto_venta_foto": t.punto_venta_foto or "",
                    "loteria_foto": t.loteria_foto or "",
                    "cedula_foto": t.cedula_foto or "",
                    "suggested_zona": t_zona,
                }
            )

        primary = candidates[0] if candidates else None
        suggested_zona = primary["suggested_zona"] if primary else zona_norm
        eff_serie = primary["serie"] if primary else ""
        eff_numero = primary["numero"] if primary else ""

        lookup_summary: dict[str, Any] | None = None
        lookup_error = ""
        pdv_code_db = ""
        if eff_serie and eff_numero:
            try:
                lookup = self.client.buscar_formulario(
                    zona=suggested_zona,
                    serie=eff_serie,
                    numero=eff_numero,
                    allow_expired=True,
                )
                lookup_summary = self._lookup_to_summary(lookup)
                pdv_code_db = lookup_summary["ubcneg_trtrio_codigo"]
            except Exception as exc:
                lookup_error = str(exc)

        pv_raw = (primary.get("punto_venta_foto") if primary else "") or None
        matched_pv, pv_fallback = self._resolve_pdv_for_direct(
            zona=suggested_zona,
            pdv_code_db=pdv_code_db,
            pv_raw=pv_raw,
            texto_mensaje=texto_mensaje,
        )
        suggested_obs = format_observacion(
            primary.get("observaciones", "") if primary else "",
            pv_fallback,
            matched_pv,
        )

        return {
            "es_anulacion": bool(batch.es_anulacion),
            "explicacion": batch.explicacion or "",
            "motor": batch.motor or "",
            "suggested_zona": suggested_zona,
            "extracted": primary,
            "candidates": candidates,
            "lookup": lookup_summary,
            "lookup_error": lookup_error,
            "suggested_observaciones": suggested_obs,
        }

    def lookup_for_direct_insert(
        self,
        *,
        zona: str,
        serie: str,
        numero: str,
    ) -> dict[str, Any]:
        """Consulta Oracle/MySQL y PDV canónico para los datos ingresados en Inserción directa BD."""
        zona_norm = (zona or "").strip()
        if zona_norm not in ZONA_NAMES:
            raise ValueError(f"Zona inválida: {zona_norm}")
        serie_norm = (serie or "").strip().upper()
        numero_norm = normalize_numero(numero or "")
        if not serie_norm or not numero_norm:
            raise ValueError("Se requieren 'serie' y 'numero' para consultar Oracle.")
        serie_err = validate_series_for_zona(serie_norm, zona_norm)
        if serie_err:
            raise ValueError(serie_err)

        lookup = self.client.buscar_formulario(
            zona=zona_norm,
            serie=serie_norm,
            numero=numero_norm,
            allow_expired=True,
        )
        summary = self._lookup_to_summary(lookup)
        matched_pv, pv_fallback = self._resolve_pdv_for_direct(
            zona=zona_norm,
            pdv_code_db=summary["ubcneg_trtrio_codigo"],
        )
        pdv_label = format_observacion("", pv_fallback, matched_pv)
        return {
            "lookup": summary,
            "pdv_label": pdv_label,
        }

    def direct_insert_annulment(
        self,
        *,
        zona: str,
        serie: str,
        numero: str,
        motivo: str,
        nota: str,
        observaciones: str = "",
        texto_mensaje: str = "",
        foto_path: Path | None = None,
        remitente: str = "Panel Web (Directo)",
        fecha_insercion: str = "",
        hora_insercion: str = "",
    ) -> ProcessOutcome:
        """Inserta una anulación directamente en BD externa + SQLite omitiendo filtros de WhatsApp/bot."""
        fecha_override, hora_override = _normalize_direct_datetime(fecha_insercion, hora_insercion)

        zona_norm = (zona or "").strip()
        if zona_norm not in ZONA_NAMES:
            raise ValueError(f"Zona inválida: {zona_norm}")
        empresa = ZONA_NAMES[zona_norm]

        serie_norm = (serie or "").strip().upper()
        numero_norm = normalize_numero(numero or "")
        motivo_norm = (motivo or "").strip().upper()
        nota_clean = (nota or "").strip()
        obs_clean = (observaciones or "").strip()

        if not serie_norm or not numero_norm:
            raise ValueError("Se requieren 'serie' y 'numero' válidos del formulario.")
        if motivo_norm not in VALID_MOTIVOS:
            raise ValueError(f"Motivo inválido: {motivo_norm}")
        if nota_clean not in VALID_NOTAS:
            raise ValueError(f"Causal (nota) inválida: {nota_clean}")
        serie_err = validate_series_for_zona(serie_norm, zona_norm)
        if serie_err:
            raise ValueError(serie_err)

        lookup = self.client.buscar_formulario(
            zona=zona_norm,
            serie=serie_norm,
            numero=numero_norm,
            allow_expired=True,
        )
        if lookup.not_found or not lookup.found:
            raise ValueError(f"El formulario {serie_norm}{numero_norm} no se encontró en Oracle para {empresa}.")
        if lookup.already_annulled:
            raise ValueError(
                lookup.alert_message
                or f"El formulario {serie_norm}{numero_norm} ya está registrado en BD (código #{lookup.existing_codigo})."
            )

        obs_final = obs_clean
        if not obs_final:
            pdv_code_db = str(
                lookup.modal_fields.get("ubcneg_trtrio_codigo")
                or lookup.modal_fields.get("codigo_pdv")
                or lookup.modal_fields.get("id_punto")
                or ""
            ).strip()
            matched_pv, pv_fallback = self._resolve_pdv_for_direct(
                zona=zona_norm,
                pdv_code_db=pdv_code_db,
                texto_mensaje=texto_mensaje,
            )
            obs_final = format_observacion("", pv_fallback, matched_pv)

        reg_kwargs: dict[str, Any] = {
            "motivo": motivo_norm,
            "nota": nota_clean,
            "observaciones": obs_final,
            "dry_run": False,
        }
        if fecha_override is not None:
            reg_kwargs["fecha_override"] = fecha_override
        if hora_override is not None:
            reg_kwargs["hora_override"] = hora_override

        ok, codigo, payload, msg = self.client.registrar_anulacion(lookup, **reg_kwargs)
        if not ok:
            raise ValueError(msg or "No se pudo insertar la anulación en la BD externa.")

        outcome = ProcessOutcome(
            estado="ANULADO",
            zona=zona_norm,
            empresa=empresa,
            serie=serie_norm,
            numero=numero_norm,
            motivo=motivo_norm,
            nota=nota_clean,
            observaciones=obs_final,
            valor=lookup.valor,
            fecha_sorteo=lookup.fecha_sorteo,
            hora_final=lookup.hora_final,
            codigo_generado=codigo,
            detalle=msg,
            payload_simulado=payload,
        )
        outcome.reply_text = format_whatsapp_reply(outcome)
        self._save(
            outcome,
            f"direct:{uuid4().hex[:10]}",
            "INSERCION DIRECTA WEB",
            remitente,
            foto_path,
            texto_mensaje,
        )
        return outcome

    def _save(
        self,
        outcome: ProcessOutcome,
        wa_message_id: str | None,
        grupo: str,
        remitente: str,
        foto_path: Path | None,
        texto_mensaje: str,
    ) -> int:
        saved_id = self.storage.save_solicitud(
            wa_message_id=wa_message_id,
            grupo=grupo,
            zona=outcome.zona,
            remitente=remitente,
            foto_path=str(foto_path) if foto_path else "",
            texto_mensaje=texto_mensaje,
            serie=outcome.serie,
            numero=outcome.numero,
            motivo=outcome.motivo,
            nota=outcome.nota,
            observaciones=outcome.observaciones,
            valor=outcome.valor,
            estado=outcome.estado,
            codigo_generado=outcome.codigo_generado,
            detalle=outcome.detalle,
            payload=outcome.payload_simulado,
        )
        outcome.record_id = saved_id
        return saved_id

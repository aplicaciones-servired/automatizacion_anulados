"""Orquestador principal: extracción, consulta, validación, registro y respuesta."""

from __future__ import annotations

import logging
import unicodedata
from pathlib import Path

from src.core.config import Settings
from src.infrastructure.control_anulados import ControlAnuladosClient
from src.core.models import ExtractedTicket, LookupResult, ProcessOutcome, ZONA_NAMES, normalize_numero
from src.business.puntos_venta import PuntosVentaCatalog, format_observacion
from src.business.rules import validate_series_for_zona, validate_ticket_for_annulment
from src.infrastructure.storage import AuditStorage
from src.extraction.vision import extract_ticket_info, extract_tickets_batch

logger = logging.getLogger(__name__)


def format_whatsapp_reply(outcome: ProcessOutcome) -> str:
    """Construye el mensaje exacto que el bot responde citando al usuario en WhatsApp."""
    if outcome.estado in {"IGNORADO", "DUPLICADO"}:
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
    return (
        "❌ *ERROR PROCESANDO SOLICITUD*\n"
        f"• *Empresa:* {outcome.empresa}\n"
        f"• *Detalle:* {outcome.detalle}"
    )


def format_batch_whatsapp_reply(outcomes: list[ProcessOutcome]) -> str:
    """Consolida la respuesta para 1 o varios formularios en el mismo mensaje."""
    visible = [o for o in outcomes if o.estado not in {"IGNORADO", "DUPLICADO"} and o.reply_text]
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
) -> str:
    """Construye la alerta privada para el responsable cuando un formulario no se pudo anular."""
    failed = [o for o in outcomes if o.estado in {"RECHAZADO", "REVISION_MANUAL", "ERROR"}]
    if not failed:
        return ""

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
        kw in norm for kw in ("anula", "g1s", "g1m", "no imprim", "rollo", "mal impreso", "bien impreso", "remont")
    )
    if has_annul_kw:
        return False
    return "devolucion de loter" in norm or "fraccion" in norm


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

        if _is_non_annulment_text(texto_mensaje):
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
            batch = extract_tickets_batch(
                foto_path,
                texto_mensaje,
                gemini_api_key=self.settings.gemini_api_key,
                gemini_model=self.settings.gemini_model,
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
            )
            outcomes.append(outcome)

        return (outcomes, format_batch_whatsapp_reply(outcomes))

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

        if override_extraction is None and _is_non_annulment_text(texto_mensaje):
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
                extracted = extract_ticket_info(
                    foto_path,
                    texto_mensaje,
                    gemini_api_key=self.settings.gemini_api_key,
                    gemini_model=self.settings.gemini_model,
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

        serie = (extracted.serie or "").strip().upper()
        numero = normalize_numero(extracted.numero or "")

        serie_zona_err = validate_series_for_zona(serie, zona) if serie else None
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

        validation = validate_ticket_for_annulment(
            extracted,
            lookup,
            zona=zona,
            min_confidence=self.settings.min_confidence,
            require_price_match=self.settings.require_price_match,
            price_tolerance_cop=self.settings.price_tolerance_cop,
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
        obs_final = format_observacion(validation.observaciones, pv_raw, matched_pv)

        try:
            ok, codigo, payload, msg = self.client.registrar_anulacion(
                lookup,
                motivo=validation.motivo,
                nota=validation.nota,
                observaciones=obs_final,
                dry_run=self.settings.dry_run,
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
                detalle=f"Error al registrar en insert-central.php: {exc}",
            )
            outcome.reply_text = format_whatsapp_reply(outcome)
            if persist:
                self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
            return outcome

        estado = "DRY_RUN" if self.settings.dry_run else ("ANULADO" if ok else "ERROR")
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
            codigo_generado=codigo,
            detalle=msg,
            payload_simulado=payload,
        )
        outcome.reply_text = format_whatsapp_reply(outcome)
        if persist:
            self._save(outcome, wa_message_id, grupo, remitente, foto_path, texto_mensaje)
        return outcome

    def _save(
        self,
        outcome: ProcessOutcome,
        wa_message_id: str | None,
        grupo: str,
        remitente: str,
        foto_path: Path | None,
        texto_mensaje: str,
    ) -> None:
        self.storage.save_solicitud(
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

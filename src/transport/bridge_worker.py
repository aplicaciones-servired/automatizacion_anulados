"""Worker Python persistente por stdio JSON-lines para el puente whatsapp-web.js."""

from __future__ import annotations

import base64
import json
import logging
import sys
from pathlib import Path
from typing import Any

from src.core.config import Settings
from src.infrastructure.db_backend import create_backend_client
from src.business.processor import AnnulmentProcessor, format_alert_message
from src.business.puntos_venta import PuntoVenta
from src.business.rules import is_primary_alert_schedule, resolve_alert_phones
from src.extraction.vision import FALLBACK_GEMINI_MODELS, HIGH_PRECISION_ESCALATION_MODEL
from src.infrastructure.storage import AuditStorage
from src.reporting import ReportService

logger = logging.getLogger("bridge_worker")


def configure_worker_logging(logs_dir: Path) -> None:
    """Configura logging únicamente hacia stderr y bot.log, nunca hacia stdout."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(logs_dir / "bot.log", encoding="utf-8")
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    root.addHandler(stderr_handler)
    root.addHandler(file_handler)

    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _get_report_service(processor: AnnulmentProcessor) -> ReportService:
    cached = getattr(processor, "_report_service", None)
    if isinstance(cached, ReportService):
        return cached
    service = ReportService(
        storage=processor.storage,
        db_client=processor.client,
        puntos_venta=getattr(processor, "puntos_venta", None),
    )
    setattr(processor, "_report_service", service)
    return service


def _get_current_alert_settings(processor: AnnulmentProcessor) -> dict[str, Any]:
    settings = getattr(processor, "settings", None)
    raw_primary = getattr(settings, "wa_alert_phone", "")
    raw_39628 = getattr(settings, "wa_alert_phone_offhours_39628", "573166166514,573102422669")
    raw_39627 = getattr(settings, "wa_alert_phone_offhours_39627", "573188095393")
    def_primary = raw_primary if isinstance(raw_primary, str) else ""
    def_39628 = raw_39628 if isinstance(raw_39628, str) else "573166166514,573102422669"
    def_39627 = raw_39627 if isinstance(raw_39627, str) else "573188095393"

    get_phones = getattr(getattr(processor, "storage", None), "get_alert_phones", None)
    raw_phones = (
        get_phones(
            default_primary=def_primary,
            default_39628=def_39628,
            default_39627=def_39627,
        )
        if callable(get_phones)
        else None
    )
    phones = (
        raw_phones
        if isinstance(raw_phones, dict)
        else {
            "primary": def_primary,
            "offhours_39628": def_39628,
            "offhours_39627": def_39627,
        }
    )
    return {
        **phones,
        "primary_schedule_active": is_primary_alert_schedule(),
        "schedule_label": "Lunes a Sábado · 8:00 a 12:00 y 14:00 a 18:00 (hora Colombia)",
    }


def emit_json(payload: dict[str, Any]) -> None:
    """Emite una línea JSON UTF-8 hacia stdout para el proceso Node.js."""
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_command(
    cmd: dict[str, Any],
    processor: AnnulmentProcessor,
    logger_inst: logging.Logger | None = None,
) -> dict[str, Any]:
    """Ejecuta un comando JSON del puente Node.js y devuelve la respuesta serializable."""
    log = logger_inst or logger
    req_id = cmd.get("id")
    action = str(cmd.get("cmd") or "").strip()

    try:
        if action == "is_processed":
            wa_message_id = str(cmd.get("wa_message_id") or "").strip()
            processed = bool(
                wa_message_id and processor.storage.is_message_processed(wa_message_id)
            )
            return {
                "type": "is_processed",
                "id": req_id,
                "processed": processed,
            }

        if action == "process_photo":
            zona = str(cmd.get("zona") or "").strip()
            grupo = str(cmd.get("grupo") or "").strip()
            remitente = str(cmd.get("remitente") or "").strip()
            texto_mensaje = str(cmd.get("texto_mensaje") or "")
            foto_path_raw = str(cmd.get("foto_path") or "").strip()
            if not foto_path_raw:
                raise ValueError("El comando 'process_photo' requiere 'foto_path'.")

            wa_message_id_raw = cmd.get("wa_message_id")
            wa_message_id = str(wa_message_id_raw).strip() if wa_message_id_raw else None
            persist = bool(cmd.get("persist", True))
            dry_run_override = (
                bool(cmd["dry_run_override"])
                if "dry_run_override" in cmd and cmd["dry_run_override"] is not None
                else None
            )

            outcomes, reply_text = processor.process_message(
                zona=zona,
                grupo=grupo,
                remitente=remitente,
                texto_mensaje=texto_mensaje,
                foto_path=Path(foto_path_raw),
                wa_message_id=wa_message_id,
                persist=persist,
                dry_run_override=dry_run_override,
            )

            for outcome in outcomes:
                log.info(
                    "Resultado [%s] serie=%s numero=%s codigo=%s detalle=%s",
                    outcome.estado,
                    outcome.serie,
                    outcome.numero,
                    outcome.codigo_generado,
                    outcome.detalle,
                )

            alert_text = format_alert_message(
                outcomes,
                grupo=grupo,
                remitente=remitente,
                texto_mensaje=texto_mensaje,
            )
            alert_phones: list[str] = []
            alert_phone = ""
            alert_route = ""
            if alert_text:
                phones = _get_current_alert_settings(processor)
                alert_phones, alert_route = resolve_alert_phones(zona, phones)
                alert_phone = ",".join(alert_phones)

            return {
                "type": "result",
                "id": req_id,
                "reply_text": reply_text,
                "alert_text": alert_text,
                "alert_phone": alert_phone,
                "alert_phones": alert_phones,
                "alert_route": alert_route,
                "outcomes": [outcome.model_dump() for outcome in outcomes],
            }

        if action == "get_stats":
            return {
                "type": "stats",
                "id": req_id,
                "stats": processor.storage.get_stats(),
            }

        if action == "get_daily_report":
            report = processor.storage.get_daily_report(
                date_from=str(cmd.get("date_from") or ""),
                date_to=str(cmd.get("date_to") or ""),
                zona=str(cmd.get("zona") or ""),
            )
            return {
                "type": "daily_report",
                "id": req_id,
                "report": report,
            }

        if action == "list_records":
            data = processor.storage.list_solicitudes(
                estado=str(cmd.get("estado") or ""),
                zona=str(cmd.get("zona") or ""),
                search=str(cmd.get("search") or ""),
                pending_only=bool(cmd.get("pending_only", False)),
                limit=int(cmd.get("limit") or 50),
                offset=int(cmd.get("offset") or 0),
            )
            return {
                "type": "records",
                "id": req_id,
                **data,
            }

        if action == "get_record":
            raw_id = cmd.get("record_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'get_record' requiere 'record_id'.")
            record = processor.storage.get_solicitud(int(raw_id))
            return {
                "type": "record",
                "id": req_id,
                "record": record,
            }

        if action == "reprocess_record":
            raw_id = cmd.get("record_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'reprocess_record' requiere 'record_id'.")
            rec_id = int(raw_id)
            texto_override = str(cmd["texto_mensaje"]) if "texto_mensaje" in cmd and cmd["texto_mensaje"] is not None else None
            outcomes, reply_text, updated_rec = processor.reprocess_record(
                rec_id,
                texto_mensaje=texto_override,
            )
            for outcome in outcomes:
                log.info(
                    "Reproceso #%s -> [%s] serie=%s numero=%s codigo=%s detalle=%s",
                    rec_id,
                    outcome.estado,
                    outcome.serie,
                    outcome.numero,
                    outcome.codigo_generado,
                    outcome.detalle,
                )
            return {
                "type": "reprocess_result",
                "id": req_id,
                "record_id": rec_id,
                "record": updated_rec,
                "reply_text": reply_text,
                "grupo": str(updated_rec.get("grupo") or ""),
                "zona": str(updated_rec.get("zona") or ""),
                "original_wa_message_id": str(updated_rec.get("wa_message_id") or ""),
                "outcomes": [outcome.model_dump() for outcome in outcomes],
            }

        if action == "manual_annul_record":
            raw_id = cmd.get("record_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'manual_annul_record' requiere 'record_id'.")
            rec_id = int(raw_id)
            serie = str(cmd.get("serie") or "").strip()
            numero = str(cmd.get("numero") or "").strip()
            motivo = str(cmd.get("motivo") or "").strip()
            nota = str(cmd.get("nota") or "").strip()
            if not serie or not numero or not motivo or not nota:
                raise ValueError("Se requieren 'serie', 'numero', 'motivo' y 'nota' para anular manualmente.")
            raw_valor = cmd.get("valor_foto")
            valor_foto: int | None = None
            if raw_valor is not None and str(raw_valor).strip() != "":
                parsed_val = int(float(str(raw_valor).strip()))
                if parsed_val > 0:
                    valor_foto = parsed_val

            outcome, reply_text, updated_rec = processor.manual_annul_record(
                rec_id,
                serie=serie,
                numero=numero,
                motivo=motivo,
                nota=nota,
                observaciones=str(cmd.get("observaciones") or ""),
                valor_foto=valor_foto,
            )
            log.info(
                "Anulación manual #%s -> [%s] serie=%s numero=%s codigo=%s detalle=%s",
                rec_id,
                outcome.estado,
                outcome.serie,
                outcome.numero,
                outcome.codigo_generado,
                outcome.detalle,
            )
            return {
                "type": "manual_annul_result",
                "id": req_id,
                "record_id": rec_id,
                "record": updated_rec,
                "reply_text": reply_text,
                "grupo": str(updated_rec.get("grupo") or ""),
                "zona": str(updated_rec.get("zona") or ""),
                "original_wa_message_id": str(updated_rec.get("wa_message_id") or ""),
                "outcome": outcome.model_dump(),
            }

        if action == "resolve_record":
            raw_id = cmd.get("record_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'resolve_record' requiere 'record_id'.")
            rec_id = int(raw_id)
            resolved = bool(cmd.get("resolved", True))
            nota = str(cmd.get("nota") or "")
            updated_rec = processor.storage.mark_solicitud_resolved(
                rec_id,
                nota=nota,
                resolved=resolved,
                include_attempts=resolved,
            )
            return {
                "type": "record_resolved",
                "id": req_id,
                "ok": updated_rec is not None,
                "record": updated_rec,
            }

        if action == "update_record":
            raw_id = cmd.get("record_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'update_record' requiere 'record_id'.")
            rec_id = int(raw_id)
            editable_fields = (
                "zona",
                "serie",
                "numero",
                "motivo",
                "nota",
                "observaciones",
                "valor",
                "estado",
                "codigo_generado",
                "detalle",
                "texto_mensaje",
                "remitente",
            )
            kwargs: dict[str, Any] = {
                field: cmd[field] for field in editable_fields if field in cmd
            }
            kwargs["sync_db"] = bool(cmd.get("sync_db", False))
            updated_rec, db_synced, db_message = processor.update_record(rec_id, **kwargs)
            log.info(
                "Registro #%s editado desde panel web (estado=%s, serie=%s%s, db_synced=%s)",
                rec_id,
                updated_rec.get("estado"),
                updated_rec.get("serie") or "",
                updated_rec.get("numero") or "",
                db_synced,
            )
            return {
                "type": "record_updated",
                "id": req_id,
                "ok": True,
                "record": updated_rec,
                "db_synced": db_synced,
                "db_message": db_message,
            }

        if action == "list_catalog":
            zona_filter = str(cmd.get("zona") or "").strip()
            search_filter = str(cmd.get("search") or "").strip().lower()
            limit = max(1, min(int(cmd.get("limit") or 200), 1000))
            items = list(getattr(getattr(processor, "puntos_venta", None), "items", []) or [])
            matched = []
            for pv in items:
                if zona_filter and pv.zona != zona_filter:
                    continue
                if search_filter:
                    haystack = f"{pv.codigo_pdv} {pv.nombre_pdv} {pv.subzona} {pv.direccion}".lower()
                    if search_filter not in haystack:
                        continue
                matched.append(
                    {
                        "zona": pv.zona,
                        "codigo_pdv": pv.codigo_pdv,
                        "nombre_pdv": pv.nombre_pdv,
                        "subzona": pv.subzona,
                        "direccion": pv.direccion,
                    }
                )
            return {
                "type": "catalog",
                "id": req_id,
                "total": len(matched),
                "items": matched[:limit],
            }

        if action == "list_learning":
            return {
                "type": "learning",
                "id": req_id,
                "summary": processor.storage.get_learning_summary(),
                "items": processor.storage.list_learning(
                    tipo=str(cmd.get("tipo") or ""),
                    zona=str(cmd.get("zona") or ""),
                    limit=int(cmd.get("limit") or 200),
                ),
            }

        if action == "add_learning":
            raw_sol_id = cmd.get("solicitud_id")
            sol_id = int(raw_sol_id) if raw_sol_id is not None and str(raw_sol_id).strip() != "" else None
            item = processor.storage.upsert_learning(
                tipo=str(cmd.get("tipo") or ""),
                origen=str(cmd.get("origen") or "manual"),
                zona=str(cmd.get("zona") or ""),
                patron=str(cmd.get("patron") or ""),
                valor_objetivo=str(cmd.get("valor_objetivo") or ""),
                etiqueta=str(cmd.get("etiqueta") or ""),
                solicitud_id=sol_id,
            )
            log.info(
                "Regla de aprendizaje guardada [%s/%s] patron='%s' -> '%s'",
                item["tipo"],
                item["origen"],
                item["patron"],
                item["valor_objetivo"],
            )
            return {
                "type": "learning_saved",
                "id": req_id,
                "item": item,
            }

        if action == "toggle_learning":
            raw_id = cmd.get("rule_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'toggle_learning' requiere 'rule_id'.")
            ok = processor.storage.toggle_learning(int(raw_id), bool(cmd.get("activo", True)))
            return {
                "type": "learning_toggled",
                "id": req_id,
                "ok": ok,
            }

        if action == "delete_learning":
            raw_id = cmd.get("rule_id")
            if raw_id is None or str(raw_id).strip() == "":
                raise ValueError("El comando 'delete_learning' requiere 'rule_id'.")
            ok = processor.storage.delete_learning(int(raw_id))
            return {
                "type": "learning_deleted",
                "id": req_id,
                "ok": ok,
            }

        if action == "get_alert_settings":
            return {
                "type": "alert_settings",
                "id": req_id,
                "settings": _get_current_alert_settings(processor),
            }

        if action == "save_alert_settings":
            saved = processor.storage.save_alert_phones(
                primary=str(cmd.get("primary") or ""),
                offhours_39628=str(cmd.get("offhours_39628") or ""),
                offhours_39627=str(cmd.get("offhours_39627") or ""),
            )
            log.info(
                "Números de alerta actualizados: principal=%s | Jamundi(39628)=%s | Yumbo(39627)=%s",
                saved["primary"] or "<vacío>",
                saved["offhours_39628"] or "<vacío>",
                saved["offhours_39627"] or "<vacío>",
            )
            return {
                "type": "alert_settings_saved",
                "id": req_id,
                "settings": _get_current_alert_settings(processor),
            }

        if action == "get_bot_settings":
            return {
                "type": "bot_settings",
                "id": req_id,
                "config": build_ready_config(processor.settings),
            }

        if action == "save_bot_settings":
            updates = cmd.get("settings")
            if not isinstance(updates, dict):
                updates = {}
            new_settings = processor.storage.save_bot_settings(updates, processor.settings)
            processor.settings = new_settings
            if hasattr(processor.client, "bot_user_label"):
                processor.client.bot_user_label = new_settings.bot_db_user_label
            log.info(
                "Configuración del bot actualizada desde panel web: dry_run=%s, modelo=%s, anulado_mark=%s, followup=%ss",
                new_settings.dry_run,
                new_settings.gemini_model,
                new_settings.require_anulado_mark,
                new_settings.wa_followup_text_seconds,
            )
            return {
                "type": "bot_settings_saved",
                "id": req_id,
                "config": build_ready_config(new_settings),
            }

        if action == "upsert_catalog_pdv":
            catalog = getattr(processor, "puntos_venta", None)
            if catalog is None:
                raise RuntimeError("Catálogo de puntos de venta no disponible.")
            pv = PuntoVenta(
                zona=str(cmd.get("zona") or "").strip(),
                codigo_pdv=str(cmd.get("codigo_pdv") or "").strip(),
                nombre_pdv=str(cmd.get("nombre_pdv") or "").strip(),
                subzona=str(cmd.get("subzona") or "").strip(),
                direccion=str(cmd.get("direccion") or "").strip(),
            )
            saved_pv = catalog.upsert_item(pv, csv_path=processor.settings.puntos_venta_path)
            log.info("PDV guardado en catálogo [%s] %s - %s", saved_pv.zona, saved_pv.codigo_pdv, saved_pv.nombre_pdv)
            return {
                "type": "catalog_saved",
                "id": req_id,
                "item": {
                    "zona": saved_pv.zona,
                    "codigo_pdv": saved_pv.codigo_pdv,
                    "nombre_pdv": saved_pv.nombre_pdv,
                    "subzona": saved_pv.subzona,
                    "direccion": saved_pv.direccion,
                },
            }

        if action == "delete_catalog_pdv":
            catalog = getattr(processor, "puntos_venta", None)
            if catalog is None:
                raise RuntimeError("Catálogo de puntos de venta no disponible.")
            zona = str(cmd.get("zona") or "").strip()
            codigo_pdv = str(cmd.get("codigo_pdv") or "").strip()
            if not zona or not codigo_pdv:
                raise ValueError("Se requieren 'zona' y 'codigo_pdv' para eliminar un punto de venta.")
            ok = catalog.delete_item(zona, codigo_pdv, csv_path=processor.settings.puntos_venta_path)
            if ok:
                log.info("PDV eliminado del catálogo [%s] %s", zona, codigo_pdv)
            return {
                "type": "catalog_deleted",
                "id": req_id,
                "ok": ok,
            }

        if action == "direct_analyze_photo":
            zona = str(cmd.get("zona") or "").strip()
            foto_path_str = str(cmd.get("foto_path") or "").strip()
            if not zona or not foto_path_str:
                raise ValueError("Se requieren 'zona' y 'foto_path' para analizar la foto.")
            data = processor.analyze_photo_for_direct_insert(
                zona=zona,
                foto_path=Path(foto_path_str),
                texto_mensaje=str(cmd.get("texto_mensaje") or ""),
            )
            return {
                "type": "direct_analyzed",
                "id": req_id,
                **data,
            }

        if action == "direct_lookup":
            zona = str(cmd.get("zona") or "").strip()
            serie = str(cmd.get("serie") or "").strip()
            numero = str(cmd.get("numero") or "").strip()
            data = processor.lookup_for_direct_insert(zona=zona, serie=serie, numero=numero)
            return {
                "type": "direct_lookup_result",
                "id": req_id,
                **data,
            }

        if action == "direct_insert":
            zona = str(cmd.get("zona") or "").strip()
            serie = str(cmd.get("serie") or "").strip()
            numero = str(cmd.get("numero") or "").strip()
            motivo = str(cmd.get("motivo") or "").strip()
            nota = str(cmd.get("nota") or "").strip()
            foto_raw = str(cmd.get("foto_path") or "").strip()
            outcome = processor.direct_insert_annulment(
                zona=zona,
                serie=serie,
                numero=numero,
                motivo=motivo,
                nota=nota,
                observaciones=str(cmd.get("observaciones") or ""),
                texto_mensaje=str(cmd.get("texto_mensaje") or ""),
                foto_path=Path(foto_raw) if foto_raw else None,
                remitente=str(cmd.get("remitente") or "Panel Web (Directo)"),
                fecha_insercion=str(cmd.get("fecha_insercion") or ""),
                hora_insercion=str(cmd.get("hora_insercion") or ""),
            )
            log.info(
                "Inserción directa BD #%s -> [%s] serie=%s%s codigo=%s detalle=%s",
                outcome.record_id,
                outcome.estado,
                outcome.serie,
                outcome.numero,
                outcome.codigo_generado,
                outcome.detalle,
            )
            return {
                "type": "direct_inserted",
                "id": req_id,
                "ok": True,
                "outcome": outcome.model_dump(),
            }

        if action == "get_report_metadata":
            service = _get_report_service(processor)
            return {
                "type": "report_metadata",
                "id": req_id,
                "metadata": service.get_metadata(),
            }

        if action == "run_custom_report":
            service = _get_report_service(processor)
            query = cmd.get("query") if isinstance(cmd.get("query"), dict) else {}
            result = service.generate(query)
            return {
                "type": "custom_report",
                "id": req_id,
                "report": result.to_dict(),
            }

        if action == "export_custom_report":
            service = _get_report_service(processor)
            query = cmd.get("query") if isinstance(cmd.get("query"), dict) else {}
            fmt = str(cmd.get("format") or "csv").strip().lower()
            content, content_type, filename = service.export(query, fmt)
            return {
                "type": "custom_report_export",
                "id": req_id,
                "filename": filename,
                "content_type": content_type,
                "data_base64": base64.b64encode(content).decode("ascii"),
            }

        return {
            "type": "error",
            "id": req_id,
            "error": f"Comando desconocido: {action or '<vacío>'}",
        }
    except Exception as exc:
        log.exception("Error ejecutando comando '%s' (id=%s): %s", action, req_id, exc)
        return {
            "type": "error",
            "id": req_id,
            "error": str(exc),
        }


def _mask_secret_hint(secret: str) -> str:
    clean = str(secret or "").strip()
    if not clean:
        return ""
    if len(clean) >= 6:
        return f"***{clean[-4:]}"
    return "***"


def build_ready_config(settings: Settings) -> dict[str, Any]:
    """Construye la configuración saneada enviada a Node.js (sin credenciales de BD ni API)."""
    wa_groups = settings.wa_groups or {}
    wa_group_servired = next((name for name, z in wa_groups.items() if str(z) == "39628"), "")
    wa_group_multired = next((name for name, z in wa_groups.items() if str(z) == "39627"), "")
    gemini_models = list(FALLBACK_GEMINI_MODELS)
    if HIGH_PRECISION_ESCALATION_MODEL not in gemini_models:
        gemini_models.append(HIGH_PRECISION_ESCALATION_MODEL)
    if settings.gemini_model and settings.gemini_model not in gemini_models:
        gemini_models.insert(0, settings.gemini_model)

    return {
        "backend_mode": settings.backend_mode,
        "bot_db_user_label": settings.bot_db_user_label,
        "dry_run": settings.dry_run,
        "gemini_model": settings.gemini_model,
        "gemini_api_key_configured": bool(settings.gemini_api_key),
        "gemini_api_key_hint": _mask_secret_hint(settings.gemini_api_key),
        "available_gemini_models": gemini_models,
        "wa_groups": wa_groups,
        "wa_group_servired": wa_group_servired,
        "wa_group_multired": wa_group_multired,
        "wa_process_own_photos": settings.wa_process_own_photos,
        "wa_reply_in_dry_run": settings.wa_reply_in_dry_run,
        "wa_alert_phone": settings.wa_alert_phone,
        "wa_alert_phone_offhours_39628": settings.wa_alert_phone_offhours_39628,
        "wa_alert_phone_offhours_39627": settings.wa_alert_phone_offhours_39627,
        "wa_process_last_on_start": settings.wa_process_last_on_start,
        "wa_followup_text_seconds": settings.wa_followup_text_seconds,
        "min_confidence": settings.min_confidence,
        "require_price_match": settings.require_price_match,
        "price_tolerance_cop": settings.price_tolerance_cop,
        "require_anulado_mark": settings.require_anulado_mark,
        "dashboard_host": settings.dashboard_host,
        "dashboard_port": settings.dashboard_port,
        "dashboard_password": settings.dashboard_password,
        "fotos_dir": str(settings.fotos_dir),
        "wwebjs_auth_dir": str(settings.data_dir / "wwebjs_auth"),
    }


def main() -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", write_through=True)

    settings = Settings.load()
    settings.ensure_dirs()
    configure_worker_logging(settings.logs_dir)

    storage = AuditStorage(settings.db_path)
    settings = storage.apply_settings_overrides(settings)

    logger.info("Backend de consultas/registro: %s", "BD directa Oracle+MySQL" if settings.backend_mode == "db" else "Control de Anulados Web")
    client = create_backend_client(settings)
    client.login()

    processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

    emit_json({"type": "ready", "config": build_ready_config(settings)})
    logger.info("bridge_worker listo esperando comandos por stdin.")

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
            if not isinstance(cmd, dict):
                raise ValueError("Cada línea debe ser un objeto JSON.")
        except Exception as exc:
            logger.error("Línea JSON inválida en stdin: %s", exc)
            emit_json({"type": "error", "id": None, "error": f"JSON inválido: {exc}"})
            continue

        response = handle_command(cmd, processor, logger)
        emit_json(response)

    logger.info("bridge_worker finalizado por EOF en stdin.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

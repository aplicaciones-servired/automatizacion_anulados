"""Pruebas unitarias para parser HTML, reglas de negocio y persistencia SQLite."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from src.core.config import Settings, normalize_wa_phone
from src.infrastructure.control_anulados import ControlAnuladosClient, parse_insert_result, parse_listar_codigo, parse_search_response
from src.infrastructure.db_backend import DirectAnuladosDBClient
from src.core.models import ExtractedBatch, ExtractedTicket, LookupResult, ProcessOutcome
from src.business.processor import AnnulmentProcessor, format_alert_message, format_whatsapp_reply
from src.business.puntos_venta import PuntosVentaCatalog, format_observacion
from src.business.rules import validate_ticket_for_annulment
from src.infrastructure.storage import AuditStorage
from src.extraction.vision import (
    FALLBACK_GEMINI_MODELS,
    extract_with_gemini,
    infer_motivo_nota_from_text,
    reset_gemini_model_cooldowns,
)


def _load_isolated_settings(base_dir: Path) -> Settings:
    with patch.dict(os.environ, {}, clear=True):
        return Settings.load(base_dir)


SAMPLE_OPEN_SEARCH_HTML = """
<div class="ca-card">
  <div class="ca-card__head"><h2>Formulario encontrado</h2></div>
  <div class="ca-table-wrap">
    <table id="example" class="ca-table">
      <tbody>
        <tr>
          <td>30/11/2026</td>
          <td>10:15:00</td>
          <td>G1M0005454999</td>
          <td>MYS0027079999</td>
          <td>ASTLU</td>
          <td>30/11/2026</td>
          <td>22:00:00</td>
          <td>8000</td>
          <td>600</td>
          <td>1243138673</td>
          <td>MARY LUZ ARIAS SANDOVAL</td>
          <td>10:15:05</td>
          <td>
            <a href="#" class="btn btn-primary" data-toggle="modal" data-target="#editUsu"
               data-codigo_loteria="99"
               data-dia_cierre="1"
               data-codigo_tipojuego="2"
               data-product_codigo="55"
               data-es_exento_minimo="0"
               data-firma_reglas="abc123firma"
               data-fecha="30/11/2026"
               data-hora="10:15:00"
               data-zona="39627"
               data-serie="G1M0005454999"
               data-consecutivo="MYS0027079999"
               data-loteria="ASTLU"
               data-nombre_loteria="ASTRO LUNA"
               data-fecha_sorteo="30/11/2026"
               data-hora_final="22:00:00"
               data-valor="8000"
               data-utilidad_c="600"
               data-documento_c="1243138673"
               data-nombre_c="MARY LUZ ARIAS SANDOVAL"
               data-hora_consulta="10:15:05"
               data-login="CP1085320659"
               data-estado="PENDIENTE"
               data-creador_r="ANTONY HUBEIMAR CHAVEZ LOPEZ"
               data-estado_entrega="P">Registrar</a>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</div>
<form action="insert-central.php" method="POST">
  <input type="hidden" name="firma_reglas">
  <input type="text" name="estado" value="PENDIENTE">
  <input type="text" name="estado_entrega" value="P">
</form>
"""

SAMPLE_CLOSED_HTML = """
<div class="ca-card">
  <div class="ca-alert ca-alert-danger" role="alert">
    <span>NO ES POSIBLE REALIZAR LA ANULACIÓN. La fecha y hora límite de cierre de esta lotería fue el lunes 30/11/2026 a las 10:45 a. m..</span>
  </div>
  <table id="example">
    <tbody>
      <tr>
        <td>30/11/2026</td><td>11:09:22</td><td>G1M0005454690</td><td>MYS0027071362</td>
        <td>DORMA</td><td>30/11/2026</td><td>10:45:00</td><td>2380</td><td>160</td>
        <td>1243138673</td><td>MARY LUZ ARIAS SANDOVAL</td><td>11:09:22</td>
        <td><span class="ca-badge ca-badge--off">CERRADA</span></td>
      </tr>
    </tbody>
  </table>
</div>
"""

SAMPLE_ANNULLED_HTML = """
<div class="ca-alert ca-alert-info">
  <span>Este formulario (G1S0004995795) ya se encuentra registrado como anulado con codigo #27947 (MAL IMPRESO · Estado: PENDIENTE).</span>
</div>
<div class="ca-card">
  <table id="example">
    <tbody>
      <tr>
        <td>30/11/2026</td><td>11:09:22</td><td>G1S0004995795</td><td>G1S0004995795</td>
        <td>BALOT</td><td>30/11/2026</td><td>23:00:00</td><td>9000</td><td>0</td>
        <td>1006689840</td><td>LUZ MERY GARZON SANCHEZ</td><td>11:09:22</td>
        <td><span class="ca-badge ca-badge--warn">YA REGISTRADO</span></td>
      </tr>
    </tbody>
  </table>
</div>
"""

SAMPLE_INSERT_SUCCESS_HTML = """
<div class="ca-resultado-wrap">
  <div class="ca-card ca-resultado ca-resultado--exito">
    <h2 class="ca-resultado__titulo">Anulacion registrada · Serie G1M0005115687</h2>
    <p class="ca-resultado__subtitulo">Formulario enviado correctamente a MULTIRED (Yumbo).</p>
  </div>
</div>
"""

SAMPLE_INSERT_ERROR_HTML = """
<div class="ca-resultado-wrap">
  <div class="ca-card ca-resultado ca-resultado--error">
    <h2 class="ca-resultado__titulo">Cierre de loteria superado</h2>
    <p class="ca-resultado__subtitulo">NO ES POSIBLE REALIZAR LA ANULACIÓN.</p>
  </div>
</div>
"""

SAMPLE_NOT_FOUND_HTML = """
<div class="ca-card">
  <div class="ca-empty"><p>Sin resultados para la serie y numero indicados.</p></div>
</div>
"""

SAMPLE_LISTAR_HTML = """
<table id="tabla" class="ca-table">
  <tbody>
    <tr>
      <td>27947</td><td>30/11/2026</td><td>10:20:39</td><td>G1S0004995795</td><td>G1S0004995795</td>
    </tr>
  </tbody>
</table>
"""


def _open_lookup(valor: float = 8000.0, exento: str = "0") -> LookupResult:
    return LookupResult(
        found=True,
        can_annul=True,
        zona="39627",
        serie="G1M",
        numero="0005454999",
        fecha="30/11/2026",
        hora="10:15:00",
        serie_completa="G1M0005454999",
        consecutivo="MYS0027079999",
        loteria="ASTLU",
        fecha_sorteo="30/11/2026",
        hora_final="22:00:00",
        valor=valor,
        utilidad=600.0,
        documento="1243138673",
        vendedor="MARY LUZ ARIAS SANDOVAL",
        hora_consulta="10:15:05",
        modal_fields={
            "es_exento_minimo": exento,
            "firma_reglas": "abc123firma",
            "zona": "39627",
            "serie": "G1M0005454999",
            "estado_entrega": "P",
        },
    )


class ParserTests(unittest.TestCase):
    def test_parse_open_search_and_payload(self) -> None:
        res = parse_search_response(SAMPLE_OPEN_SEARCH_HTML, zona="39627", serie="G1M", numero="0005454999")
        self.assertTrue(res.found)
        self.assertTrue(res.can_annul)
        self.assertFalse(res.closed)
        self.assertFalse(res.already_annulled)
        self.assertEqual(res.valor, 8000.0)
        self.assertEqual(res.modal_fields["firma_reglas"], "abc123firma")

        payload = ControlAnuladosClient.build_insert_payload(
            res, motivo="NO IMPRESO", nota="No imprimio la serie", observaciones="NO SALIO"
        )
        self.assertEqual(payload["estado_entrega"], "N")
        self.assertEqual(payload["motivo"], "NO IMPRESO")

    def test_parse_closed_annulled_notfound_and_listar(self) -> None:
        closed = parse_search_response(SAMPLE_CLOSED_HTML, "39627", "G1M", "0005454690")
        self.assertTrue(closed.found)
        self.assertTrue(closed.closed)
        self.assertFalse(closed.can_annul)

        annulled = parse_search_response(SAMPLE_ANNULLED_HTML, "39628", "G1S", "0004995795")
        self.assertTrue(annulled.found)
        self.assertTrue(annulled.already_annulled)
        self.assertFalse(annulled.can_annul)
        self.assertEqual(annulled.existing_codigo, "27947")

        nf = parse_search_response(SAMPLE_NOT_FOUND_HTML, "39628", "G1S", "0000000001")
        self.assertFalse(nf.found)
        self.assertTrue(nf.not_found)

        codigo = parse_listar_codigo(SAMPLE_LISTAR_HTML, "G1S0004995795")
        self.assertEqual(codigo, "27947")

        ok_flag, title, sub = parse_insert_result(SAMPLE_INSERT_SUCCESS_HTML)
        self.assertTrue(ok_flag)
        self.assertIn("G1M0005115687", title)
        self.assertIn("MULTIRED", sub)

        err_flag, err_title, err_sub = parse_insert_result(SAMPLE_INSERT_ERROR_HTML)
        self.assertFalse(err_flag)
        self.assertIn("Cierre", err_title)
        self.assertIn("NO ES POSIBLE", err_sub)


class RulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.before_close = datetime(2026, 11, 30, 12, 0, 0)

    def test_bien_impreso_requires_6000_unless_exempt(self) -> None:
        extracted_low = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005454999",
            motivo="BIEN IMPRESO",
            nota="Error en la loteria",
            valor_foto=2400,
            confianza=0.95,
        )
        res_low = validate_ticket_for_annulment(extracted_low, _open_lookup(valor=2400.0, exento="0"), now=self.before_close)
        self.assertFalse(res_low.ok)
        self.assertEqual(res_low.status_on_fail, "RECHAZADO")
        self.assertIn("6.000", res_low.reason)

        extracted_ok = extracted_low.model_copy(update={"valor_foto": 6000})
        res_ok = validate_ticket_for_annulment(extracted_ok, _open_lookup(valor=6000.0, exento="0"), now=self.before_close)
        self.assertTrue(res_ok.ok)

        res_exempt = validate_ticket_for_annulment(
            extracted_low,
            _open_lookup(valor=2400.0, exento="1"),
            now=datetime(2026, 11, 29, 12, 0, 0),
        )
        self.assertTrue(res_exempt.ok)

    def test_strict_price_validation_and_tolerance(self) -> None:
        extracted = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005454999",
            motivo="MAL IMPRESO",
            nota="Impresion incompleta (termino de rollo)",
            valor_foto=2380,
            cedula_foto="1243138673",
            confianza=0.92,
        )
        res_exact = validate_ticket_for_annulment(extracted, _open_lookup(valor=2380.0), now=self.before_close)
        self.assertTrue(res_exact.ok)

        extracted_diff = extracted.model_copy(update={"valor_foto": 2400})
        res_strict = validate_ticket_for_annulment(extracted_diff, _open_lookup(valor=2380.0), now=self.before_close)
        self.assertFalse(res_strict.ok)
        self.assertEqual(res_strict.status_on_fail, "REVISION_MANUAL")
        self.assertIn("$2.400", res_strict.reason)
        self.assertIn("no coincide. Por favor verifique y vuelva a enviarlo.", res_strict.reason)
        self.assertNotIn("2.380", res_strict.reason)

        res_tol = validate_ticket_for_annulment(
            extracted_diff,
            _open_lookup(valor=2380.0),
            price_tolerance_cop=20.0,
            now=self.before_close,
        )
        self.assertTrue(res_tol.ok)

        extracted_missing = extracted.model_copy(update={"valor_foto": None})
        res_missing = validate_ticket_for_annulment(
            extracted_missing,
            _open_lookup(valor=2380.0),
            require_price_match=True,
            now=self.before_close,
        )
        self.assertFalse(res_missing.ok)
        self.assertEqual(res_missing.status_on_fail, "REVISION_MANUAL")
        self.assertNotIn("2.380", res_missing.reason)

    def test_series_must_match_zone_and_full_series(self) -> None:
        extracted_g1s = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1S",
            numero="0005454999",
            motivo="MAL IMPRESO",
            nota="Impresion incompleta (termino de rollo)",
            valor_foto=8000,
            confianza=0.95,
        )
        res_wrong_zone = validate_ticket_for_annulment(
            extracted_g1s,
            _open_lookup(valor=8000.0),
            zona="39627",
            now=self.before_close,
        )
        self.assertFalse(res_wrong_zone.ok)
        self.assertEqual(res_wrong_zone.status_on_fail, "RECHAZADO")
        self.assertIn("SERVIRED", res_wrong_zone.reason)

        extracted_g1m = extracted_g1s.model_copy(update={"serie": "G1M"})
        bad_lookup = _open_lookup(valor=8000.0).model_copy(update={"serie_completa": "G1M0005454000"})
        res_series_mismatch = validate_ticket_for_annulment(
            extracted_g1m,
            bad_lookup,
            zona="39627",
            now=self.before_close,
        )
        self.assertFalse(res_series_mismatch.ok)
        self.assertEqual(res_series_mismatch.status_on_fail, "REVISION_MANUAL")

    def test_promocional_only_for_exempt(self) -> None:
        extracted = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005454999",
            motivo="PROMOCIONAL",
            nota="Otros",
            valor_foto=2000,
            confianza=0.95,
        )
        res_no = validate_ticket_for_annulment(extracted, _open_lookup(valor=2000.0, exento="0"), now=self.before_close)
        self.assertFalse(res_no.ok)
        self.assertEqual(res_no.status_on_fail, "RECHAZADO")

        res_yes = validate_ticket_for_annulment(
            extracted,
            _open_lookup(valor=2000.0, exento="1"),
            now=datetime(2026, 11, 29, 12, 0, 0),
        )
        self.assertTrue(res_yes.ok)

    def test_cedula_mismatch_does_not_block_annulment(self) -> None:
        extracted = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005454999",
            motivo="MAL IMPRESO",
            nota="Impresion incompleta (termino de rollo)",
            valor_foto=2380,
            cedula_foto="9999999999",
            confianza=0.92,
        )
        res = validate_ticket_for_annulment(extracted, _open_lookup(valor=2380.0), now=self.before_close)
        self.assertTrue(res.ok)

    def test_expired_cutoff_rejected(self) -> None:
        extracted = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005454999",
            motivo="MAL IMPRESO",
            nota="Impresion incompleta (termino de rollo)",
            valor_foto=2380,
            confianza=0.95,
        )
        after_close = datetime(2026, 11, 30, 22, 5, 0)
        res = validate_ticket_for_annulment(extracted, _open_lookup(valor=2380.0), now=after_close)
        self.assertFalse(res.ok)
        self.assertEqual(res.status_on_fail, "RECHAZADO")

    def test_missing_anulado_mark_rejected_for_all_motivos_including_no_impreso(self) -> None:
        for motivo, nota in (
            ("MAL IMPRESO", "Impresion incompleta (termino de rollo)"),
            ("NO IMPRESO", "No imprimio la serie"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        ):
            unmarked = ExtractedTicket(
                tiene_marca_anulado=False,
                serie="G1M",
                numero="0005454999",
                motivo=motivo,
                nota=nota,
                valor_foto=2380,
                confianza=0.95,
            )
            res = validate_ticket_for_annulment(
                unmarked,
                _open_lookup(valor=2380.0),
                zona="39627",
                now=self.before_close,
            )
            self.assertFalse(res.ok)
            self.assertEqual(res.status_on_fail, "RECHAZADO")
            self.assertIn("ANULADO", res.reason)

            res_bypass = validate_ticket_for_annulment(
                unmarked,
                _open_lookup(valor=2380.0),
                zona="39627",
                require_anulado_mark=False,
                now=self.before_close,
            )
            self.assertTrue(res_bypass.ok)

    def test_not_found_rejection_asks_to_rectify_series_or_send_clear_photo(self) -> None:
        ticket = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005609371",
            motivo="MAL IMPRESO",
            nota="Impresion incompleta (termino de rollo)",
            valor_foto=4000,
            confianza=0.95,
        )
        not_found_lookup = LookupResult(
            found=False,
            not_found=True,
            zona="39627",
            serie="G1M",
            numero="0005609371",
        )
        res = validate_ticket_for_annulment(
            ticket,
            not_found_lookup,
            zona="39627",
            now=self.before_close,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.status_on_fail, "RECHAZADO")
        self.assertIn("G1M0005609371", res.reason)
        self.assertIn("rectifique la serie", res.reason)
        self.assertIn("foto donde se vea la información clara", res.reason)


class StorageAndHeuristicsTests(unittest.TestCase):
    def test_storage_deduplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = AuditStorage(Path(tmp) / "test.db")
            db.save_solicitud(
                wa_message_id="msg-1",
                grupo="ANULADOS MULTIRED",
                zona="39627",
                remitente="Ana",
                foto_path="",
                texto_mensaje="se acabo el rollo",
                serie="G1M",
                numero="0005454690",
                motivo="MAL IMPRESO",
                nota="Impresion incompleta (termino de rollo)",
                observaciones="SE ACABO EL ROLLO",
                valor=2380.0,
                estado="DRY_RUN",
                codigo_generado=None,
                detalle="ok",
            )
            self.assertTrue(db.is_message_processed("msg-1"))
            self.assertIsNone(db.get_annulled_code("39627", "G1M", "0005454690"))

            db.save_solicitud(
                wa_message_id="msg-2",
                grupo="ANULADOS MULTIRED",
                zona="39627",
                remitente="Ana",
                foto_path="",
                texto_mensaje="se acabo el rollo",
                serie="G1M",
                numero="0005454690",
                motivo="MAL IMPRESO",
                nota="Impresion incompleta (termino de rollo)",
                observaciones="SE ACABO EL ROLLO",
                valor=2380.0,
                estado="ANULADO",
                codigo_generado="31700",
                detalle="ok",
            )
            self.assertEqual(db.get_annulled_code("39627", "G1M", "0005454690"), "31700")

    def test_heuristics(self) -> None:
        self.assertEqual(
            infer_motivo_nota_from_text("Se acabo el rollo"),
            ("MAL IMPRESO", "Impresion incompleta (termino de rollo)"),
        )
        self.assertEqual(
            infer_motivo_nota_from_text("Bien impreso pero se equivocaron de loteria"),
            ("BIEN IMPRESO", "Error en la loteria"),
        )
        self.assertEqual(
            infer_motivo_nota_from_text("Anular error rollo"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        )
        self.assertEqual(
            infer_motivo_nota_from_text("Imprimio en papeleria blanca"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        )


class VisionFailoverTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_gemini_model_cooldowns()

    def tearDown(self) -> None:
        reset_gemini_model_cooldowns()

    @staticmethod
    def _valid_gemini_response() -> MagicMock:
        resp_200 = MagicMock(status_code=200)
        resp_200.json.return_value = {
            "output_text": json.dumps(
                {
                    "es_anulacion": True,
                    "explicacion": "Leido correctamente",
                    "formularios": [
                        {
                            "serie": "G1M",
                            "numero": "0005454690",
                            "motivo": "MAL IMPRESO",
                            "nota": "Impresion incompleta (termino de rollo)",
                            "observaciones": "SE ACABO EL ROLLO",
                            "valor_foto": 2400,
                            "cedula_foto": "1243138673",
                            "loteria_foto": "DORMA",
                            "confianza": 0.96,
                            "tiene_marca_anulado": True,
                        }
                    ],
                }
            )
        }
        return resp_200

    def test_fallback_models_only_include_free_tier_models(self) -> None:
        self.assertNotIn("gemini-4-argon", FALLBACK_GEMINI_MODELS)
        self.assertIn("gemini-3.8-flash", FALLBACK_GEMINI_MODELS)
        self.assertIn("gemini-3.6-flash", FALLBACK_GEMINI_MODELS)

    def test_gemini_503_fails_over_to_backup_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.jpg"
            Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path)

            resp_503 = MagicMock(status_code=503, text='{"error":{"code":"service_unavailable"}}')
            resp_200 = self._valid_gemini_response()

            with patch("src.extraction.vision.time.sleep") as mock_sleep, patch(
                "src.extraction.vision.requests.post", side_effect=[resp_503, resp_503, resp_200]
            ) as mock_post:
                extracted = extract_with_gemini(img_path, "se acabo el rollo", api_key="test-key", model="gemini-4-hydrogen")

            self.assertEqual(extracted.motor, "gemini:gemini-3.5-flash-lite")
            self.assertEqual(extracted.serie, "G1M")
            self.assertEqual(extracted.numero, "0005454690")
            self.assertEqual(mock_post.call_count, 3)
            self.assertEqual(mock_sleep.call_count, 1)

    def test_gemini_429_daily_quota_skips_retry_sets_cooldown_and_fails_over(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.jpg"
            Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path)

            resp_429 = MagicMock(
                status_code=429,
                text='{"error":{"message":"Rate limit exceeded for model gemini-3.5-flash-lite (limit: 0 requests per day on Free Tier)"}}',
            )
            resp_200 = self._valid_gemini_response()

            with patch("src.extraction.vision.time.sleep") as mock_sleep, patch(
                "src.extraction.vision.requests.post", side_effect=[resp_429, resp_200]
            ) as mock_post:
                extracted = extract_with_gemini(img_path, "se acabo el rollo", api_key="test-key", model="gemini-3.5-flash-lite")

            self.assertEqual(mock_sleep.call_count, 0)
            self.assertEqual(mock_post.call_count, 2)
            self.assertEqual(extracted.motor, "gemini:gemini-4-hydrogen")

            # En una llamada inmediata posterior, gemini-3.5-flash-lite debe omitirse por cooldown
            with patch("src.extraction.vision.requests.post", return_value=self._valid_gemini_response()) as mock_post_2:
                extracted_2 = extract_with_gemini(img_path, "se acabo el rollo", api_key="test-key", model="gemini-3.5-flash-lite")

            self.assertEqual(mock_post_2.call_count, 1)
            sent_payload = mock_post_2.call_args.kwargs["json"]
            self.assertEqual(sent_payload["model"], "gemini-4-hydrogen")
            self.assertEqual(extracted_2.motor, "gemini:gemini-4-hydrogen")

    def test_gemini_all_models_fail_reports_every_model_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "sample.jpg"
            Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path)

            models_order = (
                "gemini-3.5-flash-lite",
                "gemini-4-hydrogen",
                "gemini-3.8-flash",
                "gemini-3.6-flash",
                "gemini-3.1-flash-lite",
            )
            responses = [
                MagicMock(
                    status_code=429,
                    text=json.dumps({"error": {"message": f"Quota exhausted per day for {m}"}}),
                )
                for m in models_order
            ]

            with patch("src.extraction.vision.time.sleep") as mock_sleep, patch(
                "src.extraction.vision.requests.post", side_effect=responses
            ) as mock_post:
                with self.assertRaises(RuntimeError) as ctx:
                    extract_with_gemini(img_path, "se acabo el rollo", api_key="test-key", model="gemini-3.5-flash-lite")

            self.assertEqual(mock_sleep.call_count, 0)
            self.assertEqual(mock_post.call_count, len(models_order))
            err_msg = str(ctx.exception)
            for m in models_order:
                self.assertIn(m, err_msg)

    def test_second_pass_visual_check_confirms_cursive_anulado_mark_and_skips_when_already_marked(self) -> None:
        from src.extraction.vision import extract_batch_with_gemini

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "cursive.jpg"
            Image.new("RGB", (80, 80), color=(240, 240, 240)).save(img_path)

            pass1_unmarked = MagicMock(status_code=200)
            pass1_unmarked.json.return_value = {
                "output_text": json.dumps(
                    {
                        "es_anulacion": True,
                        "explicacion": "Falta marca",
                        "formularios": [
                            {
                                "serie": "G1S",
                                "numero": "0005083322",
                                "motivo": "BIEN IMPRESO",
                                "nota": "Otros",
                                "observaciones": "SALIO REPETIDO",
                                "valor_foto": 6000,
                                "cedula_foto": "1030554222",
                                "loteria_foto": "VALLE",
                                "punto_venta_foto": "Polo",
                                "confianza": 0.92,
                                "texto_marca_anulado": "",
                                "tiene_marca_anulado": False,
                            }
                        ],
                    }
                )
            }
            pass2_confirmed = MagicMock(status_code=200)
            pass2_confirmed.json.return_value = {
                "output_text": json.dumps(
                    {
                        "manuscritos_visibles": "error salio repetido, 1030554222, Polo, Anulado",
                        "texto_marca_anulado": "Anulado",
                        "tiene_marca_anulado": True,
                    }
                )
            }

            with patch("src.extraction.vision.requests.post", side_effect=[pass1_unmarked, pass2_confirmed]) as mock_post:
                batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-4-hydrogen")
            self.assertEqual(mock_post.call_count, 2)
            pass2_input = mock_post.call_args_list[1].kwargs["json"]["input"]
            self.assertEqual(sum(1 for part in pass2_input if part.get("type") == "image"), 3)
            self.assertEqual(len(batch.formularios), 1)
            self.assertTrue(batch.formularios[0].tiene_marca_anulado)

            # Si la pasada 1 ya detectó la marca, NO hace segunda llamada
            with patch("src.extraction.vision.requests.post", return_value=self._valid_gemini_response()) as mock_post_marked:
                marked_batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-4-hydrogen")
            self.assertEqual(mock_post_marked.call_count, 1)
            self.assertTrue(marked_batch.formularios[0].tiene_marca_anulado)

            # Con verify_unmarked=False no hace segunda llamada
            with patch("src.extraction.vision.requests.post", return_value=pass1_unmarked) as mock_post_disabled:
                no_verify_batch = extract_batch_with_gemini(
                    img_path, "", api_key="test-key", model="gemini-4-hydrogen", verify_unmarked=False
                )
            self.assertEqual(mock_post_disabled.call_count, 1)
            self.assertFalse(no_verify_batch.formularios[0].tiene_marca_anulado)

            # Con 2 o más formularios no ejecuta segunda pasada global
            two_unmarked = MagicMock(status_code=200)
            two_unmarked.json.return_value = {
                "output_text": json.dumps(
                    {
                        "es_anulacion": True,
                        "explicacion": "Dos tiquetes",
                        "formularios": [
                            {
                                "serie": "G1S",
                                "numero": "0005083322",
                                "motivo": "BIEN IMPRESO",
                                "nota": "Otros",
                                "valor_foto": 6000,
                                "confianza": 0.9,
                                "tiene_marca_anulado": False,
                            },
                            {
                                "serie": "G1S",
                                "numero": "0005083323",
                                "motivo": "BIEN IMPRESO",
                                "nota": "Otros",
                                "valor_foto": 6000,
                                "confianza": 0.9,
                                "tiene_marca_anulado": False,
                            },
                        ],
                    }
                )
            }
            with patch("src.extraction.vision.requests.post", return_value=two_unmarked) as mock_post_two:
                two_batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-4-hydrogen")
            self.assertEqual(mock_post_two.call_count, 1)
            self.assertFalse(two_batch.formularios[0].tiene_marca_anulado)

            # Cuando pasada 1 usa gemini-3.5-flash-lite y el primer no-lite de pasada 2 devuelve 503 (reintenta 1 vez),
            # escala al siguiente modelo no-lite (gemini-3.8-flash) antes de caer en lite y confirma la marca
            reset_gemini_model_cooldowns()
            resp_503 = MagicMock(status_code=503, text='{"error":{"code":"service_unavailable"}}')
            with (
                patch("src.extraction.vision.time.sleep"),
                patch(
                    "src.extraction.vision.requests.post",
                    side_effect=[pass1_unmarked, resp_503, resp_503, pass2_confirmed],
                ) as mock_post_failover,
            ):
                failover_batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-3.5-flash-lite")
            self.assertEqual(mock_post_failover.call_count, 4)
            self.assertEqual(mock_post_failover.call_args_list[1].kwargs["json"]["model"], "gemini-4-hydrogen")
            self.assertEqual(mock_post_failover.call_args_list[2].kwargs["json"]["model"], "gemini-4-hydrogen")
            self.assertEqual(mock_post_failover.call_args_list[3].kwargs["json"]["model"], "gemini-3.8-flash")
            self.assertTrue(failover_batch.formularios[0].tiene_marca_anulado)

            # Si todos los candidatos de pasada 2 fallan con 503 (2 intentos c/u), retorna tiene_marca_anulado=False
            reset_gemini_model_cooldowns()
            with (
                patch("src.extraction.vision.time.sleep"),
                patch(
                    "src.extraction.vision.requests.post",
                    side_effect=[pass1_unmarked, *([resp_503] * 10)],
                ) as mock_post_err,
            ):
                fallback_batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-4-hydrogen")
            self.assertEqual(mock_post_err.call_count, 11)
            self.assertFalse(fallback_batch.formularios[0].tiene_marca_anulado)

    def test_prepare_mark_check_views_selects_red_or_blue_ink_filter(self) -> None:
        import io
        from PIL import ImageDraw
        from src.extraction.vision import prepare_mark_check_views_jpeg_bytes

        with tempfile.TemporaryDirectory() as tmp:
            red_path = Path(tmp) / "red.jpg"
            red_img = Image.new("RGB", (400, 400), color=(240, 240, 240))
            d_red = ImageDraw.Draw(red_img)
            d_red.rectangle([120, 140, 280, 175], fill=(150, 50, 75))
            red_img.save(red_path)

            red_views = prepare_mark_check_views_jpeg_bytes(red_path)
            self.assertEqual(len(red_views), 3)
            ink_red = Image.open(io.BytesIO(red_views[2])).convert("L")
            dark_red_px = sum(1 for v in ink_red.getdata() if v < 120)
            self.assertGreater(dark_red_px, 200)

            blue_path = Path(tmp) / "blue.jpg"
            blue_img = Image.new("RGB", (400, 400), color=(240, 240, 240))
            d_blue = ImageDraw.Draw(blue_img)
            d_blue.rectangle([120, 140, 280, 175], fill=(40, 60, 180))
            blue_img.save(blue_path)

            blue_views = prepare_mark_check_views_jpeg_bytes(blue_path)
            self.assertEqual(len(blue_views), 3)
            ink_blue = Image.open(io.BytesIO(blue_views[2])).convert("L")
            dark_blue_px = sum(1 for v in ink_blue.getdata() if v < 120)
            self.assertGreater(dark_blue_px, 200)

    def test_messy_handwriting_anulado_variants_and_negative_guards(self) -> None:
        from src.extraction.vision import _is_positive_anulado_mark_evidence, _verify_anulado_mark_with_gemini, has_anulado_mark_text

        for ok_text in ("Anulad", "Anulo", "Anul.", "Anuldo", "Nulado", "Aunlado", "Anulación", "Para anul. error"):
            self.assertTrue(has_anulado_mark_text(ok_text), msg=f"Debió aceptar: {ok_text}")
            self.assertTrue(_is_positive_anulado_mark_evidence(ok_text), msg=f"Evidencia positiva falló: {ok_text}")

        for bad_text in ("No tiene anulado", "Sin anulado", "No anular", "Alun", "Luna", "sin marca", ""):
            self.assertFalse(_is_positive_anulado_mark_evidence(bad_text), msg=f"Debió rechazar: {bad_text}")

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "messy.jpg"
            Image.new("RGB", (80, 80), color=(240, 240, 240)).save(img_path)

            resp_handwritten_only = MagicMock(status_code=200)
            resp_handwritten_only.json.return_value = {
                "output_text": json.dumps(
                    {
                        "manuscritos_visibles": "Polo, 1030554, Anulad",
                        "texto_marca_anulado": "",
                        "tiene_marca_anulado": False,
                    }
                )
            }
            with patch("src.extraction.vision.requests.post", return_value=resp_handwritten_only):
                ok, evidence = _verify_anulado_mark_with_gemini(
                    img_path,
                    api_key="test-key",
                    preferred_model="gemini-3.5-flash-lite",
                )
            self.assertTrue(ok)
            self.assertIn("Anulad", evidence)

    def test_crop_ticket_region_zooms_ticket_on_dark_or_colored_desk_and_preserves_tight_frame(self) -> None:
        from PIL import ImageDraw
        from src.extraction.vision import _crop_ticket_region

        # Caso 1: escritorio azul oscuro amplio con papel blanco centrado (~25% del área)
        desk_img = Image.new("RGB", (600, 1000), color=(20, 45, 130))
        ImageDraw.Draw(desk_img).rectangle([150, 220, 450, 740], fill=(242, 242, 242))
        cropped = _crop_ticket_region(desk_img)
        self.assertLess(cropped.size[0], 600)
        self.assertLess(cropped.size[1], 1000)
        self.assertGreaterEqual(cropped.size[0], 300)
        self.assertGreaterEqual(cropped.size[1], 520)

        # Caso 2: foto ya encuadrada al papel se conserva intacta
        tight_img = Image.new("RGB", (400, 600), color=(242, 242, 242))
        unchanged = _crop_ticket_region(tight_img)
        self.assertEqual(unchanged.size, (400, 600))

    def test_lite_low_confidence_or_incomplete_escalates_to_non_lite_model(self) -> None:
        from src.extraction.vision import extract_batch_with_gemini

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "messy_escalate.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(img_path)

            lite_weak = MagicMock(status_code=200)
            lite_weak.json.return_value = {
                "output_text": json.dumps(
                    {
                        "es_anulacion": True,
                        "explicacion": "Letra fea poco clara",
                        "formularios": [
                            {
                                "serie": "G1S",
                                "numero": "0005083322",
                                "motivo": "BIEN IMPRESO",
                                "nota": "",
                                "observaciones": "",
                                "valor_foto": 8000,
                                "confianza": 0.55,
                                "tiene_marca_anulado": True,
                            }
                        ],
                    }
                )
            }
            strong_clear = MagicMock(status_code=200)
            strong_clear.json.return_value = {
                "output_text": json.dumps(
                    {
                        "es_anulacion": True,
                        "explicacion": "Error en el valor del formulario",
                        "formularios": [
                            {
                                "serie": "G1S",
                                "numero": "0005083322",
                                "motivo": "BIEN IMPRESO",
                                "nota": "Error en el valor del formulario",
                                "observaciones": "ERROR EN EL VALOR",
                                "valor_foto": 8000,
                                "confianza": 0.92,
                                "tiene_marca_anulado": True,
                            }
                        ],
                    }
                )
            }

            with patch("src.extraction.vision.requests.post", side_effect=[lite_weak, strong_clear]) as mock_post:
                batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-3.5-flash-lite")

            self.assertEqual(mock_post.call_count, 2)
            self.assertEqual(mock_post.call_args_list[0].kwargs["json"]["model"], "gemini-3.5-flash-lite")
            self.assertEqual(mock_post.call_args_list[1].kwargs["json"]["model"], "gemini-4-hydrogen")
            self.assertEqual(batch.motor, "gemini:gemini-4-hydrogen")
            self.assertEqual(batch.formularios[0].nota, "Error en el valor del formulario")
            self.assertGreaterEqual(batch.formularios[0].confianza, 0.9)

            # Si el modelo fuerte falla con 503, retorna la lectura lite sin lanzar excepción
            reset_gemini_model_cooldowns()
            resp_503 = MagicMock(status_code=503, text='{"error":{"code":"service_unavailable"}}')
            with patch(
                "src.extraction.vision.requests.post",
                side_effect=[lite_weak, resp_503, resp_503, resp_503],
            ):
                safe_batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-3.5-flash-lite")
            self.assertEqual(safe_batch.motor, "gemini:gemini-3.5-flash-lite")
            self.assertEqual(safe_batch.formularios[0].serie, "G1S")

    def test_high_resolution_and_hydrogen_low_confidence_escalates_to_carbon(self) -> None:
        from src.extraction.vision import extract_batch_with_gemini

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "hydrogen_escalate.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(img_path)

            hydrogen_weak = MagicMock(status_code=200)
            hydrogen_weak.json.return_value = {
                "output_text": json.dumps(
                    {
                        "es_anulacion": True,
                        "explicacion": "Letra muy difícil",
                        "formularios": [
                            {
                                "serie": "G1M",
                                "numero": "0005802986",
                                "motivo": "MAL IMPRESO",
                                "nota": "",
                                "observaciones": "",
                                "valor_foto": 3332,
                                "confianza": 0.55,
                                "tiene_marca_anulado": True,
                            }
                        ],
                    }
                )
            }
            carbon_clear = MagicMock(status_code=200)
            carbon_clear.json.return_value = {
                "output_text": json.dumps(
                    {
                        "es_anulacion": True,
                        "explicacion": "Se acabó el rollo",
                        "formularios": [
                            {
                                "serie": "G1M",
                                "numero": "0005802986",
                                "motivo": "MAL IMPRESO",
                                "nota": "Impresion incompleta (termino de rollo)",
                                "observaciones": "ACABO ROLLO",
                                "valor_foto": 3332,
                                "confianza": 0.96,
                                "tiene_marca_anulado": True,
                            }
                        ],
                    }
                )
            }

            with patch("src.extraction.vision.requests.post", side_effect=[hydrogen_weak, carbon_clear]) as mock_post:
                batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-4-hydrogen")

            self.assertEqual(mock_post.call_count, 2)
            pass1_json = mock_post.call_args_list[0].kwargs["json"]
            pass1_imgs = [p for p in pass1_json["input"] if p.get("type") == "image"]
            self.assertEqual(pass1_imgs[0]["resolution"], "high")
            self.assertEqual(pass1_imgs[1]["resolution"], "low")
            self.assertEqual(pass1_json["model"], "gemini-4-hydrogen")

            carbon_json = mock_post.call_args_list[1].kwargs["json"]
            self.assertEqual(carbon_json["model"], "gemini-4-carbon")
            self.assertEqual(batch.motor, "gemini:gemini-4-carbon")
            self.assertEqual(batch.formularios[0].nota, "Impresion incompleta (termino de rollo)")

            # Si gemini-4-carbon falla con 503 o 404, conserva la lectura de gemini-4-hydrogen sin excepción
            for err_code in (503, 404):
                reset_gemini_model_cooldowns()
                err_resp = MagicMock(status_code=err_code, text='{"error":{"message":"unavailable"}}')
                with patch("src.extraction.vision.requests.post", side_effect=[hydrogen_weak, err_resp]):
                    safe_batch = extract_batch_with_gemini(img_path, "", api_key="test-key", model="gemini-4-hydrogen")
                self.assertEqual(safe_batch.motor, "gemini:gemini-4-hydrogen")
                self.assertEqual(safe_batch.formularios[0].serie, "G1M")

    def test_second_pass_escalates_suspicious_diagonal_trace_to_carbon(self) -> None:
        from src.extraction.vision import _verify_anulado_mark_with_gemini

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "diagonal_trace.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(img_path)

            hydrogen_unsure = MagicMock(status_code=200)
            hydrogen_unsure.json.return_value = {
                "output_text": json.dumps(
                    {
                        "manuscritos_visibles": "Dora Gomez, firma o rubrica en diagonal sobre la tabla",
                        "texto_marca_anulado": "",
                        "tiene_marca_anulado": False,
                    }
                )
            }
            carbon_confirmed = MagicMock(status_code=200)
            carbon_confirmed.json.return_value = {
                "output_text": json.dumps(
                    {
                        "manuscritos_visibles": "Dora Gomez, Anulado en cursiva vertical",
                        "texto_marca_anulado": "Anulado",
                        "tiene_marca_anulado": True,
                    }
                )
            }

            with patch("src.extraction.vision.requests.post", side_effect=[hydrogen_unsure, carbon_confirmed]) as mock_post:
                ok, evidence = _verify_anulado_mark_with_gemini(
                    img_path,
                    api_key="test-key",
                    preferred_model="gemini-4-hydrogen",
                )

            self.assertEqual(mock_post.call_count, 2)
            pass2_imgs = [p for p in mock_post.call_args_list[0].kwargs["json"]["input"] if p.get("type") == "image"]
            self.assertEqual(len(pass2_imgs), 3)
            self.assertTrue(all(p.get("resolution") == "high" for p in pass2_imgs))
            self.assertEqual(mock_post.call_args_list[1].kwargs["json"]["model"], "gemini-4-carbon")
            self.assertTrue(ok)
            self.assertEqual(evidence, "Anulado")

    def test_generation_config_sets_minimal_for_lite_and_low_for_hydrogen_with_system_instruction(self) -> None:
        from src.extraction.vision import _GEMINI_PROMPT, extract_batch_with_gemini, retry_ticket_with_zoom

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "tokens.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(img_path)

            valid_resp = self._valid_gemini_response()
            with patch("src.extraction.vision.requests.post", return_value=valid_resp) as mock_lite:
                extract_batch_with_gemini(img_path, "hola", api_key="test-key", model="gemini-3.5-flash-lite")
            lite_payload = mock_lite.call_args.kwargs["json"]
            self.assertEqual(lite_payload["generation_config"], {"thinking_level": "minimal"})
            self.assertEqual(lite_payload["system_instruction"], _GEMINI_PROMPT)
            self.assertNotIn(_GEMINI_PROMPT, lite_payload["input"][0]["text"])

            with patch("src.extraction.vision.requests.post", return_value=valid_resp) as mock_h2:
                extract_batch_with_gemini(img_path, "hola", api_key="test-key", model="gemini-4-hydrogen")
            h2_payload = mock_h2.call_args.kwargs["json"]
            self.assertEqual(h2_payload["generation_config"], {"thinking_level": "low"})
            self.assertEqual(h2_payload["system_instruction"], _GEMINI_PROMPT)
            self.assertNotIn(_GEMINI_PROMPT, h2_payload["input"][0]["text"])

            prev = ExtractedTicket(
                es_anulacion=True,
                tiene_marca_anulado=True,
                serie="G1M",
                numero="0005802988",
                motivo="MAL IMPRESO",
                nota="Impresion incompleta (termino de rollo)",
                valor_foto=3332,
                confianza=0.9,
                motor="gemini:gemini-3.5-flash-lite",
            )
            with patch("src.extraction.vision.requests.post", return_value=valid_resp) as mock_zoom:
                retry_ticket_with_zoom(
                    img_path,
                    "",
                    focus="series",
                    previous_ticket=prev,
                    api_key="test-key",
                    model="gemini-3.5-flash-lite",
                    zona="39627",
                )
            zoom_payload = mock_zoom.call_args.kwargs["json"]
            self.assertEqual(zoom_payload["model"], "gemini-4-hydrogen")
            self.assertEqual(zoom_payload["generation_config"], {"thinking_level": "low"})
            self.assertEqual(zoom_payload["system_instruction"], _GEMINI_PROMPT)


class NonAnnulmentIgnoreTests(unittest.TestCase):
    def test_ignores_lottery_devolucion_text_without_reply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _load_isolated_settings(Path(tmp))
            client = MagicMock()
            storage = AuditStorage(Path(tmp) / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="Yurvis",
                texto_mensaje="Devolución de loterías cc 700561407 Yurvis López cundinamarca sorteo 4831\n3950-312-2 fracciones",
                foto_path=Path(tmp) / "fake.jpg",
                wa_message_id="msg-dev-1",
            )
            self.assertEqual(outcome.estado, "IGNORADO")
            self.assertEqual(outcome.reply_text, "")
            client.buscar_formulario.assert_not_called()

    def test_ignores_when_vision_marks_es_anulacion_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _load_isolated_settings(Path(tmp))
            client = MagicMock()
            storage = AuditStorage(Path(tmp) / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="Yurvis",
                texto_mensaje="Foto cualquiera",
                override_extraction=ExtractedTicket(es_anulacion=False, explicacion="No es colilla de anulación"),
                wa_message_id="msg-dev-2",
            )
            self.assertEqual(outcome.estado, "IGNORADO")
            self.assertEqual(outcome.reply_text, "")
            client.buscar_formulario.assert_not_called()

    def test_online_lottery_allowed_only_when_mal_impreso(self) -> None:
        from src.business.processor import _is_non_annulment_text
        from src.extraction.vision import _is_promocional_product_text, infer_motivo_nota_from_text

        self.assertFalse(_is_non_annulment_text("Lotería del Valle en línea fracción 1/3 salió mal el paso"))
        self.assertTrue(_is_non_annulment_text("Devolución de loterías cundinamarca 3950-312-2 fracciones"))
        self.assertEqual(infer_motivo_nota_from_text("salio mal el paso"), ("MAL IMPRESO", "Informacion remontada"))
        self.assertFalse(_is_promocional_product_text("LOTERIA DEL VALLE EN LINEA Promocional :"))

        lookup_online = LookupResult(
            found=True,
            can_annul=True,
            zona="39628",
            serie="G1S",
            numero="0005588331",
            serie_completa="G1S0005588331",
            loteria="LOTERIA DEL VALLE EN LINEA",
            fecha_sorteo="31/12/2026",
            hora_final="22:00:00",
            valor=6000.0,
            modal_fields={"nombre_loteria": "LOTERIA DEL VALLE EN LINEA", "es_exento_minimo": "0"},
        )
        ticket_mal = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1S",
            numero="0005588331",
            motivo="MAL IMPRESO",
            nota="Informacion remontada",
            observaciones="SALIO MAL EL PASO",
            loteria_foto="LOTERIA DEL VALLE EN LINEA",
            valor_foto=6000,
            confianza=0.95,
        )
        ok_res = validate_ticket_for_annulment(ticket_mal, lookup_online, zona="39628", now=datetime(2026, 12, 31, 11, 0, 0))
        self.assertTrue(ok_res.ok, msg=ok_res.reason)
        self.assertEqual(ok_res.motivo, "MAL IMPRESO")
        self.assertEqual(ok_res.nota, "Informacion remontada")

        for bad_motivo, bad_nota in (
            ("BIEN IMPRESO", "Otros"),
            ("PROMOCIONAL", "Otros"),
        ):
            rej = validate_ticket_for_annulment(
                ticket_mal.model_copy(update={"motivo": bad_motivo, "nota": bad_nota}),
                lookup_online,
                zona="39628",
                now=datetime(2026, 12, 31, 11, 0, 0),
            )
            self.assertFalse(rej.ok)
            self.assertEqual(rej.status_on_fail, "RECHAZADO")
            self.assertIn("MAL IMPRESAS", rej.reason)


class MultiTicketBatchTests(unittest.TestCase):
    def test_process_message_handles_two_tickets_in_one_photo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _load_isolated_settings(Path(tmp))
            client = MagicMock()
            client.buscar_formulario.side_effect = [
                LookupResult(
                    found=True,
                    can_annul=True,
                    zona="39628",
                    serie="G1S",
                    numero="0004957196",
                    serie_completa="G1S0004957196",
                    fecha_sorteo="30/11/2026",
                    hora_final="23:00:00",
                    valor=5000.0,
                    documento="1002987941",
                    modal_fields={"es_exento_minimo": "0", "firma_reglas": "sig1"},
                ),
                LookupResult(
                    found=True,
                    can_annul=True,
                    zona="39628",
                    serie="G1S",
                    numero="0004957197",
                    serie_completa="G1S0004957197",
                    fecha_sorteo="30/11/2026",
                    hora_final="23:00:00",
                    valor=5000.0,
                    documento="1002987941",
                    modal_fields={"es_exento_minimo": "0", "firma_reglas": "sig2"},
                ),
            ]
            client.registrar_anulacion.return_value = (True, None, {"mock": "1"}, "OK")
            storage = AuditStorage(Path(tmp) / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            batch = ExtractedBatch(
                es_anulacion=True,
                explicacion="Dos formularios no impresos",
                formularios=[
                    ExtractedTicket(
                        tiene_marca_anulado=True,
                        serie="G1S",
                        numero="0004957196",
                        motivo="NO IMPRESO",
                        nota="No imprimio la serie",
                        valor_foto=5000,
                        cedula_foto="1002987941",
                        confianza=0.95,
                    ),
                    ExtractedTicket(
                        tiene_marca_anulado=True,
                        serie="G1S",
                        numero="0004957197",
                        motivo="NO IMPRESO",
                        nota="No imprimio la serie",
                        valor_foto=5000,
                        cedula_foto="1002987941",
                        confianza=0.95,
                    ),
                ],
            )
            with patch("src.business.processor.extract_tickets_batch", return_value=batch):
                outcomes, reply = proc.process_message(
                    zona="39628",
                    grupo="ANULADOS JAMUNDÍ",
                    remitente="María",
                    texto_mensaje="",
                    foto_path=Path(tmp) / "dual.jpg",
                    wa_message_id="dual-msg-1",
                )

            self.assertEqual(len(outcomes), 2)
            self.assertIn("(1/2)", reply)
            self.assertIn("(2/2)", reply)
            self.assertIn("G1S0004957196", reply)
            self.assertIn("G1S0004957197", reply)
            self.assertTrue(storage.is_message_processed("dual-msg-1"))

    def test_processor_rejects_unmarked_ticket_with_whatsapp_reply_and_annuls_marked_in_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("DRY_RUN=false\nREQUIRE_ANULADO_MARK=true\n", encoding="utf-8")
            settings = _load_isolated_settings(root)
            client = MagicMock()
            client.buscar_formulario.side_effect = [
                LookupResult(
                    found=True,
                    can_annul=True,
                    zona="39628",
                    serie="G1S",
                    numero="0004957196",
                    serie_completa="G1S0004957196",
                    fecha_sorteo="31/12/2099",
                    hora_final="23:00:00",
                    valor=5000.0,
                    documento="1002987941",
                    modal_fields={"es_exento_minimo": "0", "firma_reglas": "sig1"},
                ),
                LookupResult(
                    found=True,
                    can_annul=True,
                    zona="39628",
                    serie="G1S",
                    numero="0004957197",
                    serie_completa="G1S0004957197",
                    fecha_sorteo="31/12/2099",
                    hora_final="23:00:00",
                    valor=5000.0,
                    documento="1002987941",
                    modal_fields={"es_exento_minimo": "0", "firma_reglas": "sig2"},
                ),
            ]
            client.registrar_anulacion.return_value = (True, "88801", {"mock": "1"}, "OK")
            storage = AuditStorage(root / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            batch = ExtractedBatch(
                es_anulacion=True,
                explicacion="Uno marcado, otro sin marca ANULADO",
                formularios=[
                    ExtractedTicket(
                        tiene_marca_anulado=True,
                        serie="G1S",
                        numero="0004957196",
                        motivo="NO IMPRESO",
                        nota="No imprimio la serie",
                        valor_foto=5000,
                        confianza=0.95,
                    ),
                    ExtractedTicket(
                        tiene_marca_anulado=False,
                        serie="G1S",
                        numero="0004957197",
                        motivo="NO IMPRESO",
                        nota="No imprimio la serie",
                        valor_foto=5000,
                        confianza=0.95,
                    ),
                ],
            )
            with patch("src.business.processor.extract_tickets_batch", return_value=batch):
                outcomes, reply = proc.process_message(
                    zona="39628",
                    grupo="ANULADOS JAMUNDÍ",
                    remitente="María",
                    texto_mensaje="anular por favor",
                    foto_path=root / "dual.jpg",
                    wa_message_id="dual-mark-check-1",
                )

            self.assertEqual(len(outcomes), 2)
            self.assertEqual(outcomes[0].estado, "ANULADO")
            self.assertEqual(outcomes[1].estado, "RECHAZADO")
            self.assertIn("ANULADO", outcomes[1].detalle)
            self.assertIn("NO SE PUDO ANULAR", reply)
            self.assertIn('no tiene escrita la palabra "ANULADO"', reply)
            client.registrar_anulacion.assert_called_once()


class PuntosVentaCatalogTests(unittest.TestCase):
    def test_load_csv_and_match_by_zone(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "catalogos" / "puntos_venta.csv"
        catalog = PuntosVentaCatalog.from_csv(csv_path)
        self.assertGreaterEqual(len(catalog.items), 200)
        zonas = {pv.zona for pv in catalog.items}
        self.assertIn("39627", zonas)
        self.assertIn("39628", zonas)

        m_portal = catalog.match("Portal Jamundí 2", zona="39628")
        self.assertIsNotNone(m_portal)
        self.assertEqual(m_portal.nombre_pdv, "PORTAL DE JAMUNDI 2")
        self.assertEqual(m_portal.codigo_pdv, "39687")

        m_carbonero = catalog.match("Carbonero", zona="39628")
        self.assertIsNotNone(m_carbonero)
        self.assertEqual(m_carbonero.nombre_pdv, "CARBONERO NUEVO")
        self.assertEqual(m_carbonero.codigo_pdv, "44027")

        m_pto27 = catalog.match("pto27", zona="39627")
        self.assertIsNotNone(m_pto27)
        self.assertEqual(m_pto27.nombre_pdv, "P27 URIBE2")
        self.assertEqual(m_pto27.codigo_pdv, "39806")

        m_terranova = catalog.match("Terranova 3", zona="39628")
        self.assertIsNotNone(m_terranova)
        self.assertEqual(m_terranova.nombre_pdv, "TERRANOVA 3")
        self.assertEqual(m_terranova.codigo_pdv, "39737")

        m_p15 = catalog.match("Punto 15", zona="39627")
        self.assertIsNotNone(m_p15)
        self.assertEqual(m_p15.nombre_pdv, "PUNTO 15")
        self.assertEqual(m_p15.codigo_pdv, "39641")

        by_code = catalog.get_by_codigo("39687", zona="39628")
        self.assertIsNotNone(by_code)
        self.assertEqual(by_code.nombre_pdv, "PORTAL DE JAMUNDI 2")

        # No inventar sucursal cuando no existe el número o hay empate entre sedes
        self.assertIsNone(catalog.match("Punto 88", zona="39627"))
        self.assertIsNone(catalog.match("Portal Jamundi", zona="39628"))

        # Format observacion
        self.assertEqual(
            format_observacion("ERROR EN EL VALOR", "Portal Jamundi 2", m_portal),
            "PORTAL DE JAMUNDI 2 - ERROR EN EL VALOR",
        )
        self.assertEqual(
            format_observacion("TERMINO ROLLO", "Punto 88", None),
            "PUNTO 88 - TERMINO ROLLO",
        )
        self.assertEqual(
            format_observacion("PORTAL DE JAMUNDI 2 - ERROR", "Portal Jamundi 2", m_portal),
            "PORTAL DE JAMUNDI 2 - ERROR",
        )

    def test_processor_injects_canonical_pdv_into_observaciones(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "catalogos" / "puntos_venta.csv"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "puntos_venta_path", csv_path)
            object.__setattr__(settings, "dry_run", False)

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0004970886",
                serie_completa="G1S0004970886",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=20000.0,
                documento="1079180855",
                modal_fields={"es_exento_minimo": "0", "firma_reglas": "sig1"},
            )
            client.registrar_anulacion.return_value = (True, "27958", {"mock": "1"}, "OK")
            storage = AuditStorage(tmp_path / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="Kerly",
                texto_mensaje="Hola buenas tardes me colaboras por favor",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="G1S",
                    numero="0004970886",
                    motivo="BIEN IMPRESO",
                    nota="Error en el valor del formulario",
                    observaciones="ERROR EN EL VALOR",
                    valor_foto=20000,
                    cedula_foto="1079180855",
                    punto_venta_foto="Portal Jamundi 2",
                    confianza=0.95,
                ),
                wa_message_id="pdv-msg-1",
            )
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.observaciones, "PORTAL DE JAMUNDI 2 - ERROR EN EL VALOR")
            client.registrar_anulacion.assert_called_once()
            self.assertEqual(
                client.registrar_anulacion.call_args.kwargs["observaciones"],
                "PORTAL DE JAMUNDI 2 - ERROR EN EL VALOR",
            )
            self.assertIn("PORTAL DE JAMUNDI 2 - ERROR EN EL VALOR", outcome.reply_text)

    def test_processor_prioritizes_ubcneg_trtrio_codigo_over_handwritten(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "catalogos" / "puntos_venta.csv"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "puntos_venta_path", csv_path)
            object.__setattr__(settings, "dry_run", False)

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0004957196",
                serie_completa="G1S0004957196",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1002987941",
                modal_fields={
                    "es_exento_minimo": "0",
                    "firma_reglas": "sig1",
                    "ubcneg_trtrio_codigo": "44027",
                },
            )
            client.registrar_anulacion.return_value = (True, "27956", {"mock": "1"}, "OK")
            storage = AuditStorage(tmp_path / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="María",
                texto_mensaje="",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="G1S",
                    numero="0004957196",
                    motivo="NO IMPRESO",
                    nota="No imprimio la serie",
                    observaciones="NO IMPRIMIO",
                    valor_foto=5000,
                    cedula_foto="1002987941",
                    punto_venta_foto=None,
                    confianza=0.95,
                ),
                wa_message_id="pdv-code-msg-1",
            )
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.observaciones, "CARBONERO NUEVO - NO IMPRIMIO")
            self.assertEqual(
                client.registrar_anulacion.call_args.kwargs["observaciones"],
                "CARBONERO NUEVO - NO IMPRIMIO",
            )


class DirectDBBackendTests(unittest.TestCase):
    @staticmethod
    def _make_client() -> DirectAnuladosDBClient:
        return DirectAnuladosDBClient(
            oracle_host="10.0.0.1",
            oracle_port=1521,
            oracle_sid="BDMM028",
            oracle_user="ora_user",
            oracle_pass="ora_pass",
            mysql_host="10.0.0.2",
            mysql_port=3306,
            mysql_db="GAMBLE",
            mysql_user="my_user",
            mysql_pass="my_pass",
            bot_user_label="BOT_ANULADOS",
        )

    def test_buscar_formulario_reads_ubcneg_and_checks_mysql_duplicate(self) -> None:
        client = self._make_client()

        ora_cur = MagicMock()
        ora_cur.fetchone.return_value = (
            "30/11/2026",
            "16:00:00",
            "G1S0004957196",
            "MYS0063812257",
            "TOLIM",
            "23:00:00",
            5000,
            0,
            "1002987941",
            "MARIA DE CAÑAS",
            "16:00:01",
            "30/11/2099",
            "11",
            "TOLIMA",
            "2",
            "1",
            "3",
            0,
            44027,
        )
        ora_conn = MagicMock()
        ora_conn.__enter__.return_value = ora_conn
        ora_conn.cursor.return_value.__enter__.return_value = ora_cur

        my_cur = MagicMock()
        my_cur.fetchone.return_value = None
        my_conn = MagicMock()
        my_conn.cursor.return_value.__enter__.return_value = my_cur

        with patch.object(client, "_connect_oracle", return_value=ora_conn), patch.object(
            client, "_connect_mysql", return_value=my_conn
        ):
            lookup = client.buscar_formulario("39628", "G1S", "4957196")

        self.assertTrue(lookup.found)
        self.assertTrue(lookup.can_annul)
        self.assertEqual(lookup.modal_fields["ubcneg_trtrio_codigo"], "44027")
        self.assertEqual(lookup.valor, 5000.0)
        self.assertIn("ANULADOS_NEW_JAMUNDI", my_cur.execute.call_args.args[0])

    def test_registrar_anulacion_inserts_main_and_history_with_bot_stamp(self) -> None:
        client = self._make_client()
        lookup_jam = _open_lookup(valor=5000.0).model_copy(
            update={
                "zona": "39628",
                "serie": "G1S",
                "numero": "0004957196",
                "serie_completa": "G1S0004957196",
                "fecha_sorteo": "30/11/2099",
                "modal_fields": {"zona": "39628", "serie": "G1S0004957196", "ubcneg_trtrio_codigo": "44027"},
            }
        )

        # Caso 1: NO IMPRESO en SERVIRED (39628) -> ANULADOS_NEW_JAMUNDI + HIST_ANULADOS_NEW_JAMUNDI
        my_cur = MagicMock()
        my_cur.fetchone.return_value = None
        my_cur.lastrowid = 27960
        my_conn = MagicMock()
        my_conn.cursor.return_value.__enter__.return_value = my_cur

        with patch.object(client, "_connect_mysql", return_value=my_conn):
            ok, codigo, payload, msg = client.registrar_anulacion(
                lookup_jam,
                motivo="NO IMPRESO",
                nota="No imprimio la serie",
                observaciones="CARBONERO NUEVO - NO IMPRIMIO",
                dry_run=False,
            )

        self.assertTrue(ok)
        self.assertEqual(codigo, "27960")
        self.assertIn("BOT_ANULADOS", msg)
        self.assertEqual(payload["estado"], "PENDIENTE")
        self.assertEqual(payload["estado_entrega"], "N")
        self.assertEqual(payload["login"], "BOT_ANULADOS")
        self.assertEqual(payload["creador_r"], "BOT_ANULADOS")

        calls = my_cur.execute.call_args_list
        self.assertEqual(len(calls), 3)
        self.assertIn("INSERT INTO `ANULADOS_NEW_JAMUNDI`", calls[1].args[0])
        self.assertIn("BOT_ANULADOS", calls[1].args[1])
        self.assertIn("INSERT INTO `HIST_ANULADOS_NEW_JAMUNDI`", calls[2].args[0])
        self.assertEqual(calls[2].args[1][0], 27960)
        self.assertEqual(calls[2].args[1][10], "BOT_ANULADOS")
        my_conn.commit.assert_called_once()

        # Caso 2: BIEN IMPRESO en MULTIRED (39627) -> ANULADOS_NEW_YUMBO + HIST_ANULADOS_NEW_YUMBO
        lookup_yumbo = _open_lookup(valor=8000.0).model_copy(
            update={
                "zona": "39627",
                "fecha_sorteo": "30/11/2099",
                "modal_fields": {"zona": "39627", "serie": "G1M0005454999", "ubcneg_trtrio_codigo": "39806"},
            }
        )
        my_cur2 = MagicMock()
        my_cur2.fetchone.return_value = None
        my_cur2.lastrowid = 31801
        my_conn2 = MagicMock()
        my_conn2.cursor.return_value.__enter__.return_value = my_cur2

        with patch.object(client, "_connect_mysql", return_value=my_conn2):
            ok2, codigo2, payload2, _ = client.registrar_anulacion(
                lookup_yumbo,
                motivo="BIEN IMPRESO",
                nota="Error en la loteria",
                observaciones="P27 URIBE2 - ERROR LOTERIA",
                dry_run=False,
            )

        self.assertTrue(ok2)
        self.assertEqual(codigo2, "31801")
        self.assertEqual(payload2["estado"], "")
        self.assertEqual(payload2["estado_entrega"], "P")
        calls2 = my_cur2.execute.call_args_list
        self.assertIn("INSERT INTO `ANULADOS_NEW_YUMBO`", calls2[1].args[0])
        self.assertIn("INSERT INTO `HIST_ANULADOS_NEW_YUMBO`", calls2[2].args[0])
        self.assertEqual(calls2[2].args[1][9], "REGISTRADO_BOT")
        my_conn2.commit.assert_called_once()

    def test_cross_zone_ubcneg_rejected_by_processor(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "catalogos" / "puntos_venta.csv"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "puntos_venta_path", csv_path)
            object.__setattr__(settings, "dry_run", False)

            client = MagicMock()
            # 39806 pertenece a 39627 (MULTIRED), pero se solicita en zona 39628 (SERVIRED)
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="100",
                numero="0004957196",
                serie_completa="1000004957196",
                fecha_sorteo="30/11/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1002987941",
                modal_fields={"es_exento_minimo": "0", "ubcneg_trtrio_codigo": "39806"},
            )
            storage = AuditStorage(tmp_path / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="María",
                texto_mensaje="",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="100",
                    numero="0004957196",
                    motivo="NO IMPRESO",
                    nota="No imprimio la serie",
                    observaciones="NO IMPRIMIO",
                    valor_foto=5000,
                    cedula_foto="1002987941",
                    confianza=0.95,
                ),
                wa_message_id="pdv-mismatch-1",
            )
            self.assertEqual(outcome.estado, "RECHAZADO")
            self.assertIn("39806", outcome.detalle)
            self.assertIn("MULTIRED", outcome.detalle)
            client.registrar_anulacion.assert_not_called()


class AlertNotificationTests(unittest.TestCase):
    def test_normalize_wa_phone_colombia(self) -> None:
        self.assertEqual(normalize_wa_phone("324 2675789"), "573242675789")
        self.assertEqual(normalize_wa_phone("+57 324-267-5789"), "573242675789")
        self.assertEqual(normalize_wa_phone(""), "")
        self.assertEqual(normalize_wa_phone("12345"), "")

    def test_format_alert_message_only_for_failures(self) -> None:
        ok_item = ProcessOutcome(
            estado="ANULADO",
            zona="39628",
            empresa="SERVIRED",
            serie="G1S",
            numero="0004957196",
            codigo_generado="27956",
            detalle="OK",
        )
        ign_item = ProcessOutcome(estado="IGNORADO", zona="39628", empresa="SERVIRED", detalle="Sticker")
        dup_item = ProcessOutcome(estado="DUPLICADO", zona="39628", empresa="SERVIRED", detalle="Ya anulado")
        self.assertEqual(format_alert_message([ok_item, ign_item, dup_item], grupo="ANULADOS JAMUNDÍ", remitente="Ana"), "")

        rej_item = ProcessOutcome(
            estado="RECHAZADO",
            zona="39628",
            empresa="SERVIRED",
            serie="G1S",
            numero="0004970886",
            valor=3000.0,
            detalle="Para motivo BIEN IMPRESO el valor debe ser >= $6.000.",
        )
        rev_item = ProcessOutcome(
            estado="REVISION_MANUAL",
            zona="39628",
            empresa="SERVIRED",
            serie="G1S",
            numero="0004970887",
            detalle="Foto poco clara.",
        )
        err_item = ProcessOutcome(
            estado="ERROR",
            zona="39628",
            empresa="SERVIRED",
            detalle="Timeout consultando Oracle.",
        )

        single = format_alert_message([ok_item, rej_item], grupo="ANULADOS JAMUNDÍ", remitente="Kerly", texto_mensaje="Por favor")
        self.assertIn("ALERTA", single)
        self.assertIn("ANULADOS JAMUNDÍ", single)
        self.assertIn("Kerly", single)
        self.assertIn("G1S0004970886", single)
        self.assertIn("$3.000", single)
        self.assertIn("6.000", single)
        self.assertNotIn("G1S0004957196", single)

        multi = format_alert_message([rev_item, err_item], grupo="Anulados", remitente="Alba")
        self.assertIn("*(1/2)*", multi)
        self.assertIn("*(2/2)*", multi)
        self.assertIn("REVISION_MANUAL", multi)
        self.assertIn("ERROR", multi)

    def test_price_mismatch_reply_hides_manual_review_and_system_price(self) -> None:
        outcome = ProcessOutcome(
            estado="REVISION_MANUAL",
            zona="39627",
            empresa="MULTIRED",
            serie="G1M",
            numero="0003166418",
            valor=10000.0,
            detalle="El precio leído en la foto ($5.000) no coincide. Por favor verifique y vuelva a enviarlo.",
        )
        reply = format_whatsapp_reply(outcome)
        self.assertNotIn("REQUIERE REVISIÓN MANUAL", reply)
        self.assertIn("PRECIO NO COINCIDE", reply)
        self.assertIn("$5.000", reply)
        self.assertIn("vuelva a enviarlo", reply)
        self.assertNotIn("10.000", reply)

        alert = format_alert_message([outcome], grupo="Anulados", remitente="Clarena")
        self.assertIn("$10.000", alert)
        self.assertIn("G1M0003166418", alert)

    def test_already_annulled_is_silent_on_whatsapp_and_logged_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "dry_run", False)

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=False,
                already_annulled=True,
                existing_codigo="27956",
                zona="39628",
                serie="G1S",
                numero="0004957196",
                serie_completa="G1S0004957196",
                fecha_sorteo="30/11/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1002987941",
            )
            storage = AuditStorage(tmp_path / "test.db")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="María",
                texto_mensaje="",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="G1S",
                    numero="0004957196",
                    motivo="NO IMPRESO",
                    nota="No imprimio la serie",
                    observaciones="NO IMPRIMIO",
                    valor_foto=5000,
                    cedula_foto="1002987941",
                    confianza=0.95,
                ),
                wa_message_id="dup-db-1",
            )
            self.assertEqual(outcome.estado, "DUPLICADO")
            self.assertEqual(outcome.codigo_generado, "27956")
            self.assertEqual(outcome.reply_text, "")
            self.assertEqual(format_alert_message([outcome], grupo="ANULADOS JAMUNDÍ", remitente="María"), "")
            client.registrar_anulacion.assert_not_called()

    def test_technical_error_is_silent_in_group_and_logged_only(self) -> None:
        err_outcome = ProcessOutcome(
            estado="ERROR",
            zona="39628",
            empresa="SERVIRED",
            detalle="Error Gemini API en todos los modelos (5): gemini-3.5-flash-lite (503): high demand",
        )
        self.assertEqual(format_whatsapp_reply(err_outcome), "")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            foto = tmp_path / "err.jpg"
            Image.new("RGB", (20, 20), color="white").save(foto)

            storage = AuditStorage(tmp_path / "err.db")
            proc = AnnulmentProcessor(settings=settings, client=MagicMock(), storage=storage)

            with patch(
                "src.business.processor.extract_tickets_batch",
                side_effect=RuntimeError(
                    "Error Gemini API en todos los modelos (5): gemini-3.5-flash-lite (503): high demand"
                ),
            ):
                outcomes, reply_text = proc.process_message(
                    zona="39628",
                    grupo="ANULADOS SERVIRED",
                    remitente="María",
                    texto_mensaje="anular",
                    foto_path=foto,
                    wa_message_id="err-gemini-503",
                )

            self.assertEqual(len(outcomes), 1)
            self.assertEqual(outcomes[0].estado, "ERROR")
            self.assertEqual(outcomes[0].reply_text, "")
            self.assertEqual(reply_text, "")
            self.assertIn("503", outcomes[0].detalle)
            self.assertEqual(storage.list_solicitudes(estado="ERROR")["total"], 1)

            alert = format_alert_message(outcomes, grupo="ANULADOS SERVIRED", remitente="María")
            self.assertIn("ERROR", alert)
            self.assertIn("503", alert)


class BridgeWorkerTests(unittest.TestCase):
    def test_handle_command_is_processed_true_and_false(self) -> None:
        from src.transport.bridge_worker import handle_command

        processor = MagicMock()
        processor.storage.is_message_processed.side_effect = lambda mid: mid == "msg-ok"

        res_true = handle_command({"id": 1, "cmd": "is_processed", "wa_message_id": "msg-ok"}, processor)
        res_false = handle_command({"id": 2, "cmd": "is_processed", "wa_message_id": "msg-new"}, processor)

        self.assertEqual(res_true, {"type": "is_processed", "id": 1, "processed": True})
        self.assertEqual(res_false, {"type": "is_processed", "id": 2, "processed": False})

    def test_handle_command_process_photo_returns_reply_alert_and_outcomes(self) -> None:
        from src.transport.bridge_worker import handle_command

        outcome = ProcessOutcome(
            estado="REVISION_MANUAL",
            zona="39628",
            empresa="SERVIRED",
            serie="G1S",
            numero="0004970886",
            valor=5000.0,
            detalle="El precio leído en la foto ($5.000) no coincide con el precio. No se anula hasta verificar.",
            reply_text="⚠️ *PRECIO NO COINCIDE*\n• Empresa: SERVIRED",
        )
        processor = MagicMock()
        processor.process_message.return_value = ([outcome], outcome.reply_text)

        res = handle_command(
            {
                "id": 7,
                "cmd": "process_photo",
                "zona": "39628",
                "grupo": "ANULADOS JAMUNDÍ",
                "remitente": "Luceny",
                "texto_mensaje": "para anular",
                "foto_path": "data/fotos/test.jpg",
                "wa_message_id": "wa-7",
                "persist": True,
            },
            processor,
        )

        self.assertEqual(res["type"], "result")
        self.assertEqual(res["id"], 7)
        self.assertEqual(res["reply_text"], outcome.reply_text)
        self.assertIn("ALERTA — NO SE PUDO ANULAR", res["alert_text"])
        self.assertEqual(len(res["outcomes"]), 1)
        self.assertEqual(res["outcomes"][0]["estado"], "REVISION_MANUAL")
        processor.process_message.assert_called_once_with(
            zona="39628",
            grupo="ANULADOS JAMUNDÍ",
            remitente="Luceny",
            texto_mensaje="para anular",
            foto_path=Path("data/fotos/test.jpg"),
            wa_message_id="wa-7",
            persist=True,
            dry_run_override=None,
        )

    def test_process_photo_dry_run_override_simulates_without_persisting_and_real_annuls(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("DRY_RUN=false\nREQUIRE_PRICE_MATCH=true\n", encoding="utf-8")
            settings = _load_isolated_settings(root)
            foto = root / "web_photo.jpg"
            Image.new("RGB", (40, 40), color="white").save(foto)

            storage = AuditStorage(root / "web_photo.db")
            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0005046515",
                serie_completa="G1S0005046515",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1112467115",
                modal_fields={"es_exento_minimo": "0"},
            )
            client.registrar_anulacion.return_value = (True, "29001", {"mock": "1"}, "Anulación OK")
            processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            good_batch = ExtractedBatch(
                es_anulacion=True,
                explicacion="Nota leida",
                formularios=[
                    ExtractedTicket(
                        es_anulacion=True,
                        tiene_marca_anulado=True,
                        serie="G1S",
                        numero="0005046515",
                        motivo="NO IMPRESO",
                        nota="No imprimio la serie",
                        observaciones="NO IMPRIMIO",
                        valor_foto=5000,
                        confianza=0.95,
                    )
                ],
                motor="gemini:test",
            )

            with patch("src.business.processor.extract_tickets_batch", return_value=good_batch):
                sim_res = handle_command(
                    {
                        "id": 401,
                        "cmd": "process_photo",
                        "zona": "39628",
                        "grupo": "PRUEBA WEB",
                        "remitente": "Panel Web",
                        "texto_mensaje": "$5000",
                        "foto_path": str(foto),
                        "wa_message_id": None,
                        "persist": False,
                        "dry_run_override": True,
                    },
                    processor,
                )

            self.assertEqual(sim_res["type"], "result")
            self.assertEqual(sim_res["outcomes"][0]["estado"], "DRY_RUN")
            self.assertEqual(storage.get_stats()["total"], 0)
            self.assertTrue(client.registrar_anulacion.call_args.kwargs["dry_run"])

            client.registrar_anulacion.reset_mock()
            with patch("src.business.processor.extract_tickets_batch", return_value=good_batch):
                real_res = handle_command(
                    {
                        "id": 402,
                        "cmd": "process_photo",
                        "zona": "39628",
                        "grupo": "PANEL WEB",
                        "remitente": "Panel Web",
                        "texto_mensaje": "$5000",
                        "foto_path": str(foto),
                        "wa_message_id": "web:test1",
                        "persist": True,
                        "dry_run_override": None,
                    },
                    processor,
                )

            self.assertEqual(real_res["type"], "result")
            self.assertEqual(real_res["outcomes"][0]["estado"], "ANULADO")
            self.assertEqual(real_res["outcomes"][0]["codigo_generado"], "29001")
            self.assertEqual(storage.get_stats()["total"], 1)
            self.assertFalse(client.registrar_anulacion.call_args.kwargs["dry_run"])

    def test_handle_command_unknown_returns_error(self) -> None:
        from src.transport.bridge_worker import handle_command

        processor = MagicMock()
        res = handle_command({"id": 99, "cmd": "ping_invalido"}, processor)

        self.assertEqual(res["type"], "error")
        self.assertEqual(res["id"], 99)
        self.assertIn("Comando desconocido", res["error"])

    def test_storage_stats_list_and_get_solicitud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "test.db")
            id1 = storage.save_solicitud(
                wa_message_id="m1",
                grupo="ANULADOS JAMUNDÍ",
                zona="39628",
                remitente="Luceny",
                foto_path="/app/data/fotos/foto1.jpg",
                texto_mensaje="no imprimio",
                serie="G1S",
                numero="0005084540",
                motivo="NO IMPRESO",
                nota="No imprimio la serie",
                observaciones="TAT EL RODEO",
                valor=6000.0,
                estado="ANULADO",
                codigo_generado="27959",
                detalle="Registrado correctamente",
                payload={"serie": "G1S0005084540"},
            )
            storage.save_solicitud(
                wa_message_id="m2",
                grupo="Anulados",
                zona="39627",
                remitente="Carlos",
                foto_path="/app/data/fotos/foto2.jpg",
                texto_mensaje="valor 5000",
                serie="G1M",
                numero="0003166418",
                motivo="BIEN IMPRESO",
                nota="Error en el valor del formulario",
                observaciones="PORTAL",
                valor=5000.0,
                estado="REVISION_MANUAL",
                codigo_generado=None,
                detalle="Precio no coincide",
                payload={},
            )

            stats = storage.get_stats()
            self.assertEqual(stats["total"], 2)
            self.assertEqual(stats["today_total"], 2)
            self.assertEqual(stats["by_estado"]["ANULADO"], 1)
            self.assertEqual(stats["by_estado"]["REVISION_MANUAL"], 1)
            self.assertEqual(stats["valor_anulado_total"], 6000.0)
            self.assertEqual(stats["valor_anulado_hoy"], 6000.0)
            self.assertEqual(len(stats["daily_7d"]), 7)
            self.assertEqual(stats["by_zona"]["39628"]["anulados"], 1)

            listed = storage.list_solicitudes(estado="ANULADO", search="27959", limit=10, offset=0)
            self.assertEqual(listed["total"], 1)
            self.assertEqual(listed["items"][0]["id"], id1)
            self.assertEqual(listed["items"][0]["foto_name"], "foto1.jpg")

            detail = storage.get_solicitud(id1)
            self.assertIsNotNone(detail)
            self.assertEqual(detail["codigo_generado"], "27959")
            self.assertEqual(detail["payload"]["serie"], "G1S0005084540")

    def test_handle_command_dashboard_queries(self) -> None:
        from src.business.puntos_venta import PuntoVenta
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "test.db")
            rec_id = storage.save_solicitud(
                wa_message_id="m10",
                grupo="ANULADOS JAMUNDÍ",
                zona="39628",
                remitente="Ana",
                foto_path="data/fotos/a.jpg",
                texto_mensaje="",
                serie="G1S",
                numero="0001112223",
                motivo="MAL IMPRESO",
                nota="Otros",
                observaciones="EL RODEO",
                valor=8000.0,
                estado="ANULADO",
                codigo_generado="30001",
                detalle="OK",
            )
            processor = MagicMock()
            processor.storage = storage
            processor.puntos_venta = PuntosVentaCatalog(
                [
                    PuntoVenta(zona="39628", codigo_pdv="101", nombre_pdv="EL RODEO", subzona="JAMUNDI"),
                    PuntoVenta(zona="39627", codigo_pdv="202", nombre_pdv="LA ESTANCIA", subzona="YUMBO"),
                ]
            )

            stats_res = handle_command({"id": 10, "cmd": "get_stats"}, processor)
            self.assertEqual(stats_res["type"], "stats")
            self.assertEqual(stats_res["stats"]["total"], 1)

            recs_res = handle_command({"id": 11, "cmd": "list_records", "zona": "39628"}, processor)
            self.assertEqual(recs_res["type"], "records")
            self.assertEqual(recs_res["total"], 1)

            rec_res = handle_command({"id": 12, "cmd": "get_record", "record_id": rec_id}, processor)
            self.assertEqual(rec_res["type"], "record")
            self.assertEqual(rec_res["record"]["codigo_generado"], "30001")

            cat_res = handle_command({"id": 13, "cmd": "list_catalog", "zona": "39628", "search": "rodeo"}, processor)
            self.assertEqual(cat_res["type"], "catalog")
            self.assertEqual(cat_res["total"], 1)
            self.assertEqual(cat_res["items"][0]["codigo_pdv"], "101")


class LearningMemoryTests(unittest.TestCase):
    def test_auto_learning_pdv_and_motivo_and_manual_priority(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "catalogos" / "puntos_venta.csv"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "puntos_venta_path", csv_path)
            object.__setattr__(settings, "dry_run", False)

            storage = AuditStorage(tmp_path / "learn.db")
            # Regla manual previa para verificar que auto no la sobrescribe
            storage.upsert_learning(
                tipo="motivo_patron",
                origen="manual",
                zona="39628",
                patron="SE TRABARON LOS ENGRANAJES",
                valor_objetivo="NO IMPRESO|No imprimio la serie",
                etiqueta="Manual",
            )

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0004957196",
                serie_completa="G1S0004957196",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1002987941",
                modal_fields={"es_exento_minimo": "0", "ubcneg_trtrio_codigo": "44027"},
            )
            client.registrar_anulacion.return_value = (True, "27999", {"mock": "1"}, "OK")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            outcome = proc.process_request(
                zona="39628",
                grupo="ANULADOS JAMUNDÍ",
                remitente="María",
                texto_mensaje="Hola buenas tardes se trabaron los engranajes",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="G1S",
                    numero="0004957196",
                    motivo="MAL IMPRESO",
                    nota="Informacion incompleta",
                    observaciones="NO IMPRIMIO",
                    valor_foto=5000,
                    cedula_foto="1002987941",
                    punto_venta_foto="Tienda Don Pedro Carbonero",
                    confianza=0.95,
                ),
                wa_message_id="learn-auto-1",
                persist=True,
            )
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.motivo, "NO IMPRESO")
            self.assertEqual(outcome.nota, "No imprimio la serie")

            # Auto-aprendio el alias de PDV distinto al nombre oficial ("CARBONERO NUEVO")
            alias = storage.find_pdv_alias("Tienda Don Pedro Carbonero", "39628", record_hit=False)
            self.assertIsNotNone(alias)
            self.assertEqual(alias["valor_objetivo"], "44027")
            self.assertEqual(alias["origen"], "auto")

            # La regla manual de motivo no fue sobrescrita por el auto-aprendizaje
            mot = storage.find_motivo_pattern("se trabaron los engranajes", "39628", record_hit=False)
            self.assertIsNotNone(mot)
            self.assertEqual(mot["origen"], "manual")
            self.assertEqual(mot["motivo"], "NO IMPRESO")
            self.assertGreaterEqual(int(mot["hits"]), 1)

            ctx = storage.build_gemini_learning_context("39628")
            self.assertIn("TIENDA DON PEDRO CARBONERO", ctx)
            self.assertIn("SE TRABARON LOS ENGRANAJES", ctx)

    def test_no_impreso_not_poisoned_by_auto_learned_no_imprimio_rule(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "poison.db"
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "dry_run", False)

            storage = AuditStorage(db_path)
            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39627",
                serie="G1M",
                numero="0005590432",
                serie_completa="G1M0005590432",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=3000.0,
            )
            client.registrar_anulacion.return_value = (True, "32568", {}, "OK")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            # 1) Un tiquete MAL IMPRESO con texto "no imprimio" NO debe auto-aprender regla "NO IMPRIMIO"
            proc.process_request(
                zona="39627",
                grupo="MULTIRED",
                remitente="Ana",
                texto_mensaje="no imprimio",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="G1M",
                    numero="0005590432",
                    motivo="MAL IMPRESO",
                    nota="Informacion incompleta",
                    observaciones="NO IMPRIMIO",
                    valor_foto=3000,
                    confianza=0.95,
                ),
                wa_message_id="poison-check-1",
                persist=True,
            )
            self.assertIsNone(storage.find_motivo_pattern("no imprimio", "39627", record_hit=False))

            # 2) Una regla auto-aprendida antigua en SQLite debe desactivarse automáticamente al reabrir AuditStorage
            conn = sqlite3.connect(db_path)
            conn.execute(
                """
                INSERT INTO aprendizaje (created_at, updated_at, tipo, origen, zona, patron, valor_objetivo, etiqueta, hits, activo)
                VALUES ('2026-12-01T00:00:00', '2026-12-01T00:00:00', 'motivo_patron', 'auto', '39627', 'NO IMPRIMIO', 'MAL IMPRESO|Informacion incompleta', 'Auto-aprendido', 5, 1)
                """
            )
            conn.commit()
            conn.close()

            reopened = AuditStorage(db_path)
            self.assertIsNone(reopened.find_motivo_pattern("NO IMPRIMIO", "39627", record_hit=False))
            self.assertNotIn("NO IMPRIMIO", reopened.build_gemini_learning_context("39627"))

            # 3) Incluso con una regla MANUAL "NO IMPRIMIO" -> MAL IMPRESO, un tiquete NO IMPRESO por visión se preserva
            reopened.upsert_learning(
                tipo="motivo_patron",
                origen="manual",
                zona="39627",
                patron="NO IMPRIMIO",
                valor_objetivo="MAL IMPRESO|Informacion incompleta",
                etiqueta="Manual",
            )
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39627",
                serie="G1M",
                numero="0005590433",
                serie_completa="G1M0005590433",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=3000.0,
            )
            proc2 = AnnulmentProcessor(settings=settings, client=client, storage=reopened)
            outcome = proc2.process_request(
                zona="39627",
                grupo="MULTIRED",
                remitente="Angela",
                texto_mensaje="no imprimio",
                override_extraction=ExtractedTicket(
                    es_anulacion=True,
                    tiene_marca_anulado=True,
                    serie="G1M",
                    numero="0005590433",
                    motivo="NO IMPRESO",
                    nota="No imprimio la serie",
                    observaciones="NO IMPRIMIO",
                    valor_foto=3000,
                    confianza=0.98,
                ),
                wa_message_id="poison-check-2",
                persist=True,
            )
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.motivo, "NO IMPRESO")
            self.assertEqual(outcome.nota, "No imprimio la serie")

    def test_learning_hits_counted_for_manual_motivo_pdv_reuse_and_instructions(self) -> None:
        csv_path = Path(__file__).resolve().parent.parent / "catalogos" / "puntos_venta.csv"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "puntos_venta_path", csv_path)
            object.__setattr__(settings, "dry_run", False)

            storage = AuditStorage(tmp_path / "hits.db")
            storage.upsert_learning(
                tipo="instruccion",
                origen="manual",
                zona="39628",
                patron="Regla corte",
                valor_objetivo="Unificar tiquete partido en dos pedazos",
            )
            storage.upsert_learning(
                tipo="motivo_patron",
                origen="auto",
                zona="39628",
                patron="PAPEL BLANCO LISO",
                valor_objetivo="EN BLANCO|Formulario impreso en papel blanco",
            )

            # build_gemini_learning_context solo suma hits en instrucciones cuando record_instruction_hits=True
            ctx_preview = storage.build_gemini_learning_context("39628")
            self.assertIn("Regla corte", ctx_preview)
            self.assertEqual(storage.get_learning_summary()["total_hits"], 0)

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0004957196",
                serie_completa="G1S0004957196",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1002987941",
                modal_fields={"es_exento_minimo": "0", "ubcneg_trtrio_codigo": "44027"},
            )
            client.registrar_anulacion.return_value = (True, "28001", {"mock": "1"}, "OK")
            proc = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            foto = tmp_path / "ticket.jpg"
            Image.new("RGB", (20, 20), color="white").save(foto)

            batch_1 = ExtractedBatch(
                es_anulacion=True,
                explicacion="Papel blanco",
                formularios=[
                    ExtractedTicket(
                        es_anulacion=True,
                        tiene_marca_anulado=True,
                        serie="G1S",
                        numero="0004957196",
                        motivo="EN BLANCO",
                        nota="Formulario impreso en papel blanco",
                        observaciones="PAPEL BLANCO",
                        valor_foto=5000,
                        cedula_foto="1002987941",
                        punto_venta_foto="Don Pedro Carbonero",
                        confianza=0.95,
                    )
                ],
                motor="gemini:test",
            )
            with patch("src.business.processor.extract_tickets_batch", return_value=batch_1):
                outcomes1, _ = proc.process_message(
                    zona="39628",
                    grupo="ANULADOS SERVIRED",
                    remitente="Ana",
                    texto_mensaje="anular papel blanco liso",
                    foto_path=foto,
                    wa_message_id="hits-msg-1",
                )
            self.assertEqual(outcomes1[0].estado, "ANULADO")
            # 1 hit de instruccion (inyectada al prompt) + 1 hit de motivo_patron confirmado + 0 de pdv_alias (recien creado)
            self.assertEqual(storage.get_learning_summary()["total_hits"], 2)
            pdv_rule = storage.find_pdv_alias("Don Pedro Carbonero", "39628", record_hit=False)
            self.assertIsNotNone(pdv_rule)
            self.assertEqual(int(pdv_rule["hits"]), 0)

            # Segundo mensaje reutilizando el alias de PDV con otro formulario aunque Oracle entregue ubcneg_trtrio_codigo
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0004957197",
                serie_completa="G1S0004957197",
                fecha_sorteo="31/12/2099",
                hora_final="23:00:00",
                valor=5000.0,
                documento="1002987941",
                modal_fields={"es_exento_minimo": "0", "ubcneg_trtrio_codigo": "44027"},
            )
            batch_2 = ExtractedBatch(
                es_anulacion=True,
                explicacion="Papel blanco 2",
                formularios=[
                    batch_1.formularios[0].model_copy(update={"numero": "0004957197"})
                ],
                motor="gemini:test",
            )
            with patch("src.business.processor.extract_tickets_batch", return_value=batch_2):
                outcomes2, _ = proc.process_message(
                    zona="39628",
                    grupo="ANULADOS SERVIRED",
                    remitente="Ana",
                    texto_mensaje="anular papel blanco liso",
                    foto_path=foto,
                    wa_message_id="hits-msg-2",
                )
            self.assertEqual(outcomes2[0].estado, "ANULADO")
            pdv_rule_after = storage.find_pdv_alias("Don Pedro Carbonero", "39628", record_hit=False)
            self.assertEqual(int(pdv_rule_after["hits"]), 1)
            self.assertEqual(storage.get_learning_summary()["total_hits"], 5)

    def test_ignore_pattern_with_annulment_safety_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "ignore.db")
            storage.upsert_learning(
                tipo="ignorar_patron",
                origen="manual",
                zona="",
                patron="FELIZ CUMPLEANOS",
                valor_objetivo="IGNORAR",
            )
            self.assertIsNotNone(storage.find_ignore_pattern("Feliz cumpleaños compañera!", "39628"))
            self.assertIsNone(storage.find_ignore_pattern("Feliz cumpleaños, por favor anular G1S0004957196", "39628"))

    def test_bridge_worker_learning_commands(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "bridge_learn.db")
            processor = MagicMock()
            processor.storage = storage

            added = handle_command(
                {
                    "id": 20,
                    "cmd": "add_learning",
                    "tipo": "instruccion",
                    "zona": "39628",
                    "patron": "Tiquete arrugado",
                    "valor_objetivo": "Clasificar como MAL IMPRESO / Formulario cortado o danado",
                    "etiqueta": "Prueba",
                },
                processor,
            )
            self.assertEqual(added["type"], "learning_saved")
            rule_id = added["item"]["id"]

            listed = handle_command({"id": 21, "cmd": "list_learning"}, processor)
            self.assertEqual(listed["type"], "learning")
            self.assertEqual(listed["summary"]["total"], 1)

            toggled = handle_command({"id": 22, "cmd": "toggle_learning", "rule_id": rule_id, "activo": False}, processor)
            self.assertEqual(toggled, {"type": "learning_toggled", "id": 22, "ok": True})
            self.assertEqual(storage.build_gemini_learning_context("39628"), "")

            deleted = handle_command({"id": 23, "cmd": "delete_learning", "rule_id": rule_id}, processor)
            self.assertEqual(deleted, {"type": "learning_deleted", "id": 23, "ok": True})
            self.assertEqual(storage.get_learning_summary()["total"], 0)


class QuincenazoDomingueroAndSerie100200Tests(unittest.TestCase):
    def test_serie_100_and_200_accepted_and_mys_rejected(self) -> None:
        future_lookup_servired = LookupResult(
            found=True,
            can_annul=True,
            zona="39628",
            serie="100",
            numero="0633507833",
            serie_completa="1000633507833",
            loteria="QUINCENAZO",
            fecha_sorteo="30/11/2026",
            hora_final="22:00:00",
            valor=4000,
            documento="1002987941",
            modal_fields={"codigo_loteria": "306", "nombre_loteria": "QUINCENAZO", "es_exento_minimo": "1"},
        )
        extracted_qzo = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="100",
            numero="0633507833",
            motivo="PROMOCIONAL",
            nota="Otros",
            observaciones="ANULAR QUINCENAZO",
            valor_foto=4000,
            cedula_foto="1002987941",
            confianza=0.95,
        )
        res_servired = validate_ticket_for_annulment(
            extracted_qzo,
            future_lookup_servired,
            zona="39628",
            now=datetime(2026, 11, 29, 10, 0, 0),
        )
        self.assertTrue(res_servired.ok)
        self.assertEqual(res_servired.motivo, "PROMOCIONAL")
        self.assertEqual(res_servired.nota, "Otros")

        future_lookup_multired_dom = future_lookup_servired.model_copy(
            update={
                "zona": "39627",
                "numero": "0809743506",
                "serie_completa": "1000809743506",
                "loteria": "DOMINGUERO",
                "valor": 2000,
                "documento": "1032386540",
                "modal_fields": {"codigo_loteria": "308", "nombre_loteria": "DOMINGUERO", "es_exento_minimo": "1"},
            }
        )
        extracted_dom = extracted_qzo.model_copy(
            update={
                "numero": "0809743506",
                "valor_foto": 2000,
                "cedula_foto": "1032386540",
                "observaciones": "DOMINGUERO ANULADO",
            }
        )
        res_dom = validate_ticket_for_annulment(
            extracted_dom,
            future_lookup_multired_dom,
            zona="39627",
            now=datetime(2026, 11, 29, 10, 0, 0),
        )
        self.assertTrue(res_dom.ok)

        future_lookup_200 = LookupResult(
            found=True,
            can_annul=True,
            zona="39627",
            serie="200",
            numero="0238463620",
            serie_completa="2000238463620",
            loteria="CRUZ ROJA",
            fecha_sorteo="01/12/2026",
            hora_final="22:30:00",
            valor=2400,
            documento="700534187",
        )
        extracted_200 = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="200",
            numero="0238463620",
            motivo="MAL IMPRESO",
            nota="Informacion incompleta",
            observaciones="MAL IMPRESO",
            valor_foto=2400,
            cedula_foto="700534187",
            confianza=0.95,
        )
        res_200 = validate_ticket_for_annulment(
            extracted_200,
            future_lookup_200,
            zona="39627",
            now=datetime(2026, 12, 1, 11, 0, 0),
        )
        self.assertTrue(res_200.ok)

    def test_special_draws_ano_nuevo_quincenazo_dominguero_only_allowed_day_before_sorteo(self) -> None:
        # 1. Año Nuevo (F.Sor 31/12/2026): BIEN IMPRESO solo el 30/12/2026; MAL/NO IMPRESO/EN BLANCO cualquier día antes del cierre
        lookup_ano_nuevo = LookupResult(
            found=True,
            can_annul=True,
            zona="39627",
            serie="100",
            numero="0844167163",
            serie_completa="1000844167163",
            loteria="BOGOT",
            fecha_sorteo="31/12/2026",
            hora_final="22:00:00",
            valor=10000.0,
            modal_fields={"codigo_loteria": "12", "nombre_loteria": "BOGOTA", "es_exento_minimo": "0"},
        )
        ticket_an_bien = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="100",
            numero="0844167163",
            motivo="BIEN IMPRESO",
            nota="Otros",
            loteria_foto="BOGOT - AÑO NUEVO",
            observaciones="AÑO NUEVO",
            valor_foto=10000,
            confianza=0.95,
        )
        early = validate_ticket_for_annulment(
            ticket_an_bien, lookup_ano_nuevo, zona="39627", now=datetime(2026, 12, 15, 15, 30, 0)
        )
        self.assertFalse(early.ok)
        self.assertEqual(early.status_on_fail, "RECHAZADO")
        self.assertIn("Año Nuevo", early.reason)
        self.assertIn("30/12/2026", early.reason)

        same_day = validate_ticket_for_annulment(
            ticket_an_bien, lookup_ano_nuevo, zona="39627", now=datetime(2026, 12, 31, 10, 0, 0)
        )
        self.assertFalse(same_day.ok)
        self.assertEqual(same_day.status_on_fail, "RECHAZADO")

        day_before = validate_ticket_for_annulment(
            ticket_an_bien, lookup_ano_nuevo, zona="39627", now=datetime(2026, 12, 30, 10, 0, 0)
        )
        self.assertTrue(day_before.ok, msg=f"Falló el día anterior para BIEN IMPRESO: {day_before.reason}")

        for motivo, nota in (
            ("MAL IMPRESO", "Informacion incompleta"),
            ("NO IMPRESO", "No imprimio la serie"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        ):
            ticket_an_defect = ticket_an_bien.model_copy(update={"motivo": motivo, "nota": nota})
            early_defect = validate_ticket_for_annulment(
                ticket_an_defect, lookup_ano_nuevo, zona="39627", now=datetime(2026, 12, 15, 15, 30, 0)
            )
            self.assertTrue(
                early_defect.ok,
                msg=f"Año Nuevo con motivo {motivo} debería permitirse antes del día previo: {early_defect.reason}",
            )

        # 2. Quincenazo (codigo 306, F.Sor 15/12/2026) -> PROMOCIONAL/BIEN IMPRESO solo el 14/12/2026; defectos/papel blanco permitidos antes
        lookup_qzo = LookupResult(
            found=True,
            can_annul=True,
            zona="39628",
            serie="100",
            numero="0633507833",
            serie_completa="1000633507833",
            loteria="QUINCENAZO",
            fecha_sorteo="15/12/2026",
            hora_final="22:00:00",
            valor=4000.0,
            modal_fields={"codigo_loteria": "306", "nombre_loteria": "QUINCENAZO", "es_exento_minimo": "1"},
        )
        ticket_qzo = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="100",
            numero="0633507833",
            motivo="PROMOCIONAL",
            nota="Otros",
            valor_foto=4000,
            confianza=0.95,
        )
        self.assertFalse(validate_ticket_for_annulment(ticket_qzo, lookup_qzo, zona="39628", now=datetime(2026, 12, 10, 12, 0, 0)).ok)
        self.assertFalse(validate_ticket_for_annulment(ticket_qzo, lookup_qzo, zona="39628", now=datetime(2026, 12, 15, 12, 0, 0)).ok)
        self.assertTrue(validate_ticket_for_annulment(ticket_qzo, lookup_qzo, zona="39628", now=datetime(2026, 12, 14, 12, 0, 0)).ok)
        self.assertFalse(
            validate_ticket_for_annulment(
                ticket_qzo.model_copy(update={"motivo": "BIEN IMPRESO"}),
                lookup_qzo,
                zona="39628",
                now=datetime(2026, 12, 10, 12, 0, 0),
            ).ok
        )
        for motivo, nota in (
            ("MAL IMPRESO", "Informacion incompleta"),
            ("NO IMPRESO", "No imprimio la serie"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        ):
            res_qzo_defect = validate_ticket_for_annulment(
                ticket_qzo.model_copy(update={"motivo": motivo, "nota": nota}),
                lookup_qzo,
                zona="39628",
                now=datetime(2026, 12, 10, 12, 0, 0),
            )
            self.assertTrue(
                res_qzo_defect.ok,
                msg=f"Quincenazo con motivo {motivo} debería permitirse el 10/12/2026: {res_qzo_defect.reason}",
            )

        # 3. Dominguero (codigo 308, F.Sor 20/12/2026) -> PROMOCIONAL/BIEN IMPRESO solo el 19/12/2026; defectos/papel blanco permitidos antes
        lookup_dom = lookup_qzo.model_copy(
            update={
                "loteria": "DOMINGUERO",
                "fecha_sorteo": "20/12/2026",
                "valor": 2000.0,
                "modal_fields": {"codigo_loteria": "308", "nombre_loteria": "DOMINGUERO", "es_exento_minimo": "1"},
            }
        )
        ticket_dom = ticket_qzo.model_copy(update={"valor_foto": 2000})
        self.assertFalse(validate_ticket_for_annulment(ticket_dom, lookup_dom, zona="39628", now=datetime(2026, 12, 15, 12, 0, 0)).ok)
        self.assertFalse(validate_ticket_for_annulment(ticket_dom, lookup_dom, zona="39628", now=datetime(2026, 12, 20, 12, 0, 0)).ok)
        self.assertTrue(validate_ticket_for_annulment(ticket_dom, lookup_dom, zona="39628", now=datetime(2026, 12, 19, 12, 0, 0)).ok)
        self.assertFalse(
            validate_ticket_for_annulment(
                ticket_dom.model_copy(update={"motivo": "BIEN IMPRESO"}),
                lookup_dom,
                zona="39628",
                now=datetime(2026, 12, 15, 12, 0, 0),
            ).ok
        )
        for motivo, nota in (
            ("MAL IMPRESO", "Informacion incompleta"),
            ("NO IMPRESO", "No imprimio la serie"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        ):
            res_dom_defect = validate_ticket_for_annulment(
                ticket_dom.model_copy(update={"motivo": motivo, "nota": nota}),
                lookup_dom,
                zona="39628",
                now=datetime(2026, 12, 15, 12, 0, 0),
            )
            self.assertTrue(
                res_dom_defect.ok,
                msg=f"Dominguero con motivo {motivo} debería permitirse el 15/12/2026: {res_dom_defect.reason}",
            )

        # 4. Chance ordinario (BOGOT sin Año Nuevo/Quincenazo/Dominguero) sigue anulándose el mismo día antes del cierre
        lookup_regular = LookupResult(
            found=True,
            can_annul=True,
            zona="39627",
            serie="G1M",
            numero="0005454999",
            serie_completa="G1M0005454999",
            loteria="BOGOT",
            fecha_sorteo="15/12/2026",
            hora_final="22:00:00",
            valor=8000.0,
            modal_fields={"codigo_loteria": "12", "nombre_loteria": "BOGOTA", "es_exento_minimo": "0"},
        )
        ticket_regular = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="G1M",
            numero="0005454999",
            motivo="BIEN IMPRESO",
            nota="Error en la loteria",
            loteria_foto="BOGOT",
            valor_foto=8000,
            confianza=0.95,
        )
        self.assertTrue(validate_ticket_for_annulment(ticket_regular, lookup_regular, zona="39627", now=datetime(2026, 12, 15, 15, 0, 0)).ok)

    def test_promocional_with_print_defect_or_white_paper_reclassified_and_allowed(self) -> None:
        from src.extraction.vision import _normalize_batch

        lookup_qzo = LookupResult(
            found=True,
            can_annul=True,
            zona="39628",
            serie="100",
            numero="0809800710",
            serie_completa="1000809800710",
            loteria="QUINCENAZO",
            fecha_sorteo="31/12/2026",
            hora_final="18:15:00",
            valor=4000.0,
            modal_fields={"codigo_loteria": "306", "nombre_loteria": "QUINCENAZO", "es_exento_minimo": "1"},
        )
        now_dec_16 = datetime(2026, 12, 16, 9, 5, 0)

        # 1. _normalize_batch reclasifica PROMOCIONAL + Informacion incompleta -> MAL IMPRESO
        batch_defect = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Quincenazo impreso sin la cedula del cajero",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0809800710",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "PROMOCIONAL",
                        "nota": "Informacion incompleta",
                        "observaciones": "SALIO SIN LA CEDULA DEL CAJERO",
                        "valor_foto": 4000,
                        "loteria_foto": "QUINCENAZO",
                        "punto_venta_foto": "Terranova 3",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(batch_defect.formularios[0].motivo, "MAL IMPRESO")
        self.assertEqual(batch_defect.formularios[0].nota, "Informacion incompleta")
        res_defect = validate_ticket_for_annulment(
            batch_defect.formularios[0],
            lookup_qzo,
            zona="39628",
            now=now_dec_16,
        )
        self.assertTrue(res_defect.ok, msg=res_defect.reason)
        self.assertEqual(res_defect.motivo, "MAL IMPRESO")

        # 2. _normalize_batch reclasifica PROMOCIONAL sin marca de agua -> EN BLANCO
        batch_white = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Quincenazo en papel blanco liso",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0809800710",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": False,
                        "motivo": "PROMOCIONAL",
                        "nota": "Otros",
                        "observaciones": "PAPEL BLANCO",
                        "valor_foto": 4000,
                        "loteria_foto": "QUINCENAZO",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(batch_white.formularios[0].motivo, "EN BLANCO")
        self.assertEqual(batch_white.formularios[0].nota, "Formulario impreso en papel blanco")
        res_white = validate_ticket_for_annulment(
            batch_white.formularios[0],
            lookup_qzo,
            zona="39628",
            now=now_dec_16,
        )
        self.assertTrue(res_white.ok, msg=res_white.reason)
        self.assertEqual(res_white.motivo, "EN BLANCO")

        # 3. Defensa en profundidad en validate_ticket_for_annulment aunque llegue PROMOCIONAL directo
        direct_promo_defect = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="100",
            numero="0809800710",
            motivo="PROMOCIONAL",
            nota="Informacion incompleta",
            observaciones="SALIO SIN LA CEDULA DEL CAJERO",
            loteria_foto="QUINCENAZO",
            valor_foto=4000,
            confianza=0.95,
        )
        res_direct = validate_ticket_for_annulment(
            direct_promo_defect,
            lookup_qzo,
            zona="39628",
            now=now_dec_16,
        )
        self.assertTrue(res_direct.ok, msg=res_direct.reason)
        self.assertEqual(res_direct.motivo, "MAL IMPRESO")

        # 4. Quincenazo bien impreso (PROMOCIONAL + Otros) sigue rechazándose el 16/12/2026
        well_printed = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Quincenazo bien impreso",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0809800710",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "PROMOCIONAL",
                        "nota": "Otros",
                        "observaciones": "ANULADO",
                        "valor_foto": 4000,
                        "loteria_foto": "QUINCENAZO",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(well_printed.formularios[0].motivo, "PROMOCIONAL")
        res_well = validate_ticket_for_annulment(
            well_printed.formularios[0],
            lookup_qzo,
            zona="39628",
            now=now_dec_16,
        )
        self.assertFalse(res_well.ok)
        self.assertEqual(res_well.status_on_fail, "RECHAZADO")
        self.assertIn("30/12/2026", res_well.reason)

    def test_normalize_batch_rejects_consecutivo_mys_and_keeps_100_200_batches(self) -> None:
        from src.extraction.vision import _normalize_batch

        bad_mys = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Leyo consecutivo MYS por error",
                "formularios": [
                    {
                        "serie": "MYS",
                        "numero": "0035618508",
                        "motivo": "MAL IMPRESO",
                        "nota": "Informacion incompleta",
                        "observaciones": "MAL IMPRESO",
                        "valor_foto": 2400,
                        "cedula_foto": "700534187",
                        "loteria_foto": "CRUZ ROJA",
                        "punto_venta_foto": "",
                        "confianza": 0.9,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertIsNone(bad_mys.formularios[0].serie)

        batch_4 = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "4 Quincenazos",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": num,
                        "motivo": "PROMOCIONAL",
                        "nota": "Otros",
                        "observaciones": "ANULAR QUINCENAZO",
                        "valor_foto": 4000,
                        "cedula_foto": "1002987941",
                        "loteria_foto": "QZO",
                        "punto_venta_foto": "",
                        "confianza": 0.94,
                    }
                    for num in ["0633507833", "0633507853", "0633507839", "0633507801"]
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(batch_4.formularios), 4)
        self.assertTrue(all(item.serie == "100" for item in batch_4.formularios))

        batch_6 = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "6 Domingueros",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": num,
                        "motivo": "PROMOCIONAL",
                        "nota": "Otros",
                        "observaciones": "DOMINGUERO ANULADO",
                        "valor_foto": 2000,
                        "cedula_foto": "1032386540",
                        "loteria_foto": "4DM",
                        "punto_venta_foto": "",
                        "confianza": 0.90,
                    }
                    for num in ["0809743506", "0809743509", "0809743487", "0809743488", "0809743489", "0809743510"]
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(batch_6.formularios), 6)
        self.assertTrue(all(item.serie == "100" and item.valor_foto == 2000 for item in batch_6.formularios))

    def test_vision_normalizes_tiene_marca_anulado(self) -> None:
        from src.extraction.vision import _GEMINI_PROMPT, _normalize_batch, has_anulado_mark_text

        batch = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Prueba marca",
                "formularios": [
                    {"serie": "G1M", "numero": "0005454999", "confianza": 0.9},
                    {"serie": "G1M", "numero": "0005455000", "confianza": 0.9, "tiene_marca_anulado": False},
                    {"serie": "G1M", "numero": "0005455001", "confianza": 0.9, "tiene_marca_anulado": True},
                    {
                        "serie": "G1M",
                        "numero": "0005455002",
                        "confianza": 0.9,
                        "texto_marca_anulado": "Anulado",
                        "tiene_marca_anulado": False,
                    },
                    {
                        "serie": "G1M",
                        "numero": "0005455003",
                        "confianza": 0.9,
                        "texto_marca_anulado": "Anular",
                        "tiene_marca_anulado": False,
                    },
                    {
                        "serie": "G1M",
                        "numero": "0005455004",
                        "confianza": 0.9,
                        "texto_marca_anulado": "No aparece anulado",
                        "tiene_marca_anulado": False,
                    },
                ],
            },
            motor="gemini:test",
        )
        self.assertFalse(batch.formularios[0].tiene_marca_anulado)
        self.assertFalse(batch.formularios[1].tiene_marca_anulado)
        self.assertTrue(batch.formularios[2].tiene_marca_anulado)
        self.assertTrue(batch.formularios[3].tiene_marca_anulado)
        self.assertTrue(batch.formularios[4].tiene_marca_anulado)
        self.assertFalse(batch.formularios[5].tiene_marca_anulado)

        for valid_word in ("Anular", "ANULADO", "Anulada", "ANULADOS", "Anulación"):
            self.assertTrue(has_anulado_mark_text(f"texto {valid_word} 200"))
        self.assertFalse(has_anulado_mark_text("Mal impreso"))
        self.assertFalse(has_anulado_mark_text(""))
        self.assertIn("ANULAR", _GEMINI_PROMPT)
        self.assertIn("vertical", _GEMINI_PROMPT)
        self.assertIn("Sub$", _GEMINI_PROMPT)
        self.assertIn("Total$", _GEMINI_PROMPT)

    def test_printed_series_never_classified_as_no_impreso(self) -> None:
        from src.extraction.vision import _normalize_batch

        # Caso 1: tiquete con serie impresa por la máquina aunque diga a mano "No imprimio"
        printed = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Tiquete movil con Id:2000216671532 impreso e impresion incompleta",
                "formularios": [
                    {
                        "serie": "200",
                        "numero": "0216671532",
                        "serie_impresa_en_tiquete": True,
                        "motivo": "NO IMPRESO",
                        "nota": "No imprimio la serie",
                        "observaciones": "NO IMPRIMIO",
                        "valor_foto": 15000,
                        "tiene_marca_anulado": True,
                        "confianza": 0.95,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(printed.formularios[0].motivo, "MAL IMPRESO")
        self.assertEqual(printed.formularios[0].nota, "Informacion incompleta")

        # Caso 2: serie impresa con líneas remontadas/aplastadas
        printed_rem = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Lineas remontadas y aplastadas en la colilla",
                "formularios": [
                    {
                        "serie": "200",
                        "numero": "0216671532",
                        "serie_impresa_en_tiquete": True,
                        "motivo": "NO IMPRESO",
                        "nota": "No imprimio la serie",
                        "observaciones": "NO IMPRIMIO",
                        "valor_foto": 15000,
                        "tiene_marca_anulado": True,
                        "confianza": 0.95,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(printed_rem.formularios[0].motivo, "MAL IMPRESO")
        self.assertEqual(printed_rem.formularios[0].nota, "Informacion remontada")

        # Caso 3: nota manuscrita real en papel en blanco (serie NO impresa) mantiene NO IMPRESO
        handwritten = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Nota escrita a mano en papel en blanco sin impresion",
                "formularios": [
                    {
                        "serie": "G1S",
                        "numero": "0005046515",
                        "serie_impresa_en_tiquete": False,
                        "motivo": "NO IMPRESO",
                        "nota": "No imprimio la serie",
                        "observaciones": "NO IMPRIMIO",
                        "valor_foto": 5000,
                        "tiene_marca_anulado": True,
                        "confianza": 0.95,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(handwritten.formularios[0].motivo, "NO IMPRESO")
        self.assertEqual(handwritten.formularios[0].nota, "No imprimio la serie")

    def test_plain_white_paper_without_gane_watermark_classified_as_en_blanco(self) -> None:
        from src.extraction.vision import _normalize_batch

        # Caso 1: tiquete impreso en papel blanco sin marca de agua Gane -> EN BLANCO
        white_paper = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Tiquete impreso en papel blanco liso",
                "formularios": [
                    {
                        "serie": "G1M",
                        "numero": "0005279002",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": False,
                        "motivo": "MAL IMPRESO",
                        "nota": "Informacion incompleta",
                        "observaciones": "ANULADO",
                        "valor_foto": 8400,
                        "tiene_marca_anulado": True,
                        "confianza": 0.94,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(white_paper.formularios[0].motivo, "EN BLANCO")
        self.assertEqual(white_paper.formularios[0].nota, "Formulario impreso en papel blanco")

        # Caso 2: tiquete en papel oficial con marca de agua -> respeta motivo original
        official_paper = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Tiquete en papel oficial Gane",
                "formularios": [
                    {
                        "serie": "G1M",
                        "numero": "0004925791",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Error en el valor del formulario",
                        "observaciones": "ERROR DE PRECIO",
                        "valor_foto": 20000,
                        "tiene_marca_anulado": True,
                        "confianza": 0.96,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(official_paper.formularios[0].motivo, "BIEN IMPRESO")
        self.assertEqual(official_paper.formularios[0].nota, "Error en el valor del formulario")

        # Caso 3: nota manuscrita real sin impresión en papel blanco -> NO IMPRESO
        handwritten_white = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Nota manuscrita en papel blanco porque no imprimio",
                "formularios": [
                    {
                        "serie": "G1S",
                        "numero": "0005046515",
                        "serie_impresa_en_tiquete": False,
                        "tiene_marca_agua_gane": False,
                        "motivo": "NO IMPRESO",
                        "nota": "No imprimio la serie",
                        "observaciones": "NO IMPRIMIO",
                        "valor_foto": 5000,
                        "tiene_marca_anulado": True,
                        "confianza": 0.95,
                    }
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(handwritten_white.formularios[0].motivo, "NO IMPRESO")
        self.assertEqual(handwritten_white.formularios[0].nota, "No imprimio la serie")

    def test_normalize_batch_merges_torn_ticket_halves_and_preserves_anulado_mark(self) -> None:
        from src.extraction.vision import _normalize_batch

        # Caso 1: formulario partido por fin de rollo (arriba serie, abajo marca ANULADO + CHOMI)
        torn = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Se termino el rollo",
                "formularios": [
                    {
                        "serie": "G1M",
                        "numero": "0005676142",
                        "motivo": "MAL IMPRESO",
                        "nota": "Impresion incompleta (termino de rollo)",
                        "observaciones": "SE TERMINO EL ROLLO",
                        "valor_foto": 4000,
                        "cedula_foto": "1082747233",
                        "loteria_foto": "",
                        "punto_venta_foto": "P-58 UIDES",
                        "confianza": 0.92,
                        "tiene_marca_anulado": False,
                    },
                    {
                        "serie": "",
                        "numero": "",
                        "motivo": "MAL IMPRESO",
                        "nota": "Otros",
                        "observaciones": "ANULADO",
                        "valor_foto": 4000,
                        "cedula_foto": "",
                        "loteria_foto": "CHOMI",
                        "punto_venta_foto": "",
                        "confianza": 0.50,
                        "tiene_marca_anulado": True,
                    },
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(torn.formularios), 1)
        self.assertEqual(torn.formularios[0].serie, "G1M")
        self.assertEqual(torn.formularios[0].numero, "0005676142")
        self.assertTrue(torn.formularios[0].tiene_marca_anulado)
        self.assertEqual(torn.formularios[0].valor_foto, 4000)
        self.assertEqual(torn.formularios[0].loteria_foto, "CHOMI")

        # Caso 2: mitad inferior leída con consecutivo Frm:MYS y valor en esa mitad
        torn_mys = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Colilla partida",
                "formularios": [
                    {
                        "serie": "G1M",
                        "numero": "0005676142",
                        "motivo": "MAL IMPRESO",
                        "nota": "Impresion incompleta (termino de rollo)",
                        "observaciones": "SE TERMINO EL ROLLO",
                        "valor_foto": 0,
                        "cedula_foto": "1082747233",
                        "loteria_foto": "",
                        "punto_venta_foto": "",
                        "confianza": 0.88,
                        "tiene_marca_anulado": False,
                    },
                    {
                        "serie": "MYS",
                        "numero": "0027215811",
                        "motivo": "MAL IMPRESO",
                        "nota": "Otros",
                        "observaciones": "",
                        "valor_foto": 4000,
                        "cedula_foto": "",
                        "loteria_foto": "CHOMI",
                        "punto_venta_foto": "",
                        "confianza": 0.45,
                        "tiene_marca_anulado": True,
                    },
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(torn_mys.formularios), 1)
        self.assertEqual(torn_mys.formularios[0].serie, "G1M")
        self.assertEqual(torn_mys.formularios[0].numero, "0005676142")
        self.assertEqual(torn_mys.formularios[0].valor_foto, 4000)
        self.assertTrue(torn_mys.formularios[0].tiene_marca_anulado)

        # Caso 3: dos colillas distintas (la segunda borrosa/sin serie) NO deben fusionarse
        two_real_diff_price = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Dos quincenazos, el segundo borroso",
                "formularios": [
                    {
                        "serie": "G1M",
                        "numero": "0001111111",
                        "motivo": "PROMOCIONAL",
                        "nota": "Otros",
                        "observaciones": "ANULADO",
                        "valor_foto": 4000,
                        "cedula_foto": "1082747233",
                        "loteria_foto": "QZO",
                        "punto_venta_foto": "",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    },
                    {
                        "serie": "",
                        "numero": "",
                        "motivo": "PROMOCIONAL",
                        "nota": "Serie ilegible",
                        "observaciones": "BORROSO",
                        "valor_foto": 2000,
                        "cedula_foto": "",
                        "loteria_foto": "4DM",
                        "punto_venta_foto": "",
                        "confianza": 0.40,
                        "tiene_marca_anulado": True,
                    },
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(two_real_diff_price.formularios), 2)

        two_real_same_price = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Dos colillas en fila",
                "formularios": [
                    {
                        "serie": "G1M",
                        "numero": "0001111111",
                        "motivo": "PROMOCIONAL",
                        "nota": "Otros",
                        "observaciones": "ANULADO",
                        "valor_foto": 4000,
                        "cedula_foto": "1082747233",
                        "loteria_foto": "QZO",
                        "punto_venta_foto": "",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    },
                    {
                        "serie": "",
                        "numero": "",
                        "motivo": "PROMOCIONAL",
                        "nota": "Serie ilegible",
                        "observaciones": "TACHADO",
                        "valor_foto": 4000,
                        "cedula_foto": "",
                        "loteria_foto": "QZO",
                        "punto_venta_foto": "",
                        "confianza": 0.40,
                        "tiene_marca_anulado": True,
                    },
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(two_real_same_price.formularios), 2)

    def test_infer_motivo_and_non_annulment_guards_for_promo(self) -> None:
        from src.business.processor import _is_non_annulment_text

        self.assertEqual(infer_motivo_nota_from_text("Anular quincenazo"), ("PROMOCIONAL", "Otros"))
        self.assertEqual(infer_motivo_nota_from_text("Dominguero ANULADO"), ("PROMOCIONAL", "Otros"))
        self.assertFalse(_is_non_annulment_text("Devolucion de loteria quincenazo 1000633507833"))

        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "promo_guard.db")
            storage.upsert_learning(
                tipo="ignorar_patron",
                origen="manual",
                zona="",
                patron="SALUDOS BUENOS DIAS",
                valor_objetivo="IGNORAR",
            )
            self.assertIsNone(storage.find_ignore_pattern("Saludos buenos dias, quincenazo 1000633507833", "39628"))

    def test_ano_nuevo_bien_impreso_normalizes_to_promocional_otros(self) -> None:
        from src.extraction.vision import _normalize_batch, infer_motivo_nota_from_text

        self.assertEqual(infer_motivo_nota_from_text("Año nuevo bien impreso"), ("PROMOCIONAL", "Otros"))
        self.assertEqual(infer_motivo_nota_from_text("Fin de año"), ("PROMOCIONAL", "Otros"))
        self.assertEqual(infer_motivo_nota_from_text("AN4 bien impreso"), ("PROMOCIONAL", "Otros"))
        self.assertEqual(
            infer_motivo_nota_from_text("Año nuevo error en el valor"),
            ("PROMOCIONAL", "Error en el valor del formulario"),
        )
        self.assertEqual(
            infer_motivo_nota_from_text("Quincenazo bien impreso"),
            ("PROMOCIONAL", "Otros"),
        )

        # _normalize_batch promueve Año Nuevo BIEN IMPRESO + Error en el valor (sin texto explícito) -> PROMOCIONAL / Otros
        batch = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Formulario Año Nuevo bien impreso",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0848834528",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Error en el valor del formulario",
                        "observaciones": "PUNTO 01 - BIEN IMPRESO",
                        "valor_foto": 10000,
                        "loteria_foto": "BOGOT - AÑO NUEVO AN4",
                        "confianza": 0.96,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            "gemini",
        )
        self.assertEqual(batch.formularios[0].motivo, "PROMOCIONAL")
        self.assertEqual(batch.formularios[0].nota, "Otros")

        # Si hay error explícito en el valor, se conserva la causal pero con motivo PROMOCIONAL
        batch_explicit = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Año Nuevo error en el valor",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0848834529",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Error en el valor del formulario",
                        "observaciones": "ERROR EN VALOR",
                        "valor_foto": 10000,
                        "loteria_foto": "BOGOT - AÑO NUEVO AN4",
                        "confianza": 0.96,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            "gemini",
        )
        self.assertEqual(batch_explicit.formularios[0].motivo, "PROMOCIONAL")
        self.assertEqual(batch_explicit.formularios[0].nota, "Error en el valor del formulario")

        # MAL IMPRESO / EN BLANCO de Año Nuevo NO se convierte en PROMOCIONAL
        batch_defect = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Año Nuevo incompleto",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0848834530",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "MAL IMPRESO",
                        "nota": "Informacion incompleta",
                        "observaciones": "AÑO NUEVO",
                        "valor_foto": 10000,
                        "loteria_foto": "BOGOT - AÑO NUEVO",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            "gemini",
        )
        self.assertEqual(batch_defect.formularios[0].motivo, "MAL IMPRESO")

        # Validación de reglas: Año Nuevo con es_exento_minimo='0' acepta PROMOCIONAL y promueve BIEN IMPRESO -> PROMOCIONAL / Otros
        lookup_an = LookupResult(
            found=True,
            can_annul=True,
            zona="39627",
            serie="100",
            numero="0848834528",
            serie_completa="1000848834528",
            loteria="BOGOT",
            fecha_sorteo="31/12/2026",
            hora_final="22:00:00",
            valor=10000.0,
            modal_fields={"codigo_loteria": "12", "nombre_loteria": "BOGOTA", "es_exento_minimo": "0"},
        )
        ticket_raw = ExtractedTicket(
            tiene_marca_anulado=True,
            serie="100",
            numero="0848834528",
            motivo="BIEN IMPRESO",
            nota="Error en el valor del formulario",
            loteria_foto="BOGOT - AÑO NUEVO",
            observaciones="PUNTO 01 - BIEN IMPRESO",
            valor_foto=10000,
            confianza=0.95,
        )
        ok_res = validate_ticket_for_annulment(ticket_raw, lookup_an, zona="39627", now=datetime(2026, 12, 30, 15, 57, 0))
        self.assertTrue(ok_res.ok, msg=ok_res.reason)
        self.assertEqual(ok_res.motivo, "PROMOCIONAL")
        self.assertEqual(ok_res.nota, "Otros")

        # Fuera del día anterior (15/12 y 31/12) sigue rechazado
        self.assertFalse(
            validate_ticket_for_annulment(ticket_raw, lookup_an, zona="39627", now=datetime(2026, 12, 15, 10, 0, 0)).ok
        )
        self.assertFalse(
            validate_ticket_for_annulment(ticket_raw, lookup_an, zona="39627", now=datetime(2026, 12, 31, 10, 0, 0)).ok
        )

        # Con error explícito en valor, conserva causal
        ticket_explicit = ticket_raw.model_copy(update={"observaciones": "ERROR EN VALOR"})
        explicit_res = validate_ticket_for_annulment(
            ticket_explicit, lookup_an, zona="39627", now=datetime(2026, 12, 30, 15, 57, 0)
        )
        self.assertTrue(explicit_res.ok, msg=explicit_res.reason)
        self.assertEqual(explicit_res.motivo, "PROMOCIONAL")
        self.assertEqual(explicit_res.nota, "Error en el valor del formulario")

        # Año Nuevo MAL IMPRESO o EN BLANCO se mantiene con su motivo y no se altera
        for defect_motivo, defect_nota in (
            ("MAL IMPRESO", "Informacion incompleta"),
            ("EN BLANCO", "Formulario impreso en papel blanco"),
        ):
            defect_res = validate_ticket_for_annulment(
                ticket_raw.model_copy(update={"motivo": defect_motivo, "nota": defect_nota}),
                lookup_an,
                zona="39627",
                now=datetime(2026, 12, 15, 10, 0, 0),
            )
            self.assertTrue(defect_res.ok, msg=defect_res.reason)
            self.assertEqual(defect_res.motivo, defect_motivo)

        # "Fin de año" se comporta exactamente igual que "Año Nuevo" en normalización y reglas
        batch_fin = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Formulario Fin de año bien impreso",
                "formularios": [
                    {
                        "serie": "100",
                        "numero": "0732802277",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Error en el valor del formulario",
                        "observaciones": "FIN DE AÑO",
                        "valor_foto": 10000,
                        "loteria_foto": "BOGOT - FIN DE AÑO",
                        "confianza": 0.96,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            "gemini",
        )
        self.assertEqual(batch_fin.formularios[0].motivo, "PROMOCIONAL")
        self.assertEqual(batch_fin.formularios[0].nota, "Otros")

        ticket_fin = ticket_raw.model_copy(
            update={
                "numero": "0732802277",
                "loteria_foto": "BOGOT",
                "observaciones": "FIN DE AÑO",
            }
        )
        lookup_fin = lookup_an.model_copy(update={"numero": "0732802277", "serie_completa": "1000732802277"})
        fin_ok = validate_ticket_for_annulment(ticket_fin, lookup_fin, zona="39627", now=datetime(2026, 12, 30, 15, 57, 0))
        self.assertTrue(fin_ok.ok, msg=fin_ok.reason)
        self.assertEqual(fin_ok.motivo, "PROMOCIONAL")
        self.assertEqual(fin_ok.nota, "Otros")
        self.assertFalse(
            validate_ticket_for_annulment(ticket_fin, lookup_fin, zona="39627", now=datetime(2026, 12, 15, 10, 0, 0)).ok
        )

    def test_duplicate_printed_series_collapses_into_single_mal_impreso_serie_duplicada(self) -> None:
        from src.extraction.vision import _normalize_batch

        dup_batch = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Salio 2 veces la misma serie G1S0005252290",
                "formularios": [
                    {
                        "serie": "G1S",
                        "numero": "0005252290",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Otros",
                        "observaciones": "SALIO 2 VECES LA MISMA SERIE",
                        "valor_foto": 3000,
                        "cedula_foto": "1112465495",
                        "punto_venta_foto": "Punto Suerte",
                        "confianza": 0.92,
                        "tiene_marca_anulado": False,
                    },
                    {
                        "serie": "G1S",
                        "numero": "0005252290",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Otros",
                        "observaciones": "SALIO 2 VECES LA MISMA SERIE",
                        "valor_foto": 3000,
                        "cedula_foto": "1112465495",
                        "punto_venta_foto": "Punto Suerte",
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    },
                ],
            },
            motor="gemini:test",
        )
        self.assertEqual(len(dup_batch.formularios), 1)
        merged = dup_batch.formularios[0]
        self.assertEqual(merged.serie, "G1S")
        self.assertEqual(merged.numero, "0005252290")
        self.assertEqual(merged.motivo, "MAL IMPRESO")
        self.assertEqual(merged.nota, "Serie duplicada")
        self.assertTrue(merged.tiene_marca_anulado)

        lookup = LookupResult(
            found=True,
            can_annul=True,
            zona="39628",
            serie="G1S",
            numero="0005252290",
            serie_completa="G1S0005252290",
            valor=3000.0,
            fecha_sorteo="04/12/2026",
            hora_final="22:00:00",
        )
        validation = validate_ticket_for_annulment(
            merged,
            lookup,
            zona="39628",
            now=datetime(2026, 12, 4, 16, 0, 0),
        )
        self.assertTrue(validation.ok)
        self.assertEqual(validation.motivo, "MAL IMPRESO")
        self.assertEqual(validation.nota, "Serie duplicada")

        # Un solo objeto con frase explícita en mensaje/observaciones también se reclasifica
        single_override = _normalize_batch(
            {
                "es_anulacion": True,
                "explicacion": "Tiquete nítido de 3000",
                "formularios": [
                    {
                        "serie": "G1S",
                        "numero": "0005252290",
                        "serie_impresa_en_tiquete": True,
                        "tiene_marca_agua_gane": True,
                        "motivo": "BIEN IMPRESO",
                        "nota": "Error en el valor del formulario",
                        "observaciones": "",
                        "valor_foto": 3000,
                        "confianza": 0.95,
                        "tiene_marca_anulado": True,
                    }
                ],
            },
            motor="gemini:test",
            message_text="Por favor anular salio 2 veces la misma serie",
        )
        self.assertEqual(len(single_override.formularios), 1)
        self.assertEqual(single_override.formularios[0].motivo, "MAL IMPRESO")
        self.assertEqual(single_override.formularios[0].nota, "Serie duplicada")

        self.assertEqual(infer_motivo_nota_from_text("salio 2 veces la misma serie"), ("MAL IMPRESO", "Serie duplicada"))


class AlertScheduleAndConfigTests(unittest.TestCase):
    def test_primary_schedule_boundaries_mon_to_sat_and_sunday(self) -> None:
        from src.business.rules import is_primary_alert_schedule, resolve_alert_phone, resolve_alert_phones

        phones = {
            "primary": "573242675789",
            "offhours_39628": "573166166514,573102422669",
            "offhours_39627": "573188095393",
        }
        # Lunes 2026-11-30
        self.assertFalse(is_primary_alert_schedule(datetime(2026, 11, 30, 7, 59, 0)))
        self.assertTrue(is_primary_alert_schedule(datetime(2026, 11, 30, 8, 0, 0)))
        self.assertTrue(is_primary_alert_schedule(datetime(2026, 11, 30, 11, 59, 0)))
        self.assertFalse(is_primary_alert_schedule(datetime(2026, 11, 30, 12, 0, 0)))
        self.assertFalse(is_primary_alert_schedule(datetime(2026, 11, 30, 13, 59, 0)))
        self.assertTrue(is_primary_alert_schedule(datetime(2026, 11, 30, 14, 0, 0)))
        self.assertTrue(is_primary_alert_schedule(datetime(2026, 11, 30, 17, 59, 0)))
        self.assertFalse(is_primary_alert_schedule(datetime(2026, 11, 30, 18, 0, 0)))

        # Sabado 2026-12-05
        self.assertTrue(is_primary_alert_schedule(datetime(2026, 12, 5, 9, 30, 0)))
        self.assertFalse(is_primary_alert_schedule(datetime(2026, 12, 5, 13, 0, 0)))

        # Domingo 2026-12-06 todo el dia va por zona (ambos numeros para Jamundi)
        self.assertFalse(is_primary_alert_schedule(datetime(2026, 12, 6, 10, 0, 0)))
        p_sun_j_list, _ = resolve_alert_phones("39628", phones, now=datetime(2026, 12, 6, 10, 0, 0))
        p_sun_y_list, _ = resolve_alert_phones("39627", phones, now=datetime(2026, 12, 6, 10, 0, 0))
        self.assertEqual(p_sun_j_list, ["573166166514", "573102422669"])
        self.assertEqual(p_sun_y_list, ["573188095393"])

        # En horario principal va al principal para ambas zonas
        p_mon_j, _ = resolve_alert_phone("39628", phones, now=datetime(2026, 11, 30, 10, 0, 0))
        p_mon_y, _ = resolve_alert_phone("39627", phones, now=datetime(2026, 11, 30, 15, 30, 0))
        self.assertEqual(p_mon_j, "573242675789")
        self.assertEqual(p_mon_y, "573242675789")

    def test_storage_and_bridge_worker_alert_settings_roundtrip(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "alerts_cfg.db")
            processor = MagicMock()
            processor.storage = storage
            processor.settings.wa_alert_phone = "573242675789"
            processor.settings.wa_alert_phone_offhours_39628 = "573166166514,573102422669"
            processor.settings.wa_alert_phone_offhours_39627 = "573188095393"

            initial = handle_command({"id": 30, "cmd": "get_alert_settings"}, processor)
            self.assertEqual(initial["type"], "alert_settings")
            self.assertEqual(initial["settings"]["primary"], "573242675789")
            self.assertEqual(initial["settings"]["offhours_39628"], "573166166514,573102422669")
            self.assertEqual(initial["settings"]["offhours_39627"], "573188095393")

            saved = handle_command(
                {
                    "id": 31,
                    "cmd": "save_alert_settings",
                    "primary": "324 2675789",
                    "offhours_39628": "316 6166514, 310 2422669",
                    "offhours_39627": "318 8095393",
                },
                processor,
            )
            self.assertEqual(saved["type"], "alert_settings_saved")
            self.assertEqual(saved["settings"]["primary"], "573242675789")
            self.assertEqual(saved["settings"]["offhours_39628"], "573166166514,573102422669")
            self.assertEqual(saved["settings"]["offhours_39627"], "573188095393")

            err = handle_command(
                {
                    "id": 32,
                    "cmd": "save_alert_settings",
                    "primary": "123",
                    "offhours_39628": "3166166514",
                    "offhours_39627": "3188095393",
                },
                processor,
            )
            self.assertEqual(err["type"], "error")


class PendingQueueAndManualRecoveryTests(unittest.TestCase):
    def _make_lookup(self, *, serie: str = "G1M", numero: str = "0005454999", valor: float = 2400.0) -> LookupResult:
        return LookupResult(
            found=True,
            can_annul=True,
            zona="39627",
            serie=serie,
            numero=numero,
            serie_completa=f"{serie}{numero}",
            loteria="DORMA",
            fecha_sorteo=datetime.now().strftime("%d/%m/%Y"),
            hora_final="23:59:59",
            valor=valor,
            modal_fields={"ubcneg_trtrio_codigo": "101"},
        )

    def test_pending_migration_stats_filter_and_resolve_roundtrip(self) -> None:
        import sqlite3
        from contextlib import closing

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            # Simular BD previa sin columnas resuelto_*
            with closing(sqlite3.connect(db_path)) as conn, conn:
                conn.execute(
                    """
                    CREATE TABLE solicitudes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        wa_message_id TEXT UNIQUE,
                        grupo TEXT NOT NULL,
                        zona TEXT NOT NULL,
                        remitente TEXT,
                        foto_path TEXT,
                        texto_mensaje TEXT,
                        serie TEXT,
                        numero TEXT,
                        motivo TEXT,
                        nota TEXT,
                        observaciones TEXT,
                        valor REAL,
                        estado TEXT NOT NULL,
                        codigo_generado TEXT,
                        detalle TEXT,
                        payload_json TEXT
                    )
                    """
                )

            storage = AuditStorage(db_path)
            id_rev = storage.save_solicitud(
                wa_message_id="w1",
                grupo="Anulados",
                zona="39627",
                remitente="Ana",
                foto_path="",
                texto_mensaje="",
                serie="G1M",
                numero="0001111111",
                motivo="",
                nota="",
                observaciones="",
                valor=2000,
                estado="REVISION_MANUAL",
                codigo_generado=None,
                detalle="Duda",
            )
            id_err = storage.save_solicitud(
                wa_message_id="w2",
                grupo="Anulados",
                zona="39627",
                remitente="Luis",
                foto_path="",
                texto_mensaje="",
                serie="",
                numero="",
                motivo="",
                nota="",
                observaciones="",
                valor=None,
                estado="ERROR",
                codigo_generado=None,
                detalle="Cuota",
            )
            storage.save_solicitud(
                wa_message_id="w3",
                grupo="Anulados",
                zona="39627",
                remitente="Maria",
                foto_path="",
                texto_mensaje="",
                serie="G1M",
                numero="0002222222",
                motivo="MAL IMPRESO",
                nota="Impresion incompleta (termino de rollo)",
                observaciones="",
                valor=3000,
                estado="ANULADO",
                codigo_generado="999",
                detalle="OK",
            )

            stats = storage.get_stats()
            self.assertEqual(stats["pending_count"], 2)
            self.assertEqual(stats["today_pending_count"], 2)
            self.assertEqual(stats["valor_anulado_hoy"], 3000.0)
            self.assertEqual(stats["today_by_zona"]["39627"]["valor_anulado"], 3000.0)
            self.assertEqual(stats["daily_7d"][-1]["valor_anulado"], 3000.0)

            pending_list = storage.list_solicitudes(estado="PENDIENTES")
            self.assertEqual(pending_list["total"], 2)
            self.assertEqual({item["id"] for item in pending_list["items"]}, {id_rev, id_err})

            resolved_rec = storage.mark_solicitud_resolved(id_rev, nota="Gestionado", resolved=True)
            self.assertIsNotNone(resolved_rec)
            self.assertTrue(bool(resolved_rec["resuelto_at"]))
            self.assertEqual(resolved_rec["resuelto_nota"], "Gestionado")

            self.assertEqual(storage.get_stats()["pending_count"], 1)
            self.assertEqual([i["id"] for i in storage.list_solicitudes(estado="PENDIENTES")["items"]], [id_err])

            reopened = storage.mark_solicitud_resolved(id_rev, resolved=False)
            self.assertIsNotNone(reopened)
            self.assertIsNone(reopened["resuelto_at"])
            self.assertEqual(storage.get_stats()["pending_count"], 2)

    def test_reprocess_record_creates_new_anulado_and_resolves_original(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_path = root / "retry_sample.jpg"
            Image.new("RGB", (64, 64), color=(255, 255, 255)).save(img_path)

            (root / ".env").write_text(
                "DRY_RUN=false\nREQUIRE_PRICE_MATCH=true\nBACKEND_MODE=db\n",
                encoding="utf-8",
            )
            settings = _load_isolated_settings(root)
            storage = AuditStorage(root / "bot.db")
            client = MagicMock()
            client.buscar_formulario.return_value = self._make_lookup()
            client.registrar_anulacion.return_value = (True, "51200", {"codigo": "51200"}, "Anulación OK #51200")
            processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            err_id = storage.save_solicitud(
                wa_message_id="orig-err-1",
                grupo="Anulados",
                zona="39627",
                remitente="Camila",
                foto_path=str(img_path),
                texto_mensaje="",
                serie="",
                numero="",
                motivo="",
                nota="",
                observaciones="",
                valor=None,
                estado="ERROR",
                codigo_generado=None,
                detalle="Error temporal Gemini",
            )

            good_batch = ExtractedBatch(
                es_anulacion=True,
                explicacion="OK",
                formularios=[
                    ExtractedTicket(
                        es_anulacion=True,
                        tiene_marca_anulado=True,
                        serie="G1M",
                        numero="0005454999",
                        motivo="MAL IMPRESO",
                        nota="Impresion incompleta (termino de rollo)",
                        observaciones="SE ACABO EL ROLLO",
                        valor_foto=2400,
                        confianza=0.95,
                        motor="gemini:gemini-4-hydrogen",
                    )
                ],
                motor="gemini:gemini-4-hydrogen",
            )

            with patch("src.business.processor.extract_tickets_batch", return_value=good_batch) as mock_ext:
                resp = handle_command(
                    {
                        "id": 100,
                        "cmd": "reprocess_record",
                        "record_id": err_id,
                        "texto_mensaje": "se acabo el rollo",
                    },
                    processor,
                )

            self.assertEqual(resp["type"], "reprocess_result")
            self.assertEqual(resp["outcomes"][0]["estado"], "ANULADO")
            self.assertEqual(resp["outcomes"][0]["codigo_generado"], "51200")
            self.assertIn("ANULADO", resp["reply_text"])
            self.assertEqual(mock_ext.call_args.args[1], "se acabo el rollo")

            # Original quedó resuelto automáticamente
            orig_after = storage.get_solicitud(err_id)
            self.assertIsNotNone(orig_after)
            self.assertTrue(bool(orig_after["resuelto_at"]))
            self.assertEqual(orig_after["resuelto_por_id"], resp["outcomes"][0]["record_id"])
            self.assertEqual(storage.get_stats()["pending_count"], 0)

    def test_manual_annul_record_validates_price_and_resolves_pending(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "DRY_RUN=false\nREQUIRE_PRICE_MATCH=true\nPRICE_TOLERANCE_COP=0\nBACKEND_MODE=db\n",
                encoding="utf-8",
            )
            settings = _load_isolated_settings(root)
            storage = AuditStorage(root / "bot.db")
            client = MagicMock()
            client.buscar_formulario.return_value = self._make_lookup(valor=4000.0)
            client.registrar_anulacion.return_value = (True, "61300", {"codigo": "61300"}, "Anulación OK #61300")
            processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            rev_id = storage.save_solicitud(
                wa_message_id="orig-rev-1",
                grupo="Anulados",
                zona="39627",
                remitente="Diana",
                foto_path="",
                texto_mensaje="error rollo",
                serie="G1M",
                numero="0005454999",
                motivo="",
                nota="",
                observaciones="",
                valor=4000.0,
                estado="REVISION_MANUAL",
                codigo_generado=None,
                detalle="Falta motivo",
            )

            # Si el operador digita un precio distinto al de Oracle, sigue bloqueado por regla de negocio
            mismatch_resp = handle_command(
                {
                    "id": 101,
                    "cmd": "manual_annul_record",
                    "record_id": rev_id,
                    "serie": "G1M",
                    "numero": "5454999",
                    "motivo": "EN BLANCO",
                    "nota": "Formulario impreso en papel blanco",
                    "observaciones": "ROLLO BLANCO",
                    "valor_foto": 3000,
                },
                processor,
            )
            self.assertEqual(mismatch_resp["type"], "manual_annul_result")
            self.assertEqual(mismatch_resp["outcome"]["estado"], "REVISION_MANUAL")
            client.registrar_anulacion.assert_not_called()
            self.assertFalse(bool(storage.get_solicitud(rev_id)["resuelto_at"]))

            # Con valor_foto omitido (verificado en pantalla), usa el de Oracle, anula y resuelve
            ok_resp = handle_command(
                {
                    "id": 102,
                    "cmd": "manual_annul_record",
                    "record_id": rev_id,
                    "serie": "G1M",
                    "numero": "5454999",
                    "motivo": "EN BLANCO",
                    "nota": "Formulario impreso en papel blanco",
                    "observaciones": "ROLLO BLANCO",
                    "valor_foto": None,
                },
                processor,
            )
            self.assertEqual(ok_resp["outcome"]["estado"], "ANULADO")
            self.assertEqual(ok_resp["outcome"]["codigo_generado"], "61300")
            client.registrar_anulacion.assert_called_once()
            self.assertTrue(bool(storage.get_solicitud(rev_id)["resuelto_at"]))
            self.assertEqual(storage.get_stats()["pending_count"], 0)

            # Comando resolve_record permite reabrir y volver a marcar
            reopened = handle_command(
                {"id": 103, "cmd": "resolve_record", "record_id": rev_id, "resolved": False},
                processor,
            )
            self.assertTrue(reopened["ok"])
            self.assertIsNone(reopened["record"]["resuelto_at"])
            self.assertEqual(storage.get_stats()["pending_count"], 1)

            reclosed = handle_command(
                {"id": 104, "cmd": "resolve_record", "record_id": rev_id, "resolved": True, "nota": "Cerrado"},
                processor,
            )
            self.assertTrue(reclosed["ok"])
            self.assertEqual(reclosed["record"]["resuelto_nota"], "Cerrado")
            self.assertEqual(storage.get_stats()["pending_count"], 0)

    def test_get_daily_report_filters_by_date_range_and_zone(self) -> None:
        from contextlib import closing
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = _load_isolated_settings(root)
            storage = AuditStorage(root / "daily.db")
            processor = AnnulmentProcessor(settings=settings, client=MagicMock(), storage=storage)

            with closing(storage._connect()) as conn, conn:
                rows = [
                    ("2026-12-01T10:00:00", "d1", "ANULADOS JAMUNDÍ", "39628", "MAL IMPRESO", 2000.0, "ANULADO"),
                    ("2026-12-01T15:00:00", "d2", "Anulados", "39627", "EN BLANCO", 5000.0, "ANULADO"),
                    ("2026-12-02T09:00:00", "d3", "Anulados", "39627", "MAL IMPRESO", 4000.0, "ANULADO"),
                    ("2026-12-02T10:00:00", "d4", "Anulados", "39627", "", 3000.0, "RECHAZADO"),
                ]
                for created_at, msg_id, grupo, zona, motivo, valor, estado in rows:
                    conn.execute(
                        """
                        INSERT INTO solicitudes (
                            created_at, wa_message_id, grupo, zona, remitente, foto_path, texto_mensaje,
                            serie, numero, motivo, nota, observaciones, valor, estado, codigo_generado, detalle, payload_json
                        ) VALUES (?, ?, ?, ?, 'User', '', '', 'G1M', '0001234567', ?, '', '', ?, ?, NULL, '', '{}')
                        """,
                        (created_at, msg_id, grupo, zona, motivo, valor, estado),
                    )

            rep_all = storage.get_daily_report(date_from="2026-12-01", date_to="2026-12-02")
            self.assertEqual(rep_all["summary"]["total"], 4)
            self.assertEqual(rep_all["summary"]["anulados"], 3)
            self.assertEqual(rep_all["summary"]["rechazados"], 1)
            self.assertEqual(rep_all["summary"]["valor_anulado"], 11000.0)
            self.assertEqual(rep_all["summary"]["by_zona"]["39628"]["valor_anulado"], 2000.0)
            self.assertEqual(rep_all["summary"]["by_zona"]["39627"]["valor_anulado"], 9000.0)
            self.assertEqual(len(rep_all["days"]), 2)
            self.assertEqual(rep_all["days"][0]["day"], "2026-12-02")
            self.assertEqual(rep_all["days"][0]["valor_anulado"], 4000.0)
            self.assertEqual(rep_all["days"][1]["day"], "2026-12-01")
            self.assertEqual(rep_all["days"][1]["valor_anulado"], 7000.0)
            self.assertEqual(rep_all["by_motivo"][0]["motivo"], "MAL IMPRESO")
            self.assertEqual(rep_all["by_motivo"][0]["valor_anulado"], 6000.0)

            rep_cmd = handle_command(
                {
                    "id": 200,
                    "cmd": "get_daily_report",
                    "date_from": "2026-12-02",
                    "date_to": "2026-12-02",
                    "zona": "39627",
                },
                processor,
            )
            self.assertEqual(rep_cmd["type"], "daily_report")
            self.assertEqual(rep_cmd["report"]["summary"]["anulados"], 1)
            self.assertEqual(rep_cmd["report"]["summary"]["valor_anulado"], 4000.0)
            self.assertEqual(rep_cmd["report"]["summary"]["rechazados"], 1)

    def test_save_and_apply_bot_settings_roundtrip_and_startup_sync(self) -> None:
        from src.transport.bridge_worker import build_ready_config, handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "DRY_RUN=true\n"
                "GEMINI_API_KEY=initial-secret-1234\n"
                "GEMINI_MODEL=gemini-4-hydrogen\n"
                "DASHBOARD_PASSWORD=oldpass\n",
                encoding="utf-8",
            )
            base_settings = _load_isolated_settings(root)
            storage = AuditStorage(root / "cfg.db")
            client = MagicMock()
            client.bot_user_label = base_settings.bot_db_user_label
            processor = AnnulmentProcessor(settings=base_settings, client=client, storage=storage)

            save_resp = handle_command(
                {
                    "id": 300,
                    "cmd": "save_bot_settings",
                    "settings": {
                        "dry_run": False,
                        "gemini_model": "gemini-3.8-flash",
                        "gemini_api_key": "",  # vacío conserva la clave actual
                        "bot_db_user_label": "BOT_WEB",
                        "min_confidence": 0.85,
                        "price_tolerance_cop": 50,
                        "wa_followup_text_seconds": 9,
                        "wa_process_last_on_start": 4,
                        "wa_group_servired": "GRUPO SERVIRED WEB",
                        "wa_group_multired": "GRUPO MULTIRED WEB",
                        "require_anulado_mark": False,
                        "require_price_match": True,
                        "wa_process_own_photos": False,
                        "wa_reply_in_dry_run": True,
                        "dashboard_password": "",  # vacío conserva contraseña actual
                    },
                },
                processor,
            )
            self.assertEqual(save_resp["type"], "bot_settings_saved")
            cfg = save_resp["config"]
            self.assertFalse(cfg["dry_run"])
            self.assertEqual(cfg["gemini_model"], "gemini-3.8-flash")
            self.assertTrue(cfg["gemini_api_key_configured"])
            self.assertEqual(cfg["gemini_api_key_hint"], "***1234")
            self.assertEqual(cfg["bot_db_user_label"], "BOT_WEB")
            self.assertEqual(cfg["wa_group_servired"], "GRUPO SERVIRED WEB")
            self.assertEqual(cfg["wa_group_multired"], "GRUPO MULTIRED WEB")
            self.assertEqual(cfg["wa_followup_text_seconds"], 9)
            self.assertEqual(cfg["wa_process_last_on_start"], 4)
            self.assertFalse(cfg["require_anulado_mark"])
            self.assertEqual(processor.client.bot_user_label, "BOT_WEB")
            self.assertEqual(processor.settings.gemini_api_key, "initial-secret-1234")
            self.assertEqual(processor.settings.dashboard_password, "oldpass")

            # Simular reinicio cargando .env original y aplicando overrides guardados en SQLite
            restarted = storage.apply_settings_overrides(_load_isolated_settings(root))
            restarted_cfg = build_ready_config(restarted)
            self.assertFalse(restarted_cfg["dry_run"])
            self.assertEqual(restarted_cfg["gemini_model"], "gemini-3.8-flash")
            self.assertEqual(restarted_cfg["wa_groups"], {"GRUPO SERVIRED WEB": "39628", "GRUPO MULTIRED WEB": "39627"})
            self.assertEqual(restarted_cfg["wa_followup_text_seconds"], 9)
            self.assertFalse(restarted_cfg["require_anulado_mark"])

            # Limpiar contraseña del panel explícitamente y rotar API key
            clear_resp = handle_command(
                {
                    "id": 301,
                    "cmd": "save_bot_settings",
                    "settings": {
                        "gemini_api_key": "new-secret-9876",
                        "clear_dashboard_password": True,
                    },
                },
                processor,
            )
            self.assertEqual(clear_resp["config"]["gemini_api_key_hint"], "***9876")
            self.assertEqual(clear_resp["config"]["dashboard_password"], "")

            # Validación de rango
            bad_resp = handle_command(
                {
                    "id": 302,
                    "cmd": "save_bot_settings",
                    "settings": {"min_confidence": 2.5},
                },
                processor,
            )
            self.assertEqual(bad_resp["type"], "error")

    def test_catalog_pdv_upsert_and_delete_roundtrip(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalogos").mkdir(parents=True, exist_ok=True)
            (root / "catalogos" / "puntos_venta.csv").write_text(
                "zona,codigo_pdv,nombre_pdv\n39628,44027,CARBONERO NUEVO\n",
                encoding="utf-8",
            )
            settings = _load_isolated_settings(root)
            storage = AuditStorage(root / "pdv.db")
            processor = AnnulmentProcessor(settings=settings, client=MagicMock(), storage=storage)

            added = handle_command(
                {
                    "id": 310,
                    "cmd": "upsert_catalog_pdv",
                    "zona": "39627",
                    "codigo_pdv": "55001",
                    "nombre_pdv": "Punto Prueba Web",
                    "subzona": "Yumbo Centro",
                    "direccion": "Calle 10",
                },
                processor,
            )
            self.assertEqual(added["type"], "catalog_saved")
            self.assertEqual(added["item"]["nombre_pdv"], "PUNTO PRUEBA WEB")

            reloaded = PuntosVentaCatalog.from_csv(settings.puntos_venta_path)
            hit = reloaded.get_by_codigo("55001", zona="39627")
            self.assertIsNotNone(hit)
            self.assertEqual(hit.nombre_pdv, "PUNTO PRUEBA WEB")

            deleted = handle_command(
                {
                    "id": 311,
                    "cmd": "delete_catalog_pdv",
                    "zona": "39627",
                    "codigo_pdv": "55001",
                },
                processor,
            )
            self.assertEqual(deleted["type"], "catalog_deleted")
            self.assertTrue(deleted["ok"])
            reloaded_after = PuntosVentaCatalog.from_csv(settings.puntos_venta_path)
            self.assertIsNone(reloaded_after.get_by_codigo("55001", zona="39627"))

    def test_alert_message_includes_urgent_cutoff_countdown(self) -> None:
        now_dt = datetime(2026, 12, 3, 19, 45, 0)
        urgent = ProcessOutcome(
            estado="RECHAZADO",
            zona="39627",
            empresa="MULTIRED",
            serie="G1M",
            numero="0004984990",
            valor=8000.0,
            fecha_sorteo="03/12/2026",
            hora_final="20:00:00",
            detalle="Sin marca visible",
        )
        normal = ProcessOutcome(
            estado="REVISION_MANUAL",
            zona="39628",
            empresa="SERVIRED",
            serie="G1S",
            numero="0003061885",
            valor=8000.0,
            fecha_sorteo="03/12/2026",
            hora_final="22:00:00",
            detalle="Precio no coincide",
        )
        closed = ProcessOutcome(
            estado="RECHAZADO",
            zona="39628",
            empresa="SERVIRED",
            serie="G1S",
            numero="0001111111",
            fecha_sorteo="03/12/2026",
            hora_final="19:30:00",
            detalle="Cerrada",
        )
        msg = format_alert_message(
            [urgent, normal, closed],
            grupo="ANULADOS",
            remitente="Yuleisy",
            texto_mensaje="Error en valor",
            now_dt=now_dt,
        )
        self.assertIn("🚨 URGENTE: cierra en 15 min (20:00:00)", msg)
        self.assertIn("⏰ 22:00:00 (faltan 135 min)", msg)
        self.assertIn("⛔ Lotería ya cerrada (19:30:00)", msg)


class WebEditRecordTests(unittest.TestCase):
    def test_storage_update_solicitud_validates_and_updates_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = AuditStorage(Path(tmp) / "edit.db")
            rid = storage.save_solicitud(
                wa_message_id="msg-edit-1",
                grupo="ANULADOS JAMUNDÍ",
                zona="39628",
                remitente="Esther",
                foto_path="",
                texto_mensaje="No imprimio",
                serie="G1S",
                numero="0002166715",
                motivo="NO IMPRESO",
                nota="No imprimio la serie",
                observaciones="MOVIL - ESTHER",
                valor=15000.0,
                estado="ANULADO",
                codigo_generado="28003",
                detalle="Registrado",
            )
            updated = storage.update_solicitud(
                rid,
                motivo="mal impreso",
                nota="Informacion incompleta",
                observaciones="MOVIL - ESTHER JULIA - MAL IMPRESO",
                valor="",
            )
            self.assertIsNotNone(updated)
            assert updated is not None
            self.assertEqual(updated["motivo"], "MAL IMPRESO")
            self.assertEqual(updated["nota"], "Informacion incompleta")
            self.assertEqual(updated["observaciones"], "MOVIL - ESTHER JULIA - MAL IMPRESO")
            self.assertIsNone(updated["valor"])

            with self.assertRaises(ValueError):
                storage.update_solicitud(rid, estado="INVENTADO")
            with self.assertRaises(ValueError):
                storage.update_solicitud(rid, zona="99999")
            with self.assertRaises(ValueError):
                storage.update_solicitud(rid, motivo="MOTIVO_NO_VALIDO")
            self.assertIsNone(storage.update_solicitud(999999, observaciones="nada"))

    def test_processor_update_record_syncs_db_and_aborts_on_db_failure(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = replace(_load_isolated_settings(root), dry_run=False)
            storage = AuditStorage(root / "proc_edit.db")
            rid = storage.save_solicitud(
                wa_message_id="msg-edit-2",
                grupo="ANULADOS JAMUNDÍ",
                zona="39628",
                remitente="Esther",
                foto_path="",
                texto_mensaje="No imprimio",
                serie="G1S",
                numero="0002166715",
                motivo="NO IMPRESO",
                nota="No imprimio la serie",
                observaciones="MOVIL - ESTHER",
                valor=15000.0,
                estado="ANULADO",
                codigo_generado="28003",
                detalle="Registrado",
            )
            client = MagicMock()
            client.actualizar_anulacion.return_value = (
                True,
                "Actualizado en ANULADOS_NEW_JAMUNDI (SERVIRED (Jamundi) · #28003).",
            )
            processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            resp = handle_command(
                {
                    "id": 400,
                    "cmd": "update_record",
                    "record_id": rid,
                    "motivo": "MAL IMPRESO",
                    "nota": "Informacion incompleta",
                    "observaciones": "MOVIL - ESTHER CORREGIDO",
                    "valor": 15000,
                    "sync_db": True,
                },
                processor,
            )
            self.assertEqual(resp["type"], "record_updated")
            self.assertTrue(resp["ok"])
            self.assertTrue(resp["db_synced"])
            self.assertEqual(resp["record"]["motivo"], "MAL IMPRESO")
            client.actualizar_anulacion.assert_called_once_with(
                zona="39628",
                codigo="28003",
                motivo="MAL IMPRESO",
                nota="Informacion incompleta",
                observaciones="MOVIL - ESTHER CORREGIDO",
                dry_run=False,
            )

            # Si MySQL falla al sincronizar, NO debe sobreescribir SQLite
            client.actualizar_anulacion.return_value = (False, "No se encontró el código #28003 en ANULADOS_NEW_JAMUNDI.")
            err_resp = handle_command(
                {
                    "id": 401,
                    "cmd": "update_record",
                    "record_id": rid,
                    "motivo": "BIEN IMPRESO",
                    "nota": "Otros",
                    "sync_db": True,
                },
                processor,
            )
            self.assertEqual(err_resp["type"], "error")
            unchanged = storage.get_solicitud(rid)
            assert unchanged is not None
            self.assertEqual(unchanged["motivo"], "MAL IMPRESO")

    def test_direct_db_client_actualizar_anulacion_updates_state_or_preserves_approved(self) -> None:
        client = DirectAnuladosDBClient(
            oracle_host="oracle-host",
            oracle_port=1521,
            oracle_sid="BDMM028",
            oracle_user="u",
            oracle_pass="p",
            mysql_host="localhost",
            mysql_port=3306,
            mysql_db="gamble",
            mysql_user="mu",
            mysql_pass="mp",
            bot_user_label="BOT_TEST",
        )

        # Caso 1: PENDIENTE -> MAL IMPRESO actualiza ESTADO a '' y ESTADO_ENTREGA a 'P'
        cur1 = MagicMock()
        cur1.fetchone.return_value = ("G1S0002166715", "15000", "0", "31526727", "ESTHER", "03/12/2026", "PENDIENTE", "N")
        conn1 = MagicMock()
        conn1.cursor.return_value.__enter__.return_value = cur1

        with patch.object(client, "_connect_mysql", return_value=conn1):
            ok, msg = client.actualizar_anulacion(
                zona="39628",
                codigo="28003",
                motivo="MAL IMPRESO",
                nota="Informacion incompleta",
                observaciones="CORREGIDO",
                dry_run=False,
            )
        self.assertTrue(ok)
        self.assertIn("#28003", msg)
        update_sql, update_params = cur1.execute.call_args_list[1].args
        self.assertIn("UPDATE `ANULADOS_NEW_JAMUNDI`", update_sql)
        self.assertEqual(update_params, ("MAL IMPRESO", "Informacion incompleta", "CORREGIDO", "", "P", 28003))
        hist_sql, hist_params = cur1.execute.call_args_list[2].args
        self.assertIn("INSERT INTO `HIST_ANULADOS_NEW_JAMUNDI`", hist_sql)
        self.assertEqual(hist_params[9], "EDITADO_WEB")
        conn1.commit.assert_called_once()

        # Caso 2: APROBADO conserva su estado actual
        cur2 = MagicMock()
        cur2.fetchone.return_value = ("G1M0004984990", "8000", "0", "23137276", "YULEISY", "03/12/2026", "APROBADO", "E")
        conn2 = MagicMock()
        conn2.cursor.return_value.__enter__.return_value = cur2

        with patch.object(client, "_connect_mysql", return_value=conn2):
            ok2, _ = client.actualizar_anulacion(
                zona="39627",
                codigo="19001",
                motivo="BIEN IMPRESO",
                nota="Error en el valor del formulario",
                observaciones="OBS",
                dry_run=False,
            )
        self.assertTrue(ok2)
        _, update_params2 = cur2.execute.call_args_list[1].args
        self.assertEqual(update_params2, ("BIEN IMPRESO", "Error en el valor del formulario", "OBS", "APROBADO", "E", 19001))
        conn2.commit.assert_called_once()


class DirectWebInsertTests(unittest.TestCase):
    def test_direct_analyze_lookup_and_insert_bypasses_bot_filters_and_forces_real_insert(self) -> None:
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalogos").mkdir(parents=True, exist_ok=True)
            (root / "catalogos" / "puntos_venta.csv").write_text(
                "zona,codigo_pdv,nombre_pdv\n39628,44027,CARBONERO NUEVO\n",
                encoding="utf-8",
            )
            foto_path = root / "direct.jpg"
            Image.new("RGB", (80, 80), color=(240, 240, 240)).save(foto_path)

            # Incluso con dry_run=True global, direct_insert debe insertar real (dry_run=False)
            settings = replace(_load_isolated_settings(root), dry_run=True)
            storage = AuditStorage(root / "direct.db")
            client = MagicMock()
            lookup_ok = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0005083322",
                serie_completa="G1S0005083322",
                valor=2000.0,  # < $6.000 para verificar bypass en BIEN IMPRESO
                loteria="VALLE",
                fecha_sorteo="15/12/2026",
                hora_final="22:00:00",
                vendedor="ESTHER JULIA",
                documento="31526727",
                modal_fields={"ubcneg_trtrio_codigo": "44027"},
            )
            client.buscar_formulario.return_value = lookup_ok
            client.registrar_anulacion.return_value = (
                True,
                "31001",
                {"serie": "G1S0005083322"},
                "Anulación registrada · Código #31001",
            )
            processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

            batch = ExtractedBatch(
                es_anulacion=True,
                explicacion="Sin marca fisica en foto",
                formularios=[
                    ExtractedTicket(
                        es_anulacion=True,
                        tiene_marca_anulado=False,
                        serie="G1S",
                        numero="0005083322",
                        motivo="BIEN IMPRESO",
                        nota="Error en el valor del formulario",
                        observaciones="VALOR ERRADO",
                        valor_foto=None,
                        confianza=0.45,
                    )
                ],
                motor="gemini:test",
            )
            with patch("src.business.processor.extract_tickets_batch", return_value=batch):
                analyzed = handle_command(
                    {
                        "id": 500,
                        "cmd": "direct_analyze_photo",
                        "zona": "39628",
                        "foto_path": str(foto_path),
                        "texto_mensaje": "",
                    },
                    processor,
                )
            self.assertEqual(analyzed["type"], "direct_analyzed")
            self.assertEqual(analyzed["extracted"]["serie"], "G1S")
            self.assertTrue(analyzed["lookup"]["found"])
            self.assertIn("CARBONERO NUEVO", analyzed["suggested_observaciones"])

            lookup_resp = handle_command(
                {
                    "id": 501,
                    "cmd": "direct_lookup",
                    "zona": "39628",
                    "serie": "G1S",
                    "numero": "5083322",
                },
                processor,
            )
            self.assertEqual(lookup_resp["type"], "direct_lookup_result")
            self.assertEqual(lookup_resp["lookup"]["numero"], "0005083322")
            self.assertIn("CARBONERO NUEVO", lookup_resp["pdv_label"])

            inserted = handle_command(
                {
                    "id": 502,
                    "cmd": "direct_insert",
                    "zona": "39628",
                    "serie": "G1S",
                    "numero": "5083322",
                    "motivo": "BIEN IMPRESO",
                    "nota": "Error en el valor del formulario",
                    "observaciones": "",
                    "foto_path": str(foto_path),
                },
                processor,
            )
            self.assertEqual(inserted["type"], "direct_inserted")
            self.assertTrue(inserted["ok"])
            self.assertEqual(inserted["outcome"]["estado"], "ANULADO")
            self.assertEqual(inserted["outcome"]["codigo_generado"], "31001")
            self.assertIn("CARBONERO NUEVO", inserted["outcome"]["observaciones"])
            client.registrar_anulacion.assert_called_once()
            self.assertFalse(client.registrar_anulacion.call_args.kwargs["dry_run"])

            saved_rec = storage.get_solicitud(int(inserted["outcome"]["record_id"]))
            self.assertIsNotNone(saved_rec)
            assert saved_rec is not None
            self.assertEqual(saved_rec["grupo"], "INSERCION DIRECTA WEB")
            self.assertEqual(saved_rec["estado"], "ANULADO")

            # Rechaza ya anulado, no encontrado y serie de zona contraria
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                already_annulled=True,
                existing_codigo="31001",
                alert_message="Ya existe #31001",
                zona="39628",
            )
            err_dup = handle_command(
                {
                    "id": 503,
                    "cmd": "direct_insert",
                    "zona": "39628",
                    "serie": "G1S",
                    "numero": "0005083322",
                    "motivo": "BIEN IMPRESO",
                    "nota": "Otros",
                },
                processor,
            )
            self.assertEqual(err_dup["type"], "error")

            client.buscar_formulario.return_value = LookupResult(found=False, not_found=True, zona="39628")
            err_nf = handle_command(
                {
                    "id": 504,
                    "cmd": "direct_insert",
                    "zona": "39628",
                    "serie": "G1S",
                    "numero": "0005083322",
                    "motivo": "BIEN IMPRESO",
                    "nota": "Otros",
                },
                processor,
            )
            self.assertEqual(err_nf["type"], "error")

            err_zone = handle_command(
                {
                    "id": 505,
                    "cmd": "direct_insert",
                    "zona": "39627",
                    "serie": "G1S",
                    "numero": "0005083322",
                    "motivo": "BIEN IMPRESO",
                    "nota": "Otros",
                },
                processor,
            )
            self.assertEqual(err_zone["type"], "error")

    def test_direct_insert_custom_fecha_hora_override_and_validation(self) -> None:
        from src.infrastructure.db_backend import DirectAnuladosDBClient
        from src.transport.bridge_worker import handle_command

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = replace(_load_isolated_settings(root), dry_run=True)

            # 1) DirectAnuladosDBClient escribe FECHA, HORA, HORA_CONSULTA y FECHASYS/FECHA_ACTUALIZACION personalizados
            db_client = DirectAnuladosDBClient(
                oracle_host="10.0.0.1",
                oracle_port=1521,
                oracle_sid="BDMM028",
                oracle_user="ora_user",
                oracle_pass="ora_pass",
                mysql_host="10.0.0.2",
                mysql_port=3306,
                mysql_db="GAMBLE",
                mysql_user="my_user",
                mysql_pass="my_pass",
                bot_user_label="BOT_ANULADOS",
            )
            cur = MagicMock()
            cur.fetchone.return_value = None
            cur.lastrowid = 99001
            mconn = MagicMock()
            mconn.cursor.return_value.__enter__.return_value = cur
            mconn.cursor.return_value.__exit__.return_value = False

            lookup_ok = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0005083322",
                serie_completa="G1S0005083322",
                valor=6000.0,
                loteria="VALLE",
                fecha="31/12/2026",
                hora="09:00:00",
                hora_consulta="09:00:00",
                fecha_sorteo="31/12/2026",
                hora_final="22:00:00",
                vendedor="ESTHER JULIA",
                documento="31526727",
                modal_fields={"zona": "39628", "serie": "G1S0005083322", "valor": "6000"},
            )
            with patch.object(db_client, "_connect_mysql", return_value=mconn):
                ok, codigo, payload, _ = db_client.registrar_anulacion(
                    lookup_ok,
                    motivo="MAL IMPRESO",
                    nota="Informacion remontada",
                    observaciones="AJUSTE HORA",
                    dry_run=False,
                    fecha_override="30/12/2026",
                    hora_override="19:45:30",
                )
            self.assertTrue(ok)
            self.assertEqual(codigo, "99001")
            self.assertEqual(payload["fecha"], "30/12/2026")
            self.assertEqual(payload["hora"], "19:45:30")
            self.assertEqual(payload["hora_consulta"], "19:45:30")
            self.assertEqual(payload["fechasys"], "2026-12-30 19:45:30")

            insert_main_sql, insert_main_params = cur.execute.call_args_list[1].args
            self.assertIn("INSERT INTO `ANULADOS_NEW_JAMUNDI`", insert_main_sql)
            self.assertEqual(insert_main_params[0], "30/12/2026")
            self.assertEqual(insert_main_params[1], "19:45:30")
            self.assertEqual(insert_main_params[11], "19:45:30")

            insert_hist_sql, insert_hist_params = cur.execute.call_args_list[2].args
            self.assertIn("INSERT INTO `HIST_ANULADOS_NEW_JAMUNDI`", insert_hist_sql)
            self.assertNotIn("NOW()", insert_hist_sql)
            self.assertEqual(insert_hist_params[10], "2026-12-30 19:45:30")
            self.assertEqual(insert_hist_params[14], "2026-12-30 19:45:30")

            # 2) bridge_worker propaga fecha_insercion y hora_insercion normalizadas y rechaza hora inválida
            storage = AuditStorage(root / "direct_dt.db")
            mock_client = MagicMock()
            mock_client.buscar_formulario.return_value = lookup_ok
            mock_client.registrar_anulacion.return_value = (True, "99002", payload, "OK")
            processor = AnnulmentProcessor(settings=settings, client=mock_client, storage=storage)

            resp = handle_command(
                {
                    "id": 506,
                    "cmd": "direct_insert",
                    "zona": "39628",
                    "serie": "G1S",
                    "numero": "0005083322",
                    "motivo": "MAL IMPRESO",
                    "nota": "Informacion remontada",
                    "fecha_insercion": "2026-12-30",
                    "hora_insercion": "19:45",
                },
                processor,
            )
            self.assertEqual(resp["type"], "direct_inserted")
            self.assertEqual(mock_client.registrar_anulacion.call_args.kwargs["fecha_override"], "30/12/2026")
            self.assertEqual(mock_client.registrar_anulacion.call_args.kwargs["hora_override"], "19:45:00")

            bad_resp = handle_command(
                {
                    "id": 507,
                    "cmd": "direct_insert",
                    "zona": "39628",
                    "serie": "G1S",
                    "numero": "0005083322",
                    "motivo": "MAL IMPRESO",
                    "nota": "Informacion remontada",
                    "hora_insercion": "25:99",
                },
                processor,
            )
            self.assertEqual(bad_resp["type"], "error")

    def test_direct_insert_allows_expired_oracle_lookup_while_default_keeps_filter(self) -> None:
        from src.infrastructure.db_backend import DirectAnuladosDBClient

        db_client = DirectAnuladosDBClient(
            oracle_host="10.0.0.1",
            oracle_port=1521,
            oracle_sid="BDMM028",
            oracle_user="ora_user",
            oracle_pass="ora_pass",
            mysql_host="10.0.0.2",
            mysql_port=3306,
            mysql_db="GAMBLE",
            mysql_user="my_user",
            mysql_pass="my_pass",
            bot_user_label="BOT_ANULADOS",
        )
        ora_cur = MagicMock()
        ora_cur.fetchone.return_value = None
        oconn = MagicMock()
        oconn.__enter__.return_value = oconn
        oconn.__exit__.return_value = False
        oconn.cursor.return_value.__enter__.return_value = ora_cur
        oconn.cursor.return_value.__exit__.return_value = False

        with patch.object(db_client, "_connect_oracle", return_value=oconn):
            db_client.buscar_formulario("39628", "G1S", "0005588331")
            default_sql = ora_cur.execute.call_args_list[0].args[0]
            self.assertIn("F.FECHASORTEO >=", default_sql)

            db_client.buscar_formulario("39628", "G1S", "0005588331", allow_expired=True)
            expired_sql = ora_cur.execute.call_args_list[1].args[0]
            self.assertNotIn("F.FECHASORTEO >=", expired_sql)
            self.assertIn("ORDER BY CST.FECHASORTEO DESC", expired_sql)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = _load_isolated_settings(root)
            storage = AuditStorage(root / "expired_lookup.db")
            mock_client = MagicMock()
            lookup_ok = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0005588331",
                serie_completa="G1S0005588331",
                valor=6000.0,
                loteria="LOTERIA DEL VALLE EN LINEA",
                fecha_sorteo="30/12/2026",
                hora_final="22:00:00",
                modal_fields={"zona": "39628", "serie": "G1S0005588331"},
            )
            mock_client.buscar_formulario.return_value = lookup_ok
            mock_client.registrar_anulacion.return_value = (True, "33001", {}, "OK")
            processor = AnnulmentProcessor(settings=settings, client=mock_client, storage=storage)

            processor.lookup_for_direct_insert(zona="39628", serie="G1S", numero="0005588331")
            self.assertTrue(mock_client.buscar_formulario.call_args.kwargs.get("allow_expired"))

            processor.direct_insert_annulment(
                zona="39628",
                serie="G1S",
                numero="0005588331",
                motivo="MAL IMPRESO",
                nota="Informacion remontada",
            )
            self.assertTrue(mock_client.buscar_formulario.call_args.kwargs.get("allow_expired"))

    def test_direct_insert_oracle_history_monthly_fallback(self) -> None:
        from src.infrastructure.db_backend import DirectAnuladosDBClient, _oracle_history_month_suffixes

        self.assertEqual(_oracle_history_month_suffixes(datetime(2026, 12, 31)), ["DIC2026", "NOV2026"])
        self.assertEqual(_oracle_history_month_suffixes(datetime(2027, 1, 1)), ["ENE2027", "DIC2026"])

        db_client = DirectAnuladosDBClient(
            oracle_host="10.0.0.1",
            oracle_port=1521,
            oracle_sid="BDMM028",
            oracle_user="ora_user",
            oracle_pass="ora_pass",
            mysql_host="10.0.0.2",
            mysql_port=3306,
            mysql_db="GAMBLE",
            mysql_user="my_user",
            mysql_pass="my_pass",
            bot_user_label="BOT_ANULADOS",
        )
        fake_row = (
            "31/12/2026",
            "12:10:00",
            "G1S0005588331",
            "G1S0005588331",
            "LVALLE",
            "22:00:00",
            6000.0,
            500.0,
            "38671176",
            "MARIA MINDO",
            "12:10:00",
            "30/12/2026",
            "12",
            "LOTERIA DEL VALLE EN LINEA",
            "3",
            "15",
            "1",
            "0",
            "39730",
        )
        executed_sqls: list[str] = []

        def fake_execute(sql, params=None):
            executed_sqls.append(sql)

        ora_cur = MagicMock()
        ora_cur.execute.side_effect = fake_execute
        ora_cur.fetchone.side_effect = [None, fake_row]
        oconn = MagicMock()
        oconn.__enter__.return_value = oconn
        oconn.__exit__.return_value = False
        oconn.cursor.return_value.__enter__.return_value = ora_cur
        oconn.cursor.return_value.__exit__.return_value = False

        my_cur = MagicMock()
        my_cur.fetchone.return_value = None
        mconn = MagicMock()
        mconn.cursor.return_value.__enter__.return_value = my_cur
        mconn.cursor.return_value.__exit__.return_value = False

        with (
            patch.object(db_client, "_connect_oracle", return_value=oconn),
            patch.object(db_client, "_connect_mysql", return_value=mconn),
            patch("src.infrastructure.db_backend._oracle_history_month_suffixes", return_value=["DIC2026", "NOV2026"]),
        ):
            res = db_client.buscar_formulario("39628", "G1S", "0005588331", allow_expired=True)
        self.assertTrue(res.found)
        self.assertEqual(res.valor, 6000.0)
        self.assertEqual(res.modal_fields["ubcneg_trtrio_codigo"], "39730")
        self.assertEqual(len(executed_sqls), 2)
        self.assertIn("FROM HIST_FORMULARIOS_DIC2026 F", executed_sqls[1])
        self.assertIn("HIST_DETAFORM_DIC2026 DE", executed_sqls[1])

        # allow_expired=False NO consulta tablas históricas mensuales
        executed_sqls.clear()
        ora_cur.fetchone.side_effect = [None]
        with (
            patch.object(db_client, "_connect_oracle", return_value=oconn),
            patch("src.infrastructure.db_backend._oracle_history_month_suffixes", return_value=["DIC2026", "NOV2026"]),
        ):
            res_default = db_client.buscar_formulario("39628", "G1S", "0005588331", allow_expired=False)
        self.assertFalse(res_default.found)
        self.assertEqual(len(executed_sqls), 1)
        self.assertNotIn("HIST_FORMULARIOS_", executed_sqls[0])


class ZoomRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_gemini_model_cooldowns()

    def tearDown(self) -> None:
        reset_gemini_model_cooldowns()

    def test_prepare_zoom_crops_returns_three_views_for_all_focus_modes(self) -> None:
        import io
        from src.extraction.vision import prepare_zoom_crops_jpeg_bytes

        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "ticket.jpg"
            Image.new("RGB", (600, 1000), color=(240, 240, 240)).save(img_path)
            for focus in ("series", "anulado_mark", "price", "motivo"):
                views = prepare_zoom_crops_jpeg_bytes(img_path, focus)
                self.assertEqual(len(views), 3, msg=f"Focus {focus} debe generar 3 vistas")
                for raw in views:
                    with Image.open(io.BytesIO(raw)) as parsed_img:
                        self.assertEqual(parsed_img.format, "JPEG")
                        self.assertGreater(parsed_img.size[0], 0)
                        self.assertGreater(parsed_img.size[1], 0)

    def test_processor_zoom_retry_rescues_misread_series_not_found_in_oracle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            foto = tmp_path / "ticket.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(foto)

            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "dry_run", False)
            object.__setattr__(settings, "gemini_api_key", "test-key")

            misread = ExtractedTicket(
                es_anulacion=True,
                tiene_marca_anulado=True,
                serie="G1S",
                numero="0005123458",
                motivo="MAL IMPRESO",
                nota="Impresion incompleta (termino de rollo)",
                valor_foto=3000,
                confianza=0.90,
                motor="gemini:gemini-4-hydrogen",
            )
            corrected = misread.model_copy(
                update={"numero": "0005123453", "motor": "gemini:gemini-4-hydrogen+zoom:gemini-4-carbon"}
            )

            client = MagicMock()
            client.buscar_formulario.side_effect = [
                LookupResult(found=False, not_found=True, zona="39628", serie="G1S", numero="0005123458"),
                LookupResult(
                    found=True,
                    can_annul=True,
                    zona="39628",
                    serie="G1S",
                    numero="0005123453",
                    serie_completa="G1S0005123453",
                    fecha_sorteo="30/11/2099",
                    hora_final="23:00:00",
                    valor=3000.0,
                ),
            ]
            client.registrar_anulacion.return_value = (True, "32001", {}, "OK")

            proc = AnnulmentProcessor(settings=settings, client=client, storage=AuditStorage(tmp_path / "t.db"))
            with patch("src.business.processor.retry_ticket_with_zoom", return_value=corrected) as mock_zoom:
                outcome = proc.process_request(
                    zona="39628",
                    grupo="SERVIRED",
                    remitente="Ana",
                    texto_mensaje="",
                    foto_path=foto,
                    override_extraction=misread,
                )

            self.assertEqual(mock_zoom.call_count, 1)
            self.assertEqual(mock_zoom.call_args.kwargs["focus"], "series")
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.serie, "G1S")
            self.assertEqual(outcome.numero, "0005123453")
            self.assertEqual(outcome.codigo_generado, "32001")

    def test_processor_zoom_retry_rescues_missing_anulado_mark(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            foto = tmp_path / "ticket.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(foto)

            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "dry_run", False)
            object.__setattr__(settings, "gemini_api_key", "test-key")
            object.__setattr__(settings, "require_anulado_mark", True)

            unmarked = ExtractedTicket(
                es_anulacion=True,
                tiene_marca_anulado=False,
                serie="G1M",
                numero="0005802986",
                motivo="MAL IMPRESO",
                nota="Impresion incompleta (termino de rollo)",
                valor_foto=3332,
                confianza=0.95,
                motor="gemini:gemini-4-hydrogen",
            )
            marked = unmarked.model_copy(
                update={"tiene_marca_anulado": True, "motor": "gemini:gemini-4-hydrogen+zoom:gemini-4-carbon"}
            )

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39627",
                serie="G1M",
                numero="0005802986",
                serie_completa="G1M0005802986",
                fecha_sorteo="30/11/2099",
                hora_final="23:00:00",
                valor=3332.0,
            )
            client.registrar_anulacion.return_value = (True, "32002", {}, "OK")

            proc = AnnulmentProcessor(settings=settings, client=client, storage=AuditStorage(tmp_path / "t.db"))
            with patch("src.business.processor.retry_ticket_with_zoom", return_value=marked) as mock_zoom:
                outcome = proc.process_request(
                    zona="39627",
                    grupo="MULTIRED",
                    remitente="Dora",
                    texto_mensaje="",
                    foto_path=foto,
                    override_extraction=unmarked,
                )

            self.assertEqual(mock_zoom.call_count, 1)
            self.assertEqual(mock_zoom.call_args.kwargs["focus"], "anulado_mark")
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.codigo_generado, "32002")

    def test_processor_zoom_retry_rescues_price_mismatch_without_leaking_oracle_price(self) -> None:
        from src.extraction.vision import _build_zoom_retry_prompt

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            foto = tmp_path / "ticket.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(foto)

            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "dry_run", False)
            object.__setattr__(settings, "gemini_api_key", "test-key")

            wrong_price = ExtractedTicket(
                es_anulacion=True,
                tiene_marca_anulado=True,
                serie="G1S",
                numero="0003061885",
                motivo="BIEN IMPRESO",
                nota="Error en el valor del formulario",
                valor_foto=2000,
                confianza=0.92,
                motor="gemini:gemini-4-hydrogen",
            )
            fixed_price = wrong_price.model_copy(
                update={"valor_foto": 12000, "motor": "gemini:gemini-4-hydrogen+zoom:gemini-4-carbon"}
            )

            prompt_text, _ = _build_zoom_retry_prompt(
                focus="price",
                previous_ticket=wrong_price,
                message_text="",
                zona="39628",
                failure_reason="El precio leído en la foto ($2.000) no coincide. Por favor verifique y vuelva a enviarlo.",
                learning_context="",
            )
            self.assertNotIn("12000", prompt_text)
            self.assertNotIn("12.000", prompt_text)
            self.assertIn("2.000", prompt_text)

            client = MagicMock()
            client.buscar_formulario.return_value = LookupResult(
                found=True,
                can_annul=True,
                zona="39628",
                serie="G1S",
                numero="0003061885",
                serie_completa="G1S0003061885",
                fecha_sorteo="30/11/2099",
                hora_final="23:00:00",
                valor=12000.0,
            )
            client.registrar_anulacion.return_value = (True, "32003", {}, "OK")

            proc = AnnulmentProcessor(settings=settings, client=client, storage=AuditStorage(tmp_path / "t.db"))
            with patch("src.business.processor.retry_ticket_with_zoom", return_value=fixed_price) as mock_zoom:
                outcome = proc.process_request(
                    zona="39628",
                    grupo="SERVIRED",
                    remitente="Daniel",
                    texto_mensaje="",
                    foto_path=foto,
                    override_extraction=wrong_price,
                )

            self.assertEqual(mock_zoom.call_count, 1)
            self.assertEqual(mock_zoom.call_args.kwargs["focus"], "price")
            self.assertEqual(outcome.estado, "ANULADO")
            self.assertEqual(outcome.codigo_generado, "32003")

    def test_processor_zoom_retry_skipped_for_closed_or_already_annulled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            foto = tmp_path / "ticket.jpg"
            Image.new("RGB", (200, 300), color=(240, 240, 240)).save(foto)

            settings = _load_isolated_settings(tmp_path)
            object.__setattr__(settings, "dry_run", False)
            object.__setattr__(settings, "gemini_api_key", "test-key")

            ticket = ExtractedTicket(
                es_anulacion=True,
                tiene_marca_anulado=True,
                serie="G1S",
                numero="0005083322",
                motivo="BIEN IMPRESO",
                nota="Error en el valor del formulario",
                valor_foto=8000,
                confianza=0.95,
                motor="gemini:gemini-4-hydrogen",
            )

            for lookup in (
                LookupResult(
                    found=True,
                    closed=True,
                    can_annul=False,
                    zona="39628",
                    serie="G1S",
                    numero="0005083322",
                    loteria="VALLE",
                    fecha_sorteo="01/01/2026",
                    hora_final="10:00:00",
                    valor=8000.0,
                ),
                LookupResult(
                    found=True,
                    already_annulled=True,
                    existing_codigo="29999",
                    can_annul=False,
                    zona="39628",
                    serie="G1S",
                    numero="0005083322",
                    valor=8000.0,
                ),
            ):
                client = MagicMock()
                client.buscar_formulario.return_value = lookup
                proc = AnnulmentProcessor(settings=settings, client=client, storage=AuditStorage(tmp_path / f"{lookup.closed}.db"))
                with patch("src.business.processor.retry_ticket_with_zoom") as mock_zoom:
                    proc.process_request(
                        zona="39628",
                        grupo="SERVIRED",
                        remitente="Ana",
                        texto_mensaje="",
                        foto_path=foto,
                        override_extraction=ticket,
                    )
                self.assertEqual(mock_zoom.call_count, 0)


if __name__ == "__main__":
    unittest.main()

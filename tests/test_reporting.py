"""Pruebas unitarias para el módulo OOP de reportes personalizados."""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.business.processor import AnnulmentProcessor
from src.business.puntos_venta import PuntoVenta, PuntosVentaCatalog
from src.core.config import Settings
from src.infrastructure.storage import AuditStorage
from src.reporting import ReportFieldRegistry, ReportService
from src.transport.bridge_worker import handle_command


def _seed_storage(tmp_dir: str) -> tuple[AuditStorage, PuntosVentaCatalog]:
    storage = AuditStorage(Path(tmp_dir) / "audit.db")
    catalog = PuntosVentaCatalog(
        [
            PuntoVenta("39628", "39737", "Terranova 3", "JAMUNDI SUR", "Cra 10 # 5-20"),
            PuntoVenta("39628", "39710", "Portal Jamundi 2", "JAMUNDI CENTRO", "Calle 12 # 8-15"),
            PuntoVenta("39627", "17595", "Punto 88 Yumbo", "YUMBO NORTE", "Calle 8 # 4-30"),
        ]
    )

    id1 = storage.save_solicitud(
        wa_message_id="msg-rep-1",
        grupo="ANULADOS SERVIRED",
        zona="39628",
        remitente="Zandra",
        foto_path="",
        texto_mensaje="Anular Terranova 3 sin cedula",
        serie="100",
        numero="0809800710",
        motivo="MAL IMPRESO",
        nota="Informacion incompleta",
        observaciones="TERRANOVA 3 - SALIO SIN LA CEDULA DEL CAJERO",
        valor=4000.0,
        estado="ANULADO",
        codigo_generado="31001",
        detalle="OK",
        payload={
            "ubcneg_trtrio_codigo": "39737",
            "serie": "1000809800710",
            "consecutivo": "MYS0070831316",
            "loteria": "BOGOT",
            "fecha_sorteo": "31/12/2026",
            "hora_final": "18:15:00",
            "valor": "4000",
            "utilidad_c": "350",
            "documento_c": "31529715",
            "nombre_c": "ZANDRA VELASCO MOSQUERA",
            "login": "BOT_ANULADOS",
            "estado_entrega": "P",
        },
    )
    id2 = storage.save_solicitud(
        wa_message_id="msg-rep-2",
        grupo="ANULADOS SERVIRED",
        zona="39628",
        remitente="Ana",
        foto_path="",
        texto_mensaje="Anular error valor",
        serie="G1S",
        numero="0005307935",
        motivo="BIEN IMPRESO",
        nota="Error en el valor del formulario",
        observaciones="PORTAL JAMUNDI 2 - ERROR VALOR",
        valor=12000.0,
        estado="ANULADO",
        codigo_generado="31002",
        detalle="OK",
        payload={
            "ubcneg_trtrio_codigo": "39710",
            "serie": "G1S0005307935",
            "consecutivo": "MYS0070831999",
            "loteria": "VALLE",
            "fecha_sorteo": "17/12/2026",
            "hora_final": "22:00:00",
            "valor": "12000",
            "utilidad_c": "1000",
            "documento_c": "1114459185",
            "nombre_c": "ANA MARIA PEREZ",
            "login": "BOT_ANULADOS",
            "estado_entrega": "P",
        },
    )
    id3 = storage.save_solicitud(
        wa_message_id="msg-rep-3",
        grupo="ANULADOS MULTIRED",
        zona="39627",
        remitente="Luis",
        foto_path="",
        texto_mensaje="No imprimio la serie",
        serie="G1M",
        numero="0004984990",
        motivo="NO IMPRESO",
        nota="No imprimio la serie",
        observaciones="PUNTO 88 YUMBO - NO IMPRIMIO",
        valor=8000.0,
        estado="REVISION_MANUAL",
        codigo_generado="",
        detalle="Precio no coincide",
        payload={
            "ubcneg_trtrio_codigo": "17595",
            "serie": "G1M0004984990",
            "loteria": "ASSOL",
            "documento_c": "31529715",
            "nombre_c": "ZANDRA VELASCO MOSQUERA",
        },
    )
    with closing(storage._connect()) as conn, conn:
        conn.execute("UPDATE solicitudes SET created_at = ? WHERE id = ?", ("2026-12-17T09:15:00", id1))
        conn.execute("UPDATE solicitudes SET created_at = ? WHERE id = ?", ("2026-12-17T10:20:00", id2))
        conn.execute("UPDATE solicitudes SET created_at = ? WHERE id = ?", ("2026-12-16T16:40:00", id3))
    return (storage, catalog)


class ReportingModuleTests(unittest.TestCase):
    def test_field_registry_preserves_custom_order_and_sources(self) -> None:
        reg = ReportFieldRegistry()
        cols = reg.resolve_detail_columns(
            ["cedula_asesora", "punto_venta", "motivo", "grupo", "inexistente", "valor"],
            source="mysql",
        )
        # `grupo` es solo de fuente bot, se omite limpiamente en mysql preservando el orden del resto
        self.assertEqual([c.key for c in cols], ["cedula_asesora", "punto_venta", "motivo", "valor"])

        metrics = reg.resolve_metric_columns(["porcentaje", "anulados", "cantidad"])
        self.assertEqual([m.key for m in metrics], ["porcentaje", "anulados", "cantidad"])

    def test_sqlite_detail_filters_and_custom_column_projection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage, catalog = _seed_storage(tmp)
            service = ReportService(storage=storage, puntos_venta=catalog)

            # Filtrar por cédula de asesora, motivo y elegir columnas exactas
            res = service.generate(
                {
                    "source": "bot",
                    "report_type": "detail",
                    "date_from": "2026-12-16",
                    "date_to": "2026-12-17",
                    "motivos": ["MAL IMPRESO"],
                    "cedula_asesora": "31529715",
                    "pdv": "Terranova 3",
                    "fields": ["cedula_asesora", "nombre_asesora", "punto_venta", "codigo_pdv", "motivo", "valor"],
                }
            )
            self.assertEqual(res.total_matching, 1)
            self.assertEqual(
                [c["key"] for c in res.columns],
                ["cedula_asesora", "nombre_asesora", "punto_venta", "codigo_pdv", "motivo", "valor"],
            )
            row = res.rows[0]
            self.assertEqual(row["cedula_asesora"], "31529715")
            self.assertEqual(row["nombre_asesora"], "ZANDRA VELASCO MOSQUERA")
            self.assertEqual(row["punto_venta"], "Terranova 3")
            self.assertEqual(row["codigo_pdv"], "39737")
            self.assertEqual(row["valor"], 4000.0)
            self.assertEqual(res.summary["anulados"], 1)
            self.assertEqual(res.summary["valor_total"], 4000.0)

    def test_grouped_strategies_and_drilldown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage, catalog = _seed_storage(tmp)
            service = ReportService(storage=storage, puntos_venta=catalog)

            by_asesora = service.generate(
                {
                    "source": "bot",
                    "report_type": "by_asesora",
                    "date_from": "2026-12-16",
                    "date_to": "2026-12-17",
                    "metrics": ["cantidad", "anulados", "fallos", "valor_total", "motivo_principal"],
                    "sort_by": "cantidad",
                    "sort_dir": "desc",
                }
            )
            self.assertEqual(by_asesora.total_matching, 2)
            top = by_asesora.rows[0]
            self.assertEqual(top["cedula_asesora"], "31529715")
            self.assertEqual(top["cantidad"], 2)
            self.assertEqual(top["anulados"], 1)
            self.assertEqual(top["fallos"], 1)
            self.assertEqual(top["valor_total"], 12000.0)
            self.assertEqual(top["_drilldown"], {"filter_key": "cedula_asesora", "value": "31529715"})

            for rtype in ("by_motivo", "by_motivo_nota", "by_pdv", "by_day", "by_zona", "by_loteria", "by_estado"):
                grouped = service.generate(
                    {
                        "source": "bot",
                        "report_type": rtype,
                        "date_from": "2026-12-16",
                        "date_to": "2026-12-17",
                    }
                )
                self.assertGreaterEqual(grouped.total_matching, 1, msg=f"Falló {rtype}")

    def test_mysql_source_uses_mocked_cursor_and_resolves_pdv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage, catalog = _seed_storage(tmp)
            mock_cur = MagicMock()
            mock_cur.fetchall.return_value = [
                (
                    31001,
                    "17/12/2026",
                    "09:15:10",
                    "1000809800710",
                    "MYS0070831316",
                    "BOGOT",
                    "18:15:00",
                    "4000",
                    "350",
                    "31529715",
                    "ZANDRA VELASCO MOSQUERA",
                    "MAL IMPRESO",
                    "",
                    "P",
                    "BOT_ANULADOS",
                    "BOT_ANULADOS",
                    "Informacion incompleta",
                    "TERRANOVA 3 - SALIO SIN LA CEDULA",
                ),
            ]
            mock_conn = MagicMock()
            mock_conn.cursor.return_value.__enter__.return_value = mock_cur
            mock_db_client = MagicMock()
            mock_db_client._connect_mysql.return_value = mock_conn

            service = ReportService(storage=storage, db_client=mock_db_client, puntos_venta=catalog)
            res = service.generate(
                {
                    "source": "mysql",
                    "report_type": "detail",
                    "date_from": "2026-12-17",
                    "date_to": "2026-12-17",
                    "zona": "39628",
                    "cedula_asesora": "31529715",
                    "fields": ["fecha", "codigo_generado", "punto_venta", "codigo_pdv", "cedula_asesora", "valor", "estado"],
                }
            )
            self.assertEqual(res.total_matching, 1)
            executed_sql = mock_cur.execute.call_args[0][0]
            self.assertIn("%%d/%%m/%%Y", executed_sql)
            row = res.rows[0]
            self.assertEqual(row["fecha"], "2026-12-17")
            self.assertEqual(row["codigo_pdv"], "39737")
            self.assertEqual(row["punto_venta"], "Terranova 3")
            self.assertEqual(row["estado"], "REGISTRADO")
            self.assertEqual(row["valor"], 4000.0)

    def test_exporters_csv_xlsx_json_respect_selected_columns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage, catalog = _seed_storage(tmp)
            service = ReportService(storage=storage, puntos_venta=catalog)
            query = {
                "source": "bot",
                "report_type": "detail",
                "date_from": "2026-12-17",
                "date_to": "2026-12-17",
                "fields": ["codigo_generado", "punto_venta", "cedula_asesora", "motivo", "valor"],
            }

            csv_bytes, csv_mime, csv_name = service.export(query, "csv")
            self.assertIn("text/csv", csv_mime)
            self.assertTrue(csv_name.endswith(".csv"))
            reader = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
            self.assertEqual(
                reader[0],
                ["Código anulación", "Punto de Venta", "Cédula Asesora", "Motivo", "Valor"],
            )
            self.assertEqual(len(reader), 3)

            xlsx_bytes, xlsx_mime, xlsx_name = service.export(query, "xlsx")
            self.assertIn("spreadsheetml", xlsx_mime)
            self.assertTrue(xlsx_name.endswith(".xlsx"))
            with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
                names = set(zf.namelist())
                self.assertIn("xl/worksheets/sheet1.xml", names)
                self.assertIn("xl/worksheets/sheet2.xml", names)
                sheet1 = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
                texts = [el.text for el in sheet1.iter() if el.tag.endswith("}t")]
                self.assertIn("Cédula Asesora", texts)
                self.assertIn("Terranova 3", texts)

            json_bytes, json_mime, _ = service.export(query, "json")
            self.assertIn("application/json", json_mime)
            parsed = json.loads(json_bytes.decode("utf-8"))
            self.assertEqual(parsed["total_matching"], 2)

    def test_bridge_worker_commands_metadata_query_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage, catalog = _seed_storage(tmp)
            with patch.dict(os.environ, {}, clear=True):
                settings = Settings.load(Path(tmp))
            processor = AnnulmentProcessor(settings=settings, client=MagicMock(), storage=storage)
            processor.puntos_venta = catalog
            log = MagicMock()

            meta_resp = handle_command({"id": 1, "cmd": "get_report_metadata"}, processor, log)
            self.assertEqual(meta_resp["type"], "report_metadata")
            self.assertGreaterEqual(len(meta_resp["metadata"]["report_types"]), 9)
            self.assertGreaterEqual(len(meta_resp["metadata"]["pdvs"]), 3)

            rep_resp = handle_command(
                {
                    "id": 2,
                    "cmd": "run_custom_report",
                    "query": {
                        "source": "bot",
                        "report_type": "by_pdv",
                        "date_from": "2026-12-16",
                        "date_to": "2026-12-17",
                    },
                },
                processor,
                log,
            )
            self.assertEqual(rep_resp["type"], "custom_report")
            self.assertEqual(rep_resp["report"]["total_matching"], 3)

            exp_resp = handle_command(
                {
                    "id": 3,
                    "cmd": "export_custom_report",
                    "format": "xlsx",
                    "query": {
                        "source": "bot",
                        "report_type": "detail",
                        "date_from": "2026-12-17",
                        "date_to": "2026-12-17",
                    },
                },
                processor,
                log,
            )
            self.assertEqual(exp_resp["type"], "custom_report_export")
            raw_xlsx = base64.b64decode(exp_resp["data_base64"])
            self.assertTrue(raw_xlsx.startswith(b"PK"))


if __name__ == "__main__":
    unittest.main()

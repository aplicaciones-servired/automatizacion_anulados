"""Fuentes de datos OOP para reportes (SQLite local del bot y MySQL de producción)."""

from __future__ import annotations

import json
import sqlite3
from abc import ABC, abstractmethod
from contextlib import closing
from datetime import datetime
from typing import Any

from src.business.puntos_venta import PuntosVentaCatalog
from src.core.models import ZONA_NAMES
from src.infrastructure.storage import AuditStorage
from src.reporting.query import ReportFilter, ReportRow

_TABLE_BY_ZONA: dict[str, tuple[str, str]] = {
    "39628": ("ANULADOS_NEW_JAMUNDI", "SERVIRED"),
    "39627": ("ANULADOS_NEW_YUMBO", "MULTIRED"),
}


def _to_float(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    clean = str(val).strip().replace("$", "").replace(" ", "").replace(",", "")
    try:
        return float(clean)
    except ValueError:
        return 0.0


def _iso_from_dmy_or_iso(raw: str) -> str:
    clean = (raw or "").strip()
    if not clean:
        return ""
    if len(clean) >= 10 and clean[4:5] == "-" and clean[7:8] == "-":
        return clean[:10]
    for fmt in ("%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(clean[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return clean[:10]


def _split_serie_completa(serie_completa: str) -> tuple[str, str]:
    clean = (serie_completa or "").strip().upper()
    if not clean:
        return ("", "")
    for prefix in ("G1S", "G1M", "100", "200"):
        if clean.startswith(prefix):
            return (prefix, clean[len(prefix) :])
    return (clean[:3], clean[3:])


class BaseReportDataSource(ABC):
    """Contrato común para fuentes de datos consultables por `ReportService`."""

    def __init__(self, puntos_venta: PuntosVentaCatalog | None = None) -> None:
        self.puntos_venta = puntos_venta

    @abstractmethod
    def fetch_rows(self, flt: ReportFilter) -> list[ReportRow]:
        """Obtiene filas canónicas en el rango de fechas y zona solicitados."""

    def _resolve_pdv(
        self,
        *,
        zona: str,
        pdv_code: str = "",
        text_hint: str = "",
    ) -> tuple[str, str, str]:
        """Retorna `(nombre_pdv, codigo_pdv, subzona)` usando catálogo oficial y respaldo de texto."""
        code_clean = "".join(ch for ch in str(pdv_code or "") if ch.isdigit())
        catalog = self.puntos_venta
        if catalog is not None:
            pv = None
            if code_clean:
                pv = catalog.get_by_codigo(code_clean, zona=zona) or catalog.get_by_codigo(code_clean)
            if pv is None and text_hint:
                pv = catalog.match_in_text(text_hint, zona=zona)
            if pv is not None:
                return (pv.nombre_pdv, pv.codigo_pdv, pv.subzona)

        if code_clean:
            return (f"PDV {code_clean}", code_clean, "")
        return ("", "", "")


class SqliteReportDataSource(BaseReportDataSource):
    """Fuente de datos sobre la tabla `solicitudes` en SQLite del bot."""

    def __init__(self, storage: AuditStorage, puntos_venta: PuntosVentaCatalog | None = None) -> None:
        super().__init__(puntos_venta=puntos_venta)
        self.storage = storage

    def fetch_rows(self, flt: ReportFilter) -> list[ReportRow]:
        where_parts: list[str] = ["1=1"]
        params: list[Any] = []
        if flt.date_from and flt.date_to:
            where_parts.append("substr(created_at, 1, 10) BETWEEN ? AND ?")
            params.extend([flt.date_from, flt.date_to])
        elif flt.date_from:
            where_parts.append("substr(created_at, 1, 10) >= ?")
            params.append(flt.date_from)
        elif flt.date_to:
            where_parts.append("substr(created_at, 1, 10) <= ?")
            params.append(flt.date_to)
        if flt.zona:
            where_parts.append("zona = ?")
            params.append(flt.zona)

        where_sql = " AND ".join(where_parts)
        rows: list[ReportRow] = []
        with closing(sqlite3.connect(self.storage.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            db_rows = conn.execute(
                f"SELECT * FROM solicitudes WHERE {where_sql} ORDER BY id DESC",
                params,
            ).fetchall()

        for row in db_rows:
            payload: dict[str, Any] = {}
            raw_payload = row["payload_json"]
            if raw_payload:
                try:
                    parsed = json.loads(raw_payload)
                    if isinstance(parsed, dict):
                        payload = parsed
                except ValueError:
                    payload = {}

            created_at = str(row["created_at"] or "")
            zona = str(row["zona"] or "")
            serie = str(row["serie"] or "").upper()
            numero = str(row["numero"] or "")
            serie_completa = str(payload.get("serie") or f"{serie}{numero}").strip().upper()
            obs = str(row["observaciones"] or "")
            texto_msg = str(row["texto_mensaje"] or "")
            pdv_code_raw = str(payload.get("ubcneg_trtrio_codigo") or "").strip()
            pdv_name, pdv_code, subzona = self._resolve_pdv(
                zona=zona,
                pdv_code=pdv_code_raw,
                text_hint=f"{obs} {texto_msg}",
            )
            fecha = created_at[:10]
            hora = created_at[11:19] if len(created_at) >= 19 else ""

            rows.append(
                ReportRow(
                    id=int(row["id"]),
                    source="bot",
                    fecha=fecha,
                    hora=hora,
                    created_at=created_at,
                    zona=zona,
                    empresa=ZONA_NAMES.get(zona, zona),
                    codigo_generado=str(row["codigo_generado"] or ""),
                    serie=serie,
                    numero=numero,
                    serie_completa=serie_completa,
                    consecutivo=str(payload.get("consecutivo") or ""),
                    motivo=str(row["motivo"] or "").upper(),
                    nota=str(row["nota"] or ""),
                    punto_venta=pdv_name,
                    codigo_pdv=pdv_code,
                    subzona=subzona,
                    cedula_asesora=str(payload.get("documento_c") or "").strip(),
                    nombre_asesora=str(payload.get("nombre_c") or "").strip(),
                    valor=_to_float(row["valor"] if row["valor"] is not None else payload.get("valor")),
                    utilidad=_to_float(payload.get("utilidad_c")),
                    loteria=str(payload.get("loteria") or "").strip(),
                    fecha_sorteo=_iso_from_dmy_or_iso(str(payload.get("fecha_sorteo") or "")),
                    hora_final=str(payload.get("hora_final") or "").strip(),
                    estado=str(row["estado"] or "").upper(),
                    estado_entrega=str(payload.get("estado_entrega") or "").strip(),
                    creador=str(payload.get("login") or payload.get("creador_r") or "").strip(),
                    grupo=str(row["grupo"] or ""),
                    remitente=str(row["remitente"] or ""),
                    observaciones=obs,
                    detalle=str(row["detalle"] or ""),
                    resuelto_at=str(row["resuelto_at"] or ""),
                )
            )
        return rows


class MySqlReportDataSource(BaseReportDataSource):
    """Fuente de datos directa sobre `ANULADOS_NEW_JAMUNDI` y `ANULADOS_NEW_YUMBO`."""

    def __init__(
        self,
        db_client: Any,
        storage: AuditStorage | None = None,
        puntos_venta: PuntosVentaCatalog | None = None,
    ) -> None:
        super().__init__(puntos_venta=puntos_venta)
        self.db_client = db_client
        self.storage = storage

    def _build_sqlite_pdv_index(self) -> dict[tuple[str, str], str]:
        """Construye un índice `(zona, serie_completa) -> codigo_pdv` desde auditoría local."""
        index: dict[tuple[str, str], str] = {}
        if self.storage is None:
            return index
        try:
            with closing(sqlite3.connect(self.storage.db_path)) as conn:
                conn.row_factory = sqlite3.Row
                for row in conn.execute(
                    """
                    SELECT zona, serie, numero, payload_json
                    FROM solicitudes
                    WHERE COALESCE(payload_json, '') != ''
                    """
                ):
                    try:
                        payload = json.loads(row["payload_json"])
                    except ValueError:
                        continue
                    if not isinstance(payload, dict):
                        continue
                    code = str(payload.get("ubcneg_trtrio_codigo") or "").strip()
                    if not code:
                        continue
                    serie_full = str(payload.get("serie") or f"{row['serie'] or ''}{row['numero'] or ''}").strip().upper()
                    if serie_full:
                        index[(str(row["zona"] or ""), serie_full)] = code
        except Exception:
            return {}
        return index

    def fetch_rows(self, flt: ReportFilter) -> list[ReportRow]:
        if not hasattr(self.db_client, "_connect_mysql"):
            raise RuntimeError(
                "El modo actual (web) no tiene conexión directa MySQL; seleccione 'Bitácora del Bot (SQLite)'."
            )

        zonas = [flt.zona] if flt.zona in _TABLE_BY_ZONA else ["39628", "39627"]
        pdv_index = self._build_sqlite_pdv_index()
        rows: list[ReportRow] = []

        where_parts: list[str] = ["1=1"]
        params: list[Any] = []
        if flt.date_from and flt.date_to:
            where_parts.append("STR_TO_DATE(FECHA, '%%d/%%m/%%Y') BETWEEN %s AND %s")
            params.extend([flt.date_from, flt.date_to])
        elif flt.date_from:
            where_parts.append("STR_TO_DATE(FECHA, '%%d/%%m/%%Y') >= %s")
            params.append(flt.date_from)
        elif flt.date_to:
            where_parts.append("STR_TO_DATE(FECHA, '%%d/%%m/%%Y') <= %s")
            params.append(flt.date_to)
        where_sql = " AND ".join(where_parts)

        mconn = self.db_client._connect_mysql()
        try:
            with mconn.cursor() as cur:
                for zona in zonas:
                    table_name, empresa = _TABLE_BY_ZONA[zona]
                    sql = (
                        f"SELECT CODIGO, FECHA, HORA, SERIE, CONSECUTIVO, LOTERIA, HORA_FINAL, "
                        f"VALOR, UTILIDAD_C, DOCUMENTO_C, NOMBRE_C, MOTIVO, ESTADO, ESTADO_ENTREGA, "
                        f"LOGIN, CREADOR_R, NOTA, OBSERVACIONES_REGISTRO "
                        f"FROM `{table_name}` WHERE {where_sql} "
                        f"ORDER BY CODIGO DESC LIMIT 20000"
                    )
                    if params:
                        cur.execute(sql, tuple(params))
                    else:
                        cur.execute(sql)
                    for item in cur.fetchall() or ():
                        codigo = str(item[0] or "")
                        fecha_iso = _iso_from_dmy_or_iso(str(item[1] or ""))
                        hora = str(item[2] or "").strip()
                        serie_completa = str(item[3] or "").strip().upper()
                        serie, numero = _split_serie_completa(serie_completa)
                        obs = str(item[17] or "").strip()
                        pdv_code_hint = pdv_index.get((zona, serie_completa), "")
                        pdv_name, pdv_code, subzona = self._resolve_pdv(
                            zona=zona,
                            pdv_code=pdv_code_hint,
                            text_hint=obs,
                        )
                        estado_raw = str(item[12] or "").strip().upper()
                        estado_norm = estado_raw or "REGISTRADO"
                        creador = str(item[14] or item[15] or "").strip()

                        rows.append(
                            ReportRow(
                                id=None,
                                source="mysql",
                                fecha=fecha_iso,
                                hora=hora,
                                created_at=f"{fecha_iso}T{hora}" if fecha_iso and hora else fecha_iso,
                                zona=zona,
                                empresa=empresa,
                                codigo_generado=codigo,
                                serie=serie,
                                numero=numero,
                                serie_completa=serie_completa,
                                consecutivo=str(item[4] or "").strip(),
                                motivo=str(item[11] or "").strip().upper(),
                                nota=str(item[16] or "").strip(),
                                punto_venta=pdv_name,
                                codigo_pdv=pdv_code,
                                subzona=subzona,
                                cedula_asesora=str(item[9] or "").strip(),
                                nombre_asesora=str(item[10] or "").strip(),
                                valor=_to_float(item[7]),
                                utilidad=_to_float(item[8]),
                                loteria=str(item[5] or "").strip(),
                                hora_final=str(item[6] or "").strip(),
                                estado=estado_norm,
                                estado_entrega=str(item[13] or "").strip(),
                                creador=creador,
                                observaciones=obs,
                            )
                        )
        finally:
            mconn.close()

        return rows


class ReportDataSourceFactory:
    """Fábrica OOP que instancia la fuente de datos solicitada."""

    def __init__(
        self,
        *,
        storage: AuditStorage,
        db_client: Any = None,
        puntos_venta: PuntosVentaCatalog | None = None,
    ) -> None:
        self.storage = storage
        self.db_client = db_client
        self.puntos_venta = puntos_venta

    def create(self, source: str) -> BaseReportDataSource:
        src = (source or "bot").strip().lower()
        if src == "mysql":
            return MySqlReportDataSource(
                db_client=self.db_client,
                storage=self.storage,
                puntos_venta=self.puntos_venta,
            )
        return SqliteReportDataSource(
            storage=self.storage,
            puntos_venta=self.puntos_venta,
        )

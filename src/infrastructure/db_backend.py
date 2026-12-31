"""Backend directo a bases de datos: consulta Oracle (`BDMM028`) y registro MySQL (`GAMBLE`)."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import oracledb
import pymysql

from src.core.config import Settings
from src.infrastructure.control_anulados import ControlAnuladosClient
from src.core.models import LookupResult, VALID_MOTIVOS, VALID_NOTAS, normalize_numero
from src.business.rules import _now_bogota, parse_cierre_datetime

logger = logging.getLogger(__name__)

def _parse_mysql_fechasys(fecha_ddmmyyyy: str, hora_hhmmss: str) -> str:
    """Convierte `DD/MM/YYYY` + `HH:MM:SS` a formato MySQL `YYYY-MM-DD HH:MM:SS`."""
    f_clean = (fecha_ddmmyyyy or "").strip()
    h_clean = (hora_hhmmss or "").strip() or "00:00:00"
    if len(h_clean) == 5:
        h_clean = f"{h_clean}:00"
    try:
        dt = datetime.strptime(f"{f_clean} {h_clean}", "%d/%m/%Y %H:%M:%S")
    except ValueError:
        dt = datetime.strptime(f"{f_clean} {h_clean}", "%Y-%m-%d %H:%M:%S")
    return dt.strftime("%Y-%m-%d %H:%M:%S")


_ORACLE_THICK_READY = False

_TABLE_BY_ZONA: dict[str, tuple[str, str, str]] = {
    "39628": ("ANULADOS_NEW_JAMUNDI", "HIST_ANULADOS_NEW_JAMUNDI", "SERVIRED (Jamundi)"),
    "39627": ("ANULADOS_NEW_YUMBO", "HIST_ANULADOS_NEW_YUMBO", "MULTIRED (Yumbo)"),
}

_ORACLE_LOOKUP_SQL = """
SELECT TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'America/Bogota', 'DD/MM/YYYY') FECHA,
       TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'America/Bogota', 'HH24:MI:SS') HORA,
       CST.SERIE_KARDEX,
       CST.CONSECUTIVO,
       LO.NOMBRECORTO,
       CST.HORAFINALVENTA,
       CST.TOTALPAGADO,
       CST.UTILIDAD,
       CST.DOCUMENTO_VENDEDOR,
       UPPER(CST.VENDEDOR) VENDEDOR,
       CST.HORA_CONSULTA,
       TO_CHAR(TRUNC(NVL(CST.FECHASORTEO, LO.FECHASORTEO)), 'DD/MM/YYYY') FECHA_SORTEO,
       CST.LOTERY CODIGO_LOTERIA,
       LO.NOMBRE NOMBRE_LOTERIA,
       LO.DIA DIA_CIERRE,
       CST.CODIGO_TIPOJUEGO,
       CST.PRODUCT_CODIGO,
       CST.ES_EXENTO_MINIMO,
       CST.UBCNEG_TRTRIO_CODIGO
FROM (
    SELECT F.FECHA,
           F.FECHASORTEO,
           F.SERIE || F.NUMERO SERIE_KARDEX,
           F.SERIE_CONSTVO || F.NUMERO_CONSTVO CONSECUTIVO,
           MIN(LO.CODIGO) LOTERY,
           MIN(LO.HORAFINALVENTA) HORAFINALVENTA,
           F.TOTALPAGADO,
           ROUND(
               (F.TOTALPAGADO *
                (GAMBLE.FUNPORCENTAJEUTILIDAD(
                    F.PRS_DOCUMENTO,
                    F.CODIGO_TIPOJUEGO
                ) / 100)) / 1.19,
               2
           ) UTILIDAD,
           F.PRS_DOCUMENTO DOCUMENTO_VENDEDOR,
           PE.NOMBRES || ' ' || PE.APELLIDO1 || ' ' || PE.APELLIDO2 VENDEDOR,
           TO_CHAR(SYSTIMESTAMP AT TIME ZONE 'America/Bogota', 'HH24:MI:SS') HORA_CONSULTA,
           F.CODIGO_TIPOJUEGO,
           F.UBCNEG_TRTRIO_CODIGO,
           MIN(DE.PRDLOT_PRODUCT_CODIGO) PRODUCT_CODIGO,
           MIN(CASE
                 WHEN LO.CODIGO IN (306, 308)
                   OR UPPER(LO.NOMBRE) LIKE '%DOMINGUERO%'
                   OR UPPER(LO.NOMBRE) LIKE '%QUINCENAZO%'
                 THEN 1 ELSE 0
               END) ES_EXENTO_MINIMO
    FROM formularios F,
         detalleformularios DE,
         loteries LO,
         personas PE
    WHERE F.SERIE = DE.FRM_SERIE
      AND F.NUMERO = DE.FRM_NUMERO
      AND LO.CODIGO = DE.PRDLOT_LTRY_CODIGO
      AND PE.DOCUMENTO = F.PRS_DOCUMENTO
      AND F.DAT_DTO_CODLA_ELABORACION_PARA = '17'
      AND F.ZONA = :zona
      AND F.FECHASORTEO >= TRUNC(CAST(SYSTIMESTAMP AT TIME ZONE 'America/Bogota' AS DATE))
      AND F.SERIE = :serie
      AND F.NUMERO = :numero
      AND F.TOTALPAGADO > 0
    GROUP BY F.FECHA,
             F.FECHASORTEO,
             F.SERIE || F.NUMERO,
             F.SERIE_CONSTVO || F.NUMERO_CONSTVO,
             F.TOTALPAGADO,
             F.PRS_DOCUMENTO,
             F.CODIGO_TIPOJUEGO,
             F.UBCNEG_TRTRIO_CODIGO,
             GAMBLE.FUNPORCENTAJEUTILIDAD(
                 F.PRS_DOCUMENTO,
                 F.CODIGO_TIPOJUEGO
             ),
             PE.NOMBRES || ' ' || PE.APELLIDO1 || ' ' || PE.APELLIDO2,
             F.DAT_DTO_CODLA_ELABORACION_PARA
) CST,
LOTERIES LO
WHERE LO.CODIGO = CST.LOTERY
"""

_ORACLE_LOOKUP_SQL_ALLOW_EXPIRED = _ORACLE_LOOKUP_SQL.replace(
    "      AND F.FECHASORTEO >= TRUNC(CAST(SYSTIMESTAMP AT TIME ZONE 'America/Bogota' AS DATE))\n",
    "",
).replace(
    "WHERE LO.CODIGO = CST.LOTERY",
    "WHERE LO.CODIGO = CST.LOTERY\nORDER BY CST.FECHASORTEO DESC, CST.FECHA DESC",
)

_ORACLE_MONTH_ES: tuple[str, ...] = (
    "ENE",
    "FEB",
    "MAR",
    "ABR",
    "MAY",
    "JUN",
    "JUL",
    "AGO",
    "SEP",
    "OCT",
    "NOV",
    "DIC",
)


def _oracle_history_month_suffixes(ref_dt: datetime | None = None) -> list[str]:
    """Devuelve sufijos mensuales `[MES_ACTUAL, MES_ANTERIOR]` para `HIST_FORMULARIOS_*` (ej. `['DIC2026', 'NOV2026']`)."""
    now = ref_dt.replace(tzinfo=None) if ref_dt else _now_bogota()
    cur_year, cur_month = now.year, now.month
    prev_year, prev_month = (cur_year - 1, 12) if cur_month == 1 else (cur_year, cur_month - 1)
    return [
        f"{_ORACLE_MONTH_ES[cur_month - 1]}{cur_year}",
        f"{_ORACLE_MONTH_ES[prev_month - 1]}{prev_year}",
    ]


def _build_oracle_lookup_sql(
    form_table: str = "formularios",
    det_table: str = "detalleformularios",
    *,
    allow_expired: bool = False,
) -> str:
    """Construye la consulta Oracle reemplazando tablas activas por históricas mensuales si aplica."""
    base_sql = _ORACLE_LOOKUP_SQL_ALLOW_EXPIRED if allow_expired else _ORACLE_LOOKUP_SQL
    if form_table == "formularios" and det_table == "detalleformularios":
        return base_sql
    return base_sql.replace(
        "FROM formularios F,\n         detalleformularios DE,",
        f"FROM {form_table} F,\n         {det_table} DE,",
    )


def _ensure_oracle_client(lib_dir: str = "") -> None:
    """Inicializa `oracledb` en modo thick cuando se requiere conectar a Oracle 11g."""
    global _ORACLE_THICK_READY
    if _ORACLE_THICK_READY or not oracledb.is_thin_mode():
        _ORACLE_THICK_READY = True
        return

    resolved = (lib_dir or "").strip()
    if not resolved or not Path(resolved).exists():
        for candidate in (
            Path("/opt/oracle/instantclient"),
            Path(r"C:\app\Aplicaciones\product\21c\dbhomeXE\bin"),
        ):
            if candidate.exists():
                resolved = str(candidate)
                break

    if resolved:
        path_obj = Path(resolved)
        if path_obj.name.lower() == "bin" and not os.environ.get("ORACLE_HOME"):
            os.environ["ORACLE_HOME"] = str(path_obj.parent)
        oracledb.init_oracle_client(lib_dir=resolved)
    else:
        oracledb.init_oracle_client()
    _ORACLE_THICK_READY = True


def _as_str(val: object, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, datetime):
        return val.strftime("%H:%M:%S")
    if isinstance(val, Decimal):
        if val == val.to_integral_value():
            return str(int(val))
        return format(val.normalize(), "f")
    if isinstance(val, float):
        return str(int(val)) if val.is_integer() else str(val)
    return str(val).strip()


def _as_float(val: object) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)  # type: ignore[arg-type]
    except Exception:
        return None


class DirectAnuladosDBClient:
    """Cliente directo a Oracle (lectura + `UBCNEG_TRTRIO_CODIGO`) y MySQL (registro + historial)."""

    def __init__(
        self,
        *,
        oracle_host: str,
        oracle_port: int,
        oracle_sid: str,
        oracle_user: str,
        oracle_pass: str,
        oracle_client_dir: str = "",
        mysql_host: str,
        mysql_port: int,
        mysql_db: str,
        mysql_user: str,
        mysql_pass: str,
        bot_user_label: str = "BOT_ANULADOS",
    ) -> None:
        self.oracle_host = oracle_host
        self.oracle_port = oracle_port
        self.oracle_sid = oracle_sid
        self.oracle_user = oracle_user
        self.oracle_pass = oracle_pass
        self.oracle_client_dir = oracle_client_dir
        self.mysql_host = mysql_host
        self.mysql_port = mysql_port
        self.mysql_db = mysql_db
        self.mysql_user = mysql_user
        self.mysql_pass = mysql_pass
        self.bot_user_label = (bot_user_label or "BOT_ANULADOS").strip()

    @classmethod
    def from_settings(cls, settings: Settings) -> "DirectAnuladosDBClient":
        return cls(
            oracle_host=settings.oracle_host,
            oracle_port=settings.oracle_port,
            oracle_sid=settings.oracle_sid,
            oracle_user=settings.oracle_user,
            oracle_pass=settings.oracle_pass,
            oracle_client_dir=settings.oracle_client_dir,
            mysql_host=settings.mysql_host,
            mysql_port=settings.mysql_port,
            mysql_db=settings.mysql_db,
            mysql_user=settings.mysql_user,
            mysql_pass=settings.mysql_pass,
            bot_user_label=settings.bot_db_user_label,
        )

    def _connect_oracle(self):
        if not (self.oracle_host and self.oracle_sid and self.oracle_user and self.oracle_pass):
            raise RuntimeError("Faltan credenciales ORACLE_* en el archivo .env.")
        _ensure_oracle_client(self.oracle_client_dir)
        dsn = oracledb.makedsn(self.oracle_host, self.oracle_port, sid=self.oracle_sid)
        return oracledb.connect(user=self.oracle_user, password=self.oracle_pass, dsn=dsn)

    def _connect_mysql(self):
        if not (self.mysql_host and self.mysql_db and self.mysql_user and self.mysql_pass):
            raise RuntimeError("Faltan credenciales MYSQL_* en el archivo .env.")
        return pymysql.connect(
            host=self.mysql_host,
            port=self.mysql_port,
            user=self.mysql_user,
            password=self.mysql_pass,
            database=self.mysql_db,
            charset="utf8",
            autocommit=False,
            connect_timeout=15,
        )

    def login(self) -> None:
        """Verifica conectividad con Oracle y MySQL al iniciar el bot."""
        with self._connect_oracle() as oconn:
            with oconn.cursor() as cur:
                cur.execute("SELECT 1 FROM DUAL")
                cur.fetchone()

        mconn = self._connect_mysql()
        try:
            with mconn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            mconn.close()

        logger.info(
            "Conexión directa verificada: Oracle (%s:%s/%s) y MySQL (%s:%s/%s).",
            self.oracle_host,
            self.oracle_port,
            self.oracle_sid,
            self.mysql_host,
            self.mysql_port,
            self.mysql_db,
        )

    def buscar_formulario(
        self,
        zona: str,
        serie: str,
        numero: str,
        *,
        allow_expired: bool = False,
    ) -> LookupResult:
        """Consulta el formulario en Oracle (incluyendo `UBCNEG_TRTRIO_CODIGO`) y verifica duplicado en MySQL."""
        zona_norm = str(zona).strip()
        if zona_norm not in _TABLE_BY_ZONA:
            raise ValueError(f"Zona desconocida: {zona_norm}")

        serie_norm = str(serie).strip().upper()
        num_norm = normalize_numero(numero)
        tabla_destino, _, _ = _TABLE_BY_ZONA[zona_norm]
        query_sql = _ORACLE_LOOKUP_SQL_ALLOW_EXPIRED if allow_expired else _ORACLE_LOOKUP_SQL

        row = None
        with self._connect_oracle() as oconn:
            with oconn.cursor() as cur:
                cur.execute(query_sql, {"zona": zona_norm, "serie": serie_norm, "numero": num_norm})
                row = cur.fetchone()
                if not row and allow_expired:
                    for suffix in _oracle_history_month_suffixes():
                        hist_form = f"HIST_FORMULARIOS_{suffix}"
                        hist_det = f"HIST_DETAFORM_{suffix}"
                        hist_sql = _build_oracle_lookup_sql(hist_form, hist_det, allow_expired=True)
                        try:
                            cur.execute(hist_sql, {"zona": zona_norm, "serie": serie_norm, "numero": num_norm})
                            row = cur.fetchone()
                            if row:
                                logger.info(
                                    "Formulario %s%s encontrado en histórico Oracle %s/%s (zona=%s).",
                                    serie_norm,
                                    num_norm,
                                    hist_form,
                                    hist_det,
                                    zona_norm,
                                )
                                break
                        except Exception as exc:
                            if "ORA-00942" in str(exc):
                                continue
                            raise

        if not row:
            return LookupResult(
                found=False,
                not_found=True,
                can_annul=False,
                zona=zona_norm,
                serie=serie_norm,
                numero=num_norm,
                alert_message="El formulario no existe, Por favor enviar una fotomo mas clara donde se vea el motivo y la serie bien.",
            )

        fecha = _as_str(row[0])
        hora = _as_str(row[1])
        serie_kardex = _as_str(row[2]).upper()
        consecutivo = _as_str(row[3])
        nombre_corto = _as_str(row[4])
        hora_final = _as_str(row[5])
        total_pagado = _as_float(row[6])
        utilidad = _as_float(row[7])
        doc_vendedor = _as_str(row[8])
        vendedor = _as_str(row[9])
        hora_consulta = _as_str(row[10])
        fecha_sorteo = _as_str(row[11])
        codigo_loteria = _as_str(row[12])
        nombre_loteria = _as_str(row[13])
        dia_cierre = _as_str(row[14])
        codigo_tipojuego = _as_str(row[15])
        product_codigo = _as_str(row[16])
        es_exento_minimo = _as_str(row[17], "0")
        ubcneg_codigo = _as_str(row[18])

        already_annulled = False
        existing_codigo: str | None = None
        alert_message = ""
        estado_badge = ""

        mconn = self._connect_mysql()
        try:
            with mconn.cursor() as cur:
                cur.execute(
                    f"SELECT CODIGO, FECHA, MOTIVO, ESTADO, CREADOR_R FROM `{tabla_destino}` WHERE SERIE = %s LIMIT 1",
                    (serie_kardex,),
                )
                dup = cur.fetchone()
                if dup:
                    already_annulled = True
                    existing_codigo = str(dup[0])
                    ex_motivo = _as_str(dup[2])
                    ex_estado = _as_str(dup[3]) or "PENDIENTE"
                    ex_creador = _as_str(dup[4])
                    estado_badge = "YA REGISTRADO"
                    alert_message = (
                        f"Este formulario ({serie_kardex}) ya se encuentra registrado como anulado con codigo "
                        f"#{existing_codigo} ({ex_motivo} · Estado: {ex_estado} · Por: {ex_creador})."
                    )
        finally:
            mconn.close()

        closed = False
        cierre_dt = parse_cierre_datetime(fecha_sorteo, hora_final, dia_cierre=dia_cierre)
        if cierre_dt is not None and _now_bogota() >= cierre_dt:
            closed = True
            if not alert_message:
                estado_badge = "CERRADA"
                alert_message = (
                    f"NO ES POSIBLE REALIZAR LA ANULACIÓN. La fecha y hora límite de cierre fue el "
                    f"{fecha_sorteo} a las {hora_final}."
                )

        can_annul = (not already_annulled) and (not closed)
        login_bot = self.bot_user_label

        modal_fields = {
            "ubcneg_trtrio_codigo": ubcneg_codigo,
            "codigo_loteria": codigo_loteria,
            "nombre_loteria": nombre_loteria,
            "dia_cierre": dia_cierre,
            "codigo_tipojuego": codigo_tipojuego,
            "product_codigo": product_codigo,
            "es_exento_minimo": es_exento_minimo,
            "fecha": fecha,
            "hora": hora,
            "zona": zona_norm,
            "serie": serie_kardex,
            "consecutivo": consecutivo,
            "loteria": nombre_corto,
            "fecha_sorteo": fecha_sorteo,
            "hora_final": hora_final,
            "valor": _as_str(row[6]),
            "utilidad_c": _as_str(row[7], "0"),
            "documento_c": doc_vendedor,
            "nombre_c": vendedor,
            "hora_consulta": hora_consulta,
            "login": login_bot,
            "creador_r": login_bot,
            "estado": "PENDIENTE",
            "estado_entrega": "P",
        }

        return LookupResult(
            found=True,
            can_annul=can_annul,
            already_annulled=already_annulled,
            closed=closed,
            not_found=False,
            zona=zona_norm,
            serie=serie_norm,
            numero=num_norm,
            fecha=fecha,
            hora=hora,
            serie_completa=serie_kardex,
            consecutivo=consecutivo,
            loteria=nombre_corto,
            fecha_sorteo=fecha_sorteo,
            hora_final=hora_final,
            valor=total_pagado,
            utilidad=utilidad,
            documento=doc_vendedor,
            vendedor=vendedor,
            hora_consulta=hora_consulta,
            estado_badge=estado_badge,
            existing_codigo=existing_codigo,
            alert_message=alert_message,
            modal_fields=modal_fields,
        )

    def registrar_anulacion(
        self,
        lookup: LookupResult,
        motivo: str,
        nota: str,
        observaciones: str = "",
        dry_run: bool = True,
        fecha_override: str | None = None,
        hora_override: str | None = None,
    ) -> tuple[bool, str | None, dict[str, str], str]:
        """Inserta la anulación en `ANULADOS_NEW_*` y deja historial en `HIST_ANULADOS_NEW_*`."""
        if motivo not in VALID_MOTIVOS:
            raise ValueError(f"Motivo inválido: {motivo}")
        if nota not in VALID_NOTAS:
            raise ValueError(f"Causal (NOTA) inválida: {nota}")

        zona = (lookup.zona or lookup.modal_fields.get("zona") or "").strip()
        if zona not in _TABLE_BY_ZONA:
            return (False, None, {}, f"Zona no soportada para inserción directa: {zona}")

        tabla_destino, tabla_hist, empresa_desc = _TABLE_BY_ZONA[zona]
        mf = lookup.modal_fields
        serie_completa = mf.get("serie") or lookup.serie_completa or f"{lookup.serie}{lookup.numero}"
        consecutivo = mf.get("consecutivo") or lookup.consecutivo
        fecha = fecha_override or mf.get("fecha") or lookup.fecha or _now_bogota().strftime("%d/%m/%Y")
        hora = hora_override or mf.get("hora") or lookup.hora or _now_bogota().strftime("%H:%M:%S")
        loteria = mf.get("loteria") or lookup.loteria
        hora_final = mf.get("hora_final") or lookup.hora_final
        valor = mf.get("valor") or _as_str(lookup.valor, "0")
        utilidad_c = mf.get("utilidad_c") or _as_str(lookup.utilidad, "0")
        documento_c = mf.get("documento_c") or lookup.documento
        nombre_c = mf.get("nombre_c") or lookup.vendedor
        hora_consulta = hora_override or mf.get("hora_consulta") or lookup.hora_consulta or _now_bogota().strftime("%H:%M:%S")
        fechasys_custom = _parse_mysql_fechasys(fecha, hora_consulta) if (fecha_override or hora_override) else None

        estado_guardar = "PENDIENTE" if motivo == "NO IMPRESO" else ""
        entrega_guardar = "N" if motivo == "NO IMPRESO" else "P"
        login_bot = self.bot_user_label or "BOT_ANULADOS"
        login_hist = login_bot[:25]
        estado_hist = estado_guardar or "REGISTRADO_BOT"
        obs_clean = (observaciones or "").strip()

        payload = {
            "tabla_destino": tabla_destino,
            "tabla_hist": tabla_hist,
            "ubcneg_trtrio_codigo": mf.get("ubcneg_trtrio_codigo", ""),
            "fecha": fecha,
            "hora": hora,
            "zona": zona,
            "serie": serie_completa,
            "consecutivo": consecutivo,
            "loteria": loteria,
            "fecha_sorteo": mf.get("fecha_sorteo") or lookup.fecha_sorteo,
            "hora_final": hora_final,
            "valor": valor,
            "utilidad_c": utilidad_c,
            "documento_c": documento_c,
            "nombre_c": nombre_c,
            "hora_consulta": hora_consulta,
            "login": login_bot,
            "creador_r": login_bot,
            "estado": estado_guardar,
            "estado_entrega": entrega_guardar,
            "estado_historial": estado_hist,
            "motivo": motivo,
            "nota": nota,
            "observaciones_registro": obs_clean,
        }
        if fechasys_custom:
            payload["fechasys"] = fechasys_custom

        if dry_run:
            return (
                True,
                None,
                payload,
                f"Simulación DRY_RUN: listo para insertar en {tabla_destino} + {tabla_hist} (no ejecutado).",
            )

        mconn = self._connect_mysql()
        try:
            with mconn.cursor() as cur:
                cur.execute(
                    f"SELECT CODIGO FROM `{tabla_destino}` WHERE SERIE = %s LIMIT 1",
                    (serie_completa,),
                )
                dup = cur.fetchone()
                if dup:
                    mconn.rollback()
                    return (
                        False,
                        str(dup[0]),
                        payload,
                        f"El formulario {serie_completa} ya existe en {tabla_destino} (código #{dup[0]}).",
                    )

                cur.execute(
                    f"INSERT INTO `{tabla_destino}` "
                    "(FECHA, HORA, SERIE, CONSECUTIVO, LOTERIA, HORA_FINAL, VALOR, UTILIDAD_C, "
                    "DOCUMENTO_C, NOMBRE_C, MOTIVO, HORA_CONSULTA, LOGIN, ESTADO, CREADOR_R, "
                    "ESTADO_ENTREGA, NOTA, OBSERVACIONES_REGISTRO) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        fecha,
                        hora,
                        serie_completa,
                        consecutivo,
                        loteria,
                        hora_final,
                        valor,
                        utilidad_c,
                        documento_c,
                        nombre_c,
                        motivo,
                        hora_consulta,
                        login_bot,
                        estado_guardar,
                        login_bot,
                        entrega_guardar,
                        nota,
                        obs_clean,
                    ),
                )
                codigo = str(int(cur.lastrowid))

                if fechasys_custom:
                    cur.execute(
                        f"INSERT INTO `{tabla_hist}` "
                        "(CODIGO, SERIE, VALOR, UTILIDAD_C, DOCUMENTO_C, NOMBRE_C, MOTIVO, FECHA, "
                        "ESTADO_ENTREGA, ESTADO, FECHASYS, LOGIN, NOTA, OBSERVACIONES_REGISTRO, FECHA_ACTUALIZACION) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            int(codigo),
                            serie_completa,
                            valor,
                            utilidad_c,
                            documento_c,
                            nombre_c,
                            motivo,
                            fecha,
                            entrega_guardar,
                            estado_hist,
                            fechasys_custom,
                            login_hist,
                            nota,
                            obs_clean,
                            fechasys_custom,
                        ),
                    )
                else:
                    cur.execute(
                        f"INSERT INTO `{tabla_hist}` "
                        "(CODIGO, SERIE, VALOR, UTILIDAD_C, DOCUMENTO_C, NOMBRE_C, MOTIVO, FECHA, "
                        "ESTADO_ENTREGA, ESTADO, FECHASYS, LOGIN, NOTA, OBSERVACIONES_REGISTRO, FECHA_ACTUALIZACION) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), %s, %s, %s, NOW())",
                        (
                            int(codigo),
                            serie_completa,
                            valor,
                            utilidad_c,
                            documento_c,
                            nombre_c,
                            motivo,
                            fecha,
                            entrega_guardar,
                            estado_hist,
                            login_hist,
                            nota,
                            obs_clean,
                        ),
                    )

            mconn.commit()
            return (
                True,
                codigo,
                payload,
                f"Anulación registrada en {tabla_destino} ({empresa_desc}) e historial en {tabla_hist} por {login_bot} · Código #{codigo}.",
            )
        except pymysql.err.IntegrityError as exc:
            mconn.rollback()
            if exc.args and exc.args[0] == 1062:
                return (
                    False,
                    None,
                    payload,
                    f"Formulario ya registrado en {tabla_destino} (SERIE duplicada {serie_completa}).",
                )
            return (False, None, payload, f"Error de integridad MySQL al registrar: {exc}")
        except Exception:
            mconn.rollback()
            raise
        finally:
            mconn.close()

    def actualizar_anulacion(
        self,
        *,
        zona: str,
        codigo: str,
        motivo: str,
        nota: str,
        observaciones: str = "",
        dry_run: bool = False,
    ) -> tuple[bool, str]:
        """Actualiza MOTIVO, NOTA y OBSERVACIONES_REGISTRO en MySQL y deja rastro en HIST_*."""
        motivo_clean = (motivo or "").strip().upper()
        nota_clean = (nota or "").strip()
        if motivo_clean not in VALID_MOTIVOS:
            raise ValueError(f"Motivo inválido: {motivo}")
        if nota_clean not in VALID_NOTAS:
            raise ValueError(f"Causal (NOTA) inválida: {nota}")

        zona_clean = (zona or "").strip()
        if zona_clean not in _TABLE_BY_ZONA:
            return (False, f"Zona no soportada para actualización directa: {zona}")

        codigo_str = str(codigo or "").strip()
        if not codigo_str.isdigit() or int(codigo_str) <= 0:
            raise ValueError(f"Código de anulación inválido para BD externa: {codigo}")
        codigo_int = int(codigo_str)

        if dry_run:
            return (False, "Modo simulación (DRY_RUN) activo: no se modificó la BD externa.")

        tabla_destino, tabla_hist, empresa_desc = _TABLE_BY_ZONA[zona_clean]
        obs_clean = (observaciones or "").strip()
        login_bot = self.bot_user_label or "BOT_ANULADOS"
        login_hist = login_bot[:25]

        mconn = self._connect_mysql()
        try:
            with mconn.cursor() as cur:
                cur.execute(
                    f"SELECT SERIE, VALOR, UTILIDAD_C, DOCUMENTO_C, NOMBRE_C, FECHA, ESTADO, ESTADO_ENTREGA "
                    f"FROM `{tabla_destino}` WHERE CODIGO = %s LIMIT 1",
                    (codigo_int,),
                )
                row = cur.fetchone()
                if not row:
                    mconn.rollback()
                    return (False, f"No se encontró el código #{codigo_int} en {tabla_destino}.")

                serie_val = _as_str(row[0])
                valor_val = _as_str(row[1], "0")
                utilidad_val = _as_str(row[2], "0")
                doc_val = _as_str(row[3])
                nombre_val = _as_str(row[4])
                fecha_val = _as_str(row[5]) or _now_bogota().strftime("%d/%m/%Y")
                estado_actual = _as_str(row[6]).upper()
                entrega_actual = _as_str(row[7]).upper()

                if estado_actual in {"", "PENDIENTE"} and entrega_actual in {"", "P", "N"}:
                    estado_guardar = "PENDIENTE" if motivo_clean == "NO IMPRESO" else ""
                    entrega_guardar = "N" if motivo_clean == "NO IMPRESO" else "P"
                else:
                    estado_guardar = estado_actual
                    entrega_guardar = entrega_actual

                cur.execute(
                    f"UPDATE `{tabla_destino}` "
                    "SET MOTIVO = %s, NOTA = %s, OBSERVACIONES_REGISTRO = %s, ESTADO = %s, ESTADO_ENTREGA = %s "
                    "WHERE CODIGO = %s",
                    (motivo_clean, nota_clean, obs_clean, estado_guardar, entrega_guardar, codigo_int),
                )
                cur.execute(
                    f"INSERT INTO `{tabla_hist}` "
                    "(CODIGO, SERIE, VALOR, UTILIDAD_C, DOCUMENTO_C, NOMBRE_C, MOTIVO, FECHA, "
                    "ESTADO_ENTREGA, ESTADO, FECHASYS, LOGIN, NOTA, OBSERVACIONES_REGISTRO, FECHA_ACTUALIZACION) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), %s, %s, %s, NOW())",
                    (
                        codigo_int,
                        serie_val,
                        valor_val,
                        utilidad_val,
                        doc_val,
                        nombre_val,
                        motivo_clean,
                        fecha_val,
                        entrega_guardar,
                        "EDITADO_WEB",
                        login_hist,
                        nota_clean,
                        obs_clean,
                    ),
                )

            mconn.commit()
            return (
                True,
                f"Actualizado en {tabla_destino} ({empresa_desc} · #{codigo_int}) e historial {tabla_hist}.",
            )
        except Exception:
            mconn.rollback()
            raise
        finally:
            mconn.close()


def create_backend_client(settings: Settings) -> DirectAnuladosDBClient | ControlAnuladosClient:
    """Crea el cliente según `BACKEND_MODE` (`db` directo Oracle+MySQL o `web` HTTP)."""
    if settings.backend_mode == "web":
        return ControlAnuladosClient(
            base_url=settings.base_url,
            username=settings.ca_user,
            password=settings.ca_pass,
        )
    return DirectAnuladosDBClient.from_settings(settings)

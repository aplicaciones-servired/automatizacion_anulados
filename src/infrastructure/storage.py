"""Persistencia SQLite para bitácora de auditoría y control anti-duplicados."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.core.config import Settings, normalize_wa_phone, normalize_wa_phone_list
from src.core.models import VALID_MOTIVOS, VALID_NOTAS, normalize_numero

VALID_RECORD_ESTADOS: tuple[str, ...] = (
    "ANULADO",
    "DRY_RUN",
    "RECHAZADO",
    "REVISION_MANUAL",
    "ERROR",
    "DUPLICADO",
    "IGNORADO",
)
_UNSET = object()
LEARNING_TYPES: tuple[str, ...] = ("pdv_alias", "motivo_patron", "ignorar_patron", "instruccion")
LEARNING_ORIGINS: tuple[str, ...] = ("auto", "manual")
_IGNORE_GUARD_KEYWORDS: tuple[str, ...] = ("ANULA", "G1S", "G1M", "QUINCENAZO", "DOMINGUERO", "NO IMPRIM")
_VISUAL_DEPENDENT_MOTIVO_KEYWORDS: tuple[str, ...] = (
    "NO IMPRIM",
    "SIN IMPRIM",
    "NO SALIO",
    "PAPEL BLANCO",
    "EN BLANCO",
)


def is_visual_dependent_motivo_pattern(patron: str) -> bool:
    """Retorna True si el patrón depende de la evidencia visual del papel (no debe auto-aprenderse)."""
    norm = _norm_learning_pattern(patron)
    return bool(norm and any(k in norm for k in _VISUAL_DEPENDENT_MOTIVO_KEYWORDS))


def _norm_learning_pattern(text: str, *, keep_case: bool = False) -> str:
    """Normaliza patrones de aprendizaje quitando tildes y espacios duplicados."""
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    collapsed = " ".join(stripped.split())
    return collapsed if keep_case else collapsed.upper()


class AuditStorage:
    """Almacena solicitudes procesadas y evita duplicados."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS solicitudes (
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
                    payload_json TEXT,
                    resuelto_at TEXT,
                    resuelto_nota TEXT NOT NULL DEFAULT '',
                    resuelto_por_id INTEGER
                )
                """
            )
            existing_cols = {
                str(row["name"]).lower()
                for row in conn.execute("PRAGMA table_info(solicitudes)").fetchall()
            }
            for col_name, col_def in (
                ("resuelto_at", "TEXT"),
                ("resuelto_nota", "TEXT NOT NULL DEFAULT ''"),
                ("resuelto_por_id", "INTEGER"),
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE solicitudes ADD COLUMN {col_name} {col_def}")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_ticket_estado ON solicitudes (zona, serie, numero, estado)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS aprendizaje (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    tipo TEXT NOT NULL,
                    origen TEXT NOT NULL DEFAULT 'auto',
                    zona TEXT NOT NULL DEFAULT '',
                    patron TEXT NOT NULL,
                    valor_objetivo TEXT NOT NULL,
                    etiqueta TEXT NOT NULL DEFAULT '',
                    solicitud_id INTEGER,
                    hits INTEGER NOT NULL DEFAULT 0,
                    activo INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_aprendizaje_unique ON aprendizaje (tipo, zona, patron)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS configuracion (
                    clave TEXT PRIMARY KEY,
                    valor TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            bad_rows = conn.execute(
                "SELECT id, patron FROM aprendizaje WHERE tipo = 'motivo_patron' AND origen = 'auto' AND activo = 1"
            ).fetchall()
            bad_ids = [int(r["id"]) for r in bad_rows if is_visual_dependent_motivo_pattern(str(r["patron"]))]
            if bad_ids:
                placeholders = ",".join("?" for _ in bad_ids)
                conn.execute(
                    f"UPDATE aprendizaje SET activo = 0 WHERE id IN ({placeholders})",
                    bad_ids,
                )

    def is_message_processed(self, wa_message_id: str) -> bool:
        if not wa_message_id:
            return False
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM solicitudes WHERE wa_message_id = ? LIMIT 1",
                (wa_message_id,),
            ).fetchone()
            return row is not None

    def get_annulled_code(self, zona: str, serie: str, numero: str) -> str | None:
        """Retorna el `codigo_generado` si ese formulario ya fue anulado exitosamente por el bot."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT codigo_generado FROM solicitudes
                WHERE zona = ? AND serie = ? AND numero = ? AND estado = 'ANULADO'
                ORDER BY id DESC LIMIT 1
                """,
                (zona, serie, numero),
            ).fetchone()
            return str(row["codigo_generado"] or "") if row else None

    def save_solicitud(
        self,
        *,
        wa_message_id: str | None,
        grupo: str,
        zona: str,
        remitente: str,
        foto_path: str,
        texto_mensaje: str,
        serie: str,
        numero: str,
        motivo: str,
        nota: str,
        observaciones: str,
        valor: float | None,
        estado: str,
        codigo_generado: str | None,
        detalle: str,
        payload: dict[str, str] | None = None,
    ) -> int:
        now_iso = datetime.now().isoformat(timespec="seconds")
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                """
                INSERT INTO solicitudes (
                    created_at, wa_message_id, grupo, zona, remitente, foto_path, texto_mensaje,
                    serie, numero, motivo, nota, observaciones, valor, estado,
                    codigo_generado, detalle, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_iso,
                    wa_message_id,
                    grupo,
                    zona,
                    remitente,
                    foto_path,
                    texto_mensaje,
                    serie,
                    numero,
                    motivo,
                    nota,
                    observaciones,
                    valor,
                    estado,
                    codigo_generado,
                    detalle,
                    json.dumps(payload or {}, ensure_ascii=False),
                ),
            )
            return int(cur.lastrowid)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        foto_path = str(item.get("foto_path") or "").strip()
        item["foto_name"] = Path(foto_path).name if foto_path else ""
        try:
            item["payload"] = json.loads(item.get("payload_json") or "{}")
        except Exception:
            item["payload"] = {}
        return item

    def get_stats(self) -> dict[str, Any]:
        """Retorna métricas agregadas históricas, del día actual y de los últimos 7 días."""
        now = datetime.now()
        today_prefix = now.strftime("%Y-%m-%d")
        today_like = f"{today_prefix}%"

        with closing(self._connect()) as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM solicitudes").fetchone()[0])
            today_total = int(
                conn.execute(
                    "SELECT COUNT(*) FROM solicitudes WHERE created_at LIKE ?",
                    (today_like,),
                ).fetchone()[0]
            )

            by_estado: dict[str, int] = {}
            for row in conn.execute(
                "SELECT estado, COUNT(*) AS cnt FROM solicitudes GROUP BY estado"
            ):
                by_estado[str(row["estado"])] = int(row["cnt"])

            today_by_estado: dict[str, int] = {}
            for row in conn.execute(
                "SELECT estado, COUNT(*) AS cnt FROM solicitudes WHERE created_at LIKE ? GROUP BY estado",
                (today_like,),
            ):
                today_by_estado[str(row["estado"])] = int(row["cnt"])

            by_zona: dict[str, dict[str, Any]] = {}
            for row in conn.execute(
                """
                SELECT zona,
                       COUNT(*) AS total,
                       SUM(CASE WHEN estado = 'ANULADO' THEN 1 ELSE 0 END) AS anulados,
                       COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS valor_anulado
                FROM solicitudes
                GROUP BY zona
                """
            ):
                by_zona[str(row["zona"])] = {
                    "total": int(row["total"] or 0),
                    "anulados": int(row["anulados"] or 0),
                    "valor_anulado": float(row["valor_anulado"] or 0.0),
                }

            today_by_zona: dict[str, dict[str, Any]] = {}
            for row in conn.execute(
                """
                SELECT zona,
                       COUNT(*) AS total,
                       SUM(CASE WHEN estado = 'ANULADO' THEN 1 ELSE 0 END) AS anulados,
                       COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS valor_anulado
                FROM solicitudes
                WHERE created_at LIKE ?
                GROUP BY zona
                """,
                (today_like,),
            ):
                today_by_zona[str(row["zona"])] = {
                    "total": int(row["total"] or 0),
                    "anulados": int(row["anulados"] or 0),
                    "valor_anulado": float(row["valor_anulado"] or 0.0),
                }

            valor_row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS total_valor,
                    COALESCE(SUM(CASE WHEN estado = 'ANULADO' AND created_at LIKE ? THEN valor ELSE 0 END), 0) AS today_valor
                FROM solicitudes
                """,
                (today_like,),
            ).fetchone()

            start_day = (now - timedelta(days=6)).strftime("%Y-%m-%d")
            day_rows = conn.execute(
                """
                SELECT substr(created_at, 1, 10) AS dia,
                       COUNT(*) AS total,
                       SUM(CASE WHEN estado = 'ANULADO' THEN 1 ELSE 0 END) AS anulados,
                       SUM(CASE WHEN estado IN ('RECHAZADO', 'REVISION_MANUAL', 'ERROR') THEN 1 ELSE 0 END) AS fallos,
                       COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS valor_anulado
                FROM solicitudes
                WHERE substr(created_at, 1, 10) >= ?
                GROUP BY substr(created_at, 1, 10)
                """,
                (start_day,),
            ).fetchall()
            day_map = {str(r["dia"]): r for r in day_rows}

            daily_7d: list[dict[str, Any]] = []
            for offset in range(6, -1, -1):
                day_str = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
                r = day_map.get(day_str)
                daily_7d.append(
                    {
                        "day": day_str,
                        "total": int(r["total"] or 0) if r else 0,
                        "anulados": int(r["anulados"] or 0) if r else 0,
                        "fallos": int(r["fallos"] or 0) if r else 0,
                        "valor_anulado": float(r["valor_anulado"] or 0.0) if r else 0.0,
                    }
                )

            pending_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM solicitudes
                    WHERE UPPER(estado) IN ('REVISION_MANUAL', 'ERROR')
                      AND COALESCE(resuelto_at, '') = ''
                    """
                ).fetchone()[0]
            )
            today_pending_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM solicitudes
                    WHERE UPPER(estado) IN ('REVISION_MANUAL', 'ERROR')
                      AND COALESCE(resuelto_at, '') = ''
                      AND created_at LIKE ?
                    """,
                    (today_like,),
                ).fetchone()[0]
            )

            return {
                "total": total,
                "today_total": today_total,
                "by_estado": by_estado,
                "today_by_estado": today_by_estado,
                "pending_count": pending_count,
                "today_pending_count": today_pending_count,
                "by_zona": by_zona,
                "today_by_zona": today_by_zona,
                "valor_anulado_total": float(valor_row["total_valor"] or 0.0) if valor_row else 0.0,
                "valor_anulado_hoy": float(valor_row["today_valor"] or 0.0) if valor_row else 0.0,
                "daily_7d": daily_7d,
            }

    def get_daily_report(
        self,
        *,
        date_from: str = "",
        date_to: str = "",
        zona: str = "",
    ) -> dict[str, Any]:
        """Retorna el resumen detallado, tabla día a día, motivos y solicitudes para un rango de fechas."""
        def _normalize_day(raw: str) -> str | None:
            clean = (raw or "").strip()
            if not clean:
                return None
            return datetime.strptime(clean, "%Y-%m-%d").strftime("%Y-%m-%d")

        today_str = datetime.now().strftime("%Y-%m-%d")
        d_from = _normalize_day(date_from)
        d_to = _normalize_day(date_to)
        if d_from is None and d_to is None:
            d_from = today_str
            d_to = today_str
        elif d_from is None:
            d_from = d_to
        elif d_to is None:
            d_to = d_from
        assert d_from is not None and d_to is not None
        if d_from > d_to:
            d_from, d_to = d_to, d_from

        zona_clean = (zona or "").strip()
        where_parts = ["substr(created_at, 1, 10) BETWEEN ? AND ?"]
        params: list[Any] = [d_from, d_to]
        if zona_clean:
            where_parts.append("zona = ?")
            params.append(zona_clean)
        where_sql = " AND ".join(where_parts)

        with closing(self._connect()) as conn:
            sum_row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN estado = 'ANULADO' THEN 1 ELSE 0 END) AS anulados,
                    SUM(CASE WHEN estado = 'REVISION_MANUAL' THEN 1 ELSE 0 END) AS revision,
                    SUM(CASE WHEN estado = 'RECHAZADO' THEN 1 ELSE 0 END) AS rechazados,
                    SUM(CASE WHEN estado = 'DUPLICADO' THEN 1 ELSE 0 END) AS duplicados,
                    SUM(CASE WHEN estado = 'ERROR' THEN 1 ELSE 0 END) AS errores,
                    SUM(CASE WHEN estado = 'IGNORADO' THEN 1 ELSE 0 END) AS ignorados,
                    COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS valor_anulado
                FROM solicitudes
                WHERE {where_sql}
                """,
                params,
            ).fetchone()

            by_zona: dict[str, dict[str, Any]] = {
                "39628": {"total": 0, "anulados": 0, "valor_anulado": 0.0},
                "39627": {"total": 0, "anulados": 0, "valor_anulado": 0.0},
            }
            for row in conn.execute(
                f"""
                SELECT zona,
                       COUNT(*) AS total,
                       SUM(CASE WHEN estado = 'ANULADO' THEN 1 ELSE 0 END) AS anulados,
                       COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS valor_anulado
                FROM solicitudes
                WHERE {where_sql}
                GROUP BY zona
                """,
                params,
            ):
                by_zona[str(row["zona"])] = {
                    "total": int(row["total"] or 0),
                    "anulados": int(row["anulados"] or 0),
                    "valor_anulado": float(row["valor_anulado"] or 0.0),
                }

            days: list[dict[str, Any]] = []
            for row in conn.execute(
                f"""
                SELECT
                    substr(created_at, 1, 10) AS day,
                    COUNT(*) AS total,
                    SUM(CASE WHEN estado = 'ANULADO' THEN 1 ELSE 0 END) AS anulados,
                    SUM(CASE WHEN estado = 'REVISION_MANUAL' THEN 1 ELSE 0 END) AS revision,
                    SUM(CASE WHEN estado = 'RECHAZADO' THEN 1 ELSE 0 END) AS rechazados,
                    SUM(CASE WHEN estado = 'ERROR' THEN 1 ELSE 0 END) AS errores,
                    SUM(CASE WHEN estado = 'DUPLICADO' THEN 1 ELSE 0 END) AS duplicados,
                    COALESCE(SUM(CASE WHEN estado = 'ANULADO' THEN valor ELSE 0 END), 0) AS valor_anulado,
                    SUM(CASE WHEN estado = 'ANULADO' AND zona = '39628' THEN 1 ELSE 0 END) AS servired_anulados,
                    COALESCE(SUM(CASE WHEN estado = 'ANULADO' AND zona = '39628' THEN valor ELSE 0 END), 0) AS servired_valor,
                    SUM(CASE WHEN estado = 'ANULADO' AND zona = '39627' THEN 1 ELSE 0 END) AS multired_anulados,
                    COALESCE(SUM(CASE WHEN estado = 'ANULADO' AND zona = '39627' THEN valor ELSE 0 END), 0) AS multired_valor
                FROM solicitudes
                WHERE {where_sql}
                GROUP BY substr(created_at, 1, 10)
                ORDER BY day DESC
                """,
                params,
            ):
                days.append(
                    {
                        "day": str(row["day"]),
                        "total": int(row["total"] or 0),
                        "anulados": int(row["anulados"] or 0),
                        "revision": int(row["revision"] or 0),
                        "rechazados": int(row["rechazados"] or 0),
                        "errores": int(row["errores"] or 0),
                        "duplicados": int(row["duplicados"] or 0),
                        "valor_anulado": float(row["valor_anulado"] or 0.0),
                        "servired_anulados": int(row["servired_anulados"] or 0),
                        "servired_valor": float(row["servired_valor"] or 0.0),
                        "multired_anulados": int(row["multired_anulados"] or 0),
                        "multired_valor": float(row["multired_valor"] or 0.0),
                    }
                )

            by_motivo: list[dict[str, Any]] = []
            for row in conn.execute(
                f"""
                SELECT
                    COALESCE(NULLIF(TRIM(motivo), ''), 'SIN MOTIVO') AS motivo,
                    COUNT(*) AS anulados,
                    COALESCE(SUM(valor), 0) AS valor_anulado
                FROM solicitudes
                WHERE {where_sql} AND estado = 'ANULADO'
                GROUP BY COALESCE(NULLIF(TRIM(motivo), ''), 'SIN MOTIVO')
                ORDER BY valor_anulado DESC, anulados DESC
                """,
                params,
            ):
                by_motivo.append(
                    {
                        "motivo": str(row["motivo"]),
                        "anulados": int(row["anulados"] or 0),
                        "valor_anulado": float(row["valor_anulado"] or 0.0),
                    }
                )

            rec_rows = conn.execute(
                f"""
                SELECT * FROM solicitudes
                WHERE {where_sql}
                ORDER BY id DESC
                LIMIT 200
                """,
                params,
            ).fetchall()

        summary = {
            "total": int(sum_row["total"] or 0) if sum_row else 0,
            "anulados": int(sum_row["anulados"] or 0) if sum_row else 0,
            "revision": int(sum_row["revision"] or 0) if sum_row else 0,
            "rechazados": int(sum_row["rechazados"] or 0) if sum_row else 0,
            "duplicados": int(sum_row["duplicados"] or 0) if sum_row else 0,
            "errores": int(sum_row["errores"] or 0) if sum_row else 0,
            "ignorados": int(sum_row["ignorados"] or 0) if sum_row else 0,
            "valor_anulado": float(sum_row["valor_anulado"] or 0.0) if sum_row else 0.0,
            "by_zona": by_zona,
        }

        return {
            "date_from": d_from,
            "date_to": d_to,
            "zona": zona_clean,
            "summary": summary,
            "days": days,
            "by_motivo": by_motivo,
            "records": [self._row_to_dict(r) for r in rec_rows],
        }

    def list_solicitudes(
        self,
        *,
        estado: str = "",
        zona: str = "",
        search: str = "",
        pending_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Lista solicitudes paginadas con filtros opcionales por estado, zona y texto."""
        clauses: list[str] = []
        params: list[Any] = []

        estado_clean = (estado or "").strip().upper()
        if pending_only or estado_clean == "PENDIENTES":
            clauses.append("UPPER(estado) IN ('REVISION_MANUAL', 'ERROR') AND COALESCE(resuelto_at, '') = ''")
        elif estado_clean:
            clauses.append("UPPER(estado) = ?")
            params.append(estado_clean)

        zona_clean = (zona or "").strip()
        if zona_clean:
            clauses.append("zona = ?")
            params.append(zona_clean)

        search_clean = (search or "").strip()
        if search_clean:
            like = f"%{search_clean}%"
            clauses.append(
                "(COALESCE(serie, '') || COALESCE(numero, '') LIKE ? "
                "OR COALESCE(codigo_generado, '') LIKE ? "
                "OR COALESCE(remitente, '') LIKE ? "
                "OR COALESCE(grupo, '') LIKE ? "
                "OR COALESCE(observaciones, '') LIKE ? "
                "OR COALESCE(detalle, '') LIKE ?)"
            )
            params.extend([like, like, like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit or 50), 2000))
        safe_offset = max(0, int(offset or 0))

        with closing(self._connect()) as conn:
            total = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM solicitudes {where_sql}",
                    params,
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT * FROM solicitudes
                {where_sql}
                ORDER BY id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, safe_limit, safe_offset],
            ).fetchall()

        return {
            "total": total,
            "items": [self._row_to_dict(row) for row in rows],
        }

    def get_solicitud(self, record_id: int) -> dict[str, Any] | None:
        """Retorna el registro completo de una solicitud por su ID."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM solicitudes WHERE id = ? LIMIT 1",
                (int(record_id),),
            ).fetchone()
            return self._row_to_dict(row) if row else None

    def mark_solicitud_resolved(
        self,
        record_id: int,
        *,
        nota: str = "",
        resuelto_por_id: int | None = None,
        resolved: bool = True,
        include_attempts: bool = False,
    ) -> dict[str, Any] | None:
        """Marca o reabre una solicitud pendiente (REVISION_MANUAL / ERROR) y retorna el registro actualizado."""
        rid = int(record_id)
        with closing(self._connect()) as conn, conn:
            existing = conn.execute(
                "SELECT id FROM solicitudes WHERE id = ? LIMIT 1",
                (rid,),
            ).fetchone()
            if existing is None:
                return None
            if resolved:
                now_iso = datetime.now().isoformat(timespec="seconds")
                clean_nota = (nota or "").strip()[:300]
                if include_attempts:
                    conn.execute(
                        """
                        UPDATE solicitudes
                        SET resuelto_at = ?, resuelto_nota = ?, resuelto_por_id = ?
                        WHERE id = ?
                           OR (
                               (wa_message_id LIKE ? OR wa_message_id LIKE ?)
                               AND UPPER(estado) IN ('REVISION_MANUAL', 'ERROR')
                               AND COALESCE(resuelto_at, '') = ''
                               AND id != COALESCE(?, -1)
                           )
                        """,
                        (now_iso, clean_nota, resuelto_por_id, rid, f"retry:{rid}:%", f"manual:{rid}:%", resuelto_por_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE solicitudes
                        SET resuelto_at = ?, resuelto_nota = ?, resuelto_por_id = ?
                        WHERE id = ?
                        """,
                        (now_iso, clean_nota, resuelto_por_id, rid),
                    )
            else:
                conn.execute(
                    """
                    UPDATE solicitudes
                    SET resuelto_at = NULL, resuelto_nota = '', resuelto_por_id = NULL
                    WHERE id = ?
                    """,
                    (rid,),
                )
        return self.get_solicitud(rid)

    def update_solicitud(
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
    ) -> dict[str, Any] | None:
        """Actualiza campos editables de una solicitud existente y retorna el registro actualizado."""
        rid = int(record_id)
        existing = self.get_solicitud(rid)
        if existing is None:
            return None

        assignments: list[str] = []
        params: list[Any] = []

        if zona is not _UNSET:
            zona_clean = str(zona or "").strip()
            if zona_clean not in {"39628", "39627"}:
                raise ValueError(f"Zona inválida: {zona_clean}")
            assignments.append("zona = ?")
            params.append(zona_clean)

        if estado is not _UNSET:
            estado_clean = str(estado or "").strip().upper()
            if estado_clean not in VALID_RECORD_ESTADOS:
                raise ValueError(f"Estado inválido: {estado_clean}")
            assignments.append("estado = ?")
            params.append(estado_clean)

        if serie is not _UNSET:
            serie_clean = str(serie or "").strip().upper()[:20]
            assignments.append("serie = ?")
            params.append(serie_clean)

        if numero is not _UNSET:
            raw_num = str(numero or "").strip()
            if not raw_num:
                numero_clean = ""
            elif re.fullmatch(r"[\d\s\-]+", raw_num):
                numero_clean = normalize_numero(raw_num)
            else:
                numero_clean = raw_num[:32]
            assignments.append("numero = ?")
            params.append(numero_clean)

        if motivo is not _UNSET:
            motivo_clean = str(motivo or "").strip().upper()
            if motivo_clean and motivo_clean not in VALID_MOTIVOS:
                raise ValueError(f"Motivo inválido: {motivo_clean}")
            assignments.append("motivo = ?")
            params.append(motivo_clean)

        if nota is not _UNSET:
            nota_clean = str(nota or "").strip()
            if nota_clean and nota_clean not in VALID_NOTAS:
                raise ValueError(f"Causal (nota) inválida: {nota_clean}")
            assignments.append("nota = ?")
            params.append(nota_clean)

        if observaciones is not _UNSET:
            assignments.append("observaciones = ?")
            params.append(str(observaciones or "").strip())

        if valor is not _UNSET:
            if valor is None or str(valor).strip() == "":
                valor_norm: float | None = None
            else:
                try:
                    valor_norm = float(valor)
                except (TypeError, ValueError) as exc:
                    raise ValueError("El valor debe ser numérico.") from exc
                if valor_norm < 0:
                    raise ValueError("El valor no puede ser negativo.")
            assignments.append("valor = ?")
            params.append(valor_norm)

        if codigo_generado is not _UNSET:
            cod_clean = str(codigo_generado or "").strip()
            assignments.append("codigo_generado = ?")
            params.append(cod_clean if cod_clean else None)

        if detalle is not _UNSET:
            assignments.append("detalle = ?")
            params.append(str(detalle or "").strip())

        if texto_mensaje is not _UNSET:
            assignments.append("texto_mensaje = ?")
            params.append(str(texto_mensaje or "").strip())

        if remitente is not _UNSET:
            assignments.append("remitente = ?")
            params.append(str(remitente or "").strip())

        if not assignments:
            return existing

        params.append(rid)
        with closing(self._connect()) as conn, conn:
            conn.execute(
                f"UPDATE solicitudes SET {', '.join(assignments)} WHERE id = ?",
                params,
            )
        return self.get_solicitud(rid)

    @staticmethod
    def _normalize_learning_target(tipo: str, valor_objetivo: str) -> str:
        raw = str(valor_objetivo or "").strip()
        if tipo == "motivo_patron" and raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                motivo = str(parsed.get("motivo") or "").strip().upper()
                nota = str(parsed.get("nota") or "").strip()
                if motivo:
                    return f"{motivo}|{nota}"
            except Exception:
                pass
        return raw

    def upsert_learning(
        self,
        *,
        tipo: str,
        origen: str,
        zona: str = "",
        patron: str,
        valor_objetivo: str,
        etiqueta: str = "",
        solicitud_id: int | None = None,
    ) -> dict[str, Any]:
        """Crea o actualiza una regla aprendida; protege reglas manuales frente a autoaprendizaje."""
        tipo_clean = (tipo or "").strip()
        if tipo_clean not in LEARNING_TYPES:
            raise ValueError(f"Tipo de aprendizaje inválido: {tipo_clean}")
        origen_clean = (origen or "auto").strip().lower()
        if origen_clean not in LEARNING_ORIGINS:
            raise ValueError(f"Origen inválido: {origen_clean}")

        zona_clean = (zona or "").strip()
        patron_norm = _norm_learning_pattern(patron, keep_case=(tipo_clean == "instruccion"))
        if not patron_norm:
            raise ValueError("El patrón de aprendizaje no puede estar vacío.")

        valor_clean = self._normalize_learning_target(tipo_clean, valor_objetivo)
        if not valor_clean and tipo_clean != "ignorar_patron":
            raise ValueError("El valor objetivo no puede estar vacío.")

        etiqueta_clean = str(etiqueta or "").strip()
        now_iso = datetime.now().isoformat(timespec="seconds")

        with closing(self._connect()) as conn, conn:
            existing = conn.execute(
                """
                SELECT * FROM aprendizaje
                WHERE tipo = ? AND zona = ? AND patron = ?
                LIMIT 1
                """,
                (tipo_clean, zona_clean, patron_norm),
            ).fetchone()

            if existing:
                if str(existing["origen"]) == "manual" and origen_clean == "auto":
                    return dict(existing)
                conn.execute(
                    """
                    UPDATE aprendizaje
                    SET origen = ?,
                        valor_objetivo = ?,
                        etiqueta = ?,
                        solicitud_id = COALESCE(?, solicitud_id),
                        updated_at = ?,
                        activo = 1
                    WHERE id = ?
                    """,
                    (
                        origen_clean,
                        valor_clean,
                        etiqueta_clean,
                        solicitud_id,
                        now_iso,
                        int(existing["id"]),
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM aprendizaje WHERE id = ?",
                    (int(existing["id"]),),
                ).fetchone()
                return dict(row)

            cur = conn.execute(
                """
                INSERT INTO aprendizaje (
                    created_at, updated_at, tipo, origen, zona, patron,
                    valor_objetivo, etiqueta, solicitud_id, hits, activo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1)
                """,
                (
                    now_iso,
                    now_iso,
                    tipo_clean,
                    origen_clean,
                    zona_clean,
                    patron_norm,
                    valor_clean,
                    etiqueta_clean,
                    solicitud_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM aprendizaje WHERE id = ?",
                (int(cur.lastrowid),),
            ).fetchone()
            return dict(row)

    def list_learning(
        self,
        *,
        tipo: str = "",
        zona: str = "",
        only_active: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Lista reglas aprendidas ordenadas por prioridad manual, uso e ID."""
        clauses: list[str] = []
        params: list[Any] = []
        if (tipo or "").strip():
            clauses.append("tipo = ?")
            params.append(tipo.strip())
        if (zona or "").strip():
            clauses.append("(zona = ? OR zona = '')")
            params.append(zona.strip())
        if only_active:
            clauses.append("activo = 1")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit or 200), 1000))
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM aprendizaje
                {where_sql}
                ORDER BY (origen = 'manual') DESC, activo DESC, hits DESC, id DESC
                LIMIT ?
                """,
                [*params, safe_limit],
            ).fetchall()
            return [dict(r) for r in rows]

    def get_learning_summary(self) -> dict[str, Any]:
        """Retorna métricas resumen de reglas aprendidas."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN activo = 1 THEN 1 ELSE 0 END) AS active,
                       COALESCE(SUM(hits), 0) AS total_hits
                FROM aprendizaje
                """
            ).fetchone()
            by_tipo: dict[str, int] = {}
            for r in conn.execute("SELECT tipo, COUNT(*) AS cnt FROM aprendizaje GROUP BY tipo"):
                by_tipo[str(r["tipo"])] = int(r["cnt"] or 0)
            by_origen: dict[str, int] = {}
            for r in conn.execute("SELECT origen, COUNT(*) AS cnt FROM aprendizaje GROUP BY origen"):
                by_origen[str(r["origen"])] = int(r["cnt"] or 0)
            return {
                "total": int(row["total"] or 0) if row else 0,
                "active": int(row["active"] or 0) if row else 0,
                "total_hits": int(row["total_hits"] or 0) if row else 0,
                "by_tipo": by_tipo,
                "by_origen": by_origen,
            }

    def toggle_learning(self, rule_id: int, activo: bool) -> bool:
        now_iso = datetime.now().isoformat(timespec="seconds")
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "UPDATE aprendizaje SET activo = ?, updated_at = ? WHERE id = ?",
                (1 if activo else 0, now_iso, int(rule_id)),
            )
            return cur.rowcount > 0

    def delete_learning(self, rule_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute("DELETE FROM aprendizaje WHERE id = ?", (int(rule_id),))
            return cur.rowcount > 0

    def increment_learning_hit(self, rule_id: int) -> None:
        now_iso = datetime.now().isoformat(timespec="seconds")
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE aprendizaje SET hits = hits + 1, updated_at = ? WHERE id = ?",
                (now_iso, int(rule_id)),
            )

    def _active_rules_for(self, tipo: str, zona: str) -> list[dict[str, Any]]:
        zona_clean = (zona or "").strip()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT * FROM aprendizaje
                WHERE tipo = ? AND activo = 1 AND (zona = ? OR zona = '')
                ORDER BY (zona = ?) DESC, (origen = 'manual') DESC, length(patron) DESC, hits DESC, id DESC
                """,
                (tipo, zona_clean, zona_clean),
            ).fetchall()
            return [dict(r) for r in rows]

    def find_pdv_alias(self, raw_text: str, zona: str, *, record_hit: bool = True) -> dict[str, Any] | None:
        norm_text = _norm_learning_pattern(raw_text)
        if len(norm_text) < 2:
            return None
        candidates = self._active_rules_for("pdv_alias", zona)
        for item in candidates:
            if item["patron"] == norm_text:
                if record_hit:
                    self.increment_learning_hit(int(item["id"]))
                return item
        for item in candidates:
            pat = str(item["patron"])
            if len(pat) >= 4 and pat in norm_text:
                if record_hit:
                    self.increment_learning_hit(int(item["id"]))
                return item
        return None

    def find_ignore_pattern(self, texto_mensaje: str, zona: str) -> dict[str, Any] | None:
        norm_text = _norm_learning_pattern(texto_mensaje)
        if not norm_text:
            return None
        if any(kw in norm_text for kw in _IGNORE_GUARD_KEYWORDS):
            return None
        for item in self._active_rules_for("ignorar_patron", zona):
            pat = str(item["patron"])
            if len(pat) >= 4 and pat in norm_text:
                self.increment_learning_hit(int(item["id"]))
                return item
        return None

    def find_motivo_pattern(self, texto_mensaje: str, zona: str, *, record_hit: bool = True) -> dict[str, Any] | None:
        norm_text = _norm_learning_pattern(texto_mensaje)
        if not norm_text:
            return None
        candidates = self._active_rules_for("motivo_patron", zona)
        matched = next((i for i in candidates if i["patron"] == norm_text), None)
        if matched is None:
            matched = next(
                (i for i in candidates if len(str(i["patron"])) >= 4 and str(i["patron"]) in norm_text),
                None,
            )
        if matched is None:
            return None
        raw_val = str(matched["valor_objetivo"] or "")
        motivo, _, nota = raw_val.partition("|")
        if record_hit:
            self.increment_learning_hit(int(matched["id"]))
        return {**matched, "motivo": motivo.strip(), "nota": nota.strip()}

    def build_gemini_learning_context(
        self,
        zona: str,
        max_items: int = 18,
        *,
        record_instruction_hits: bool = False,
    ) -> str:
        """Construye bloque breve de contexto con lo aprendido para enriquecer el prompt de Gemini."""
        zona_clean = (zona or "").strip()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT id, tipo, origen, patron, valor_objetivo, etiqueta
                FROM aprendizaje
                WHERE activo = 1 AND (zona = ? OR zona = '')
                ORDER BY (origen = 'manual') DESC, (tipo = 'instruccion') DESC, hits DESC, id DESC
                LIMIT ?
                """,
                (zona_clean, max(1, int(max_items))),
            ).fetchall()

        if not rows:
            return ""

        lines: list[str] = []
        instruction_ids: list[int] = []
        has_motivo_patron = False
        for r in rows:
            tipo = str(r["tipo"])
            origen = str(r["origen"] or "").lower()
            patron = str(r["patron"])
            val = str(r["valor_objetivo"])
            etiqueta = str(r["etiqueta"] or "").strip()
            if tipo == "instruccion":
                lines.append(f"- Regla aprendida ({patron}): {val}")
                instruction_ids.append(int(r["id"]))
            elif tipo == "motivo_patron":
                if origen == "auto" and is_visual_dependent_motivo_pattern(patron):
                    continue
                has_motivo_patron = True
                motivo, _, nota = val.partition("|")
                lines.append(f"- Si el mensaje/foto dice '{patron}' -> motivo='{motivo}', nota='{nota}'.")
            elif tipo == "pdv_alias":
                label = f"{val} ({etiqueta})" if etiqueta else val
                lines.append(f"- El punto escrito como '{patron}' corresponde al punto oficial {label}.")
            elif tipo == "ignorar_patron":
                lines.append(f"- Mensajes con '{patron}' (sin solicitud de anulacion) deben marcarse es_anulacion=false.")
        if has_motivo_patron:
            lines.insert(
                0,
                "- IMPORTANTE: La evidencia visual de la foto siempre prevalece sobre las reglas aprendidas (si es 100% manuscrito sin impresion de maquina -> NO IMPRESO / No imprimio la serie).",
            )
        if record_instruction_hits:
            for rule_id in instruction_ids:
                self.increment_learning_hit(rule_id)
        return "\n".join(lines)

    def get_setting(self, key: str, default: str = "") -> str:
        """Lee un parámetro persistente de configuración desde SQLite."""
        clean_key = (key or "").strip()
        if not clean_key:
            return default
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT valor FROM configuracion WHERE clave = ? LIMIT 1",
                (clean_key,),
            ).fetchone()
            return str(row["valor"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        """Guarda o actualiza un parámetro persistente de configuración en SQLite."""
        clean_key = (key or "").strip()
        if not clean_key:
            raise ValueError("La clave de configuración es obligatoria.")
        now = datetime.now().isoformat(timespec="seconds")
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO configuracion (clave, valor, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(clave) DO UPDATE SET
                    valor = excluded.valor,
                    updated_at = excluded.updated_at
                """,
                (clean_key, str(value), now),
            )

    def get_alert_phones(
        self,
        *,
        default_primary: str = "",
        default_39628: str = "573166166514,573102422669",
        default_39627: str = "573188095393",
    ) -> dict[str, str]:
        """Obtiene los números de alerta WhatsApp efectivos (BD con respaldo en .env/defaults)."""
        raw_primary = self.get_setting("wa_alert_phone_primary", default_primary)
        raw_39628 = self.get_setting("wa_alert_phone_offhours_39628", default_39628)
        raw_39627 = self.get_setting("wa_alert_phone_offhours_39627", default_39627)
        return {
            "primary": normalize_wa_phone_list(raw_primary) or normalize_wa_phone_list(default_primary),
            "offhours_39628": normalize_wa_phone_list(raw_39628) or normalize_wa_phone_list(default_39628),
            "offhours_39627": normalize_wa_phone_list(raw_39627) or normalize_wa_phone_list(default_39627),
        }

    def save_alert_phones(
        self,
        *,
        primary: str,
        offhours_39628: str,
        offhours_39627: str,
    ) -> dict[str, str]:
        """Valida, normaliza y persiste los números de alerta en SQLite (soporta varios separados por coma)."""
        values = {
            "wa_alert_phone_primary": (primary or "").strip(),
            "wa_alert_phone_offhours_39628": (offhours_39628 or "").strip(),
            "wa_alert_phone_offhours_39627": (offhours_39627 or "").strip(),
        }
        normalized: dict[str, str] = {}
        for db_key, raw in values.items():
            if raw == "":
                normalized[db_key] = ""
                continue
            parsed: list[str] = []
            seen: set[str] = set()
            for part in re.split(r"[,;\r\n]+", raw):
                token = part.strip()
                if not token:
                    continue
                phone = normalize_wa_phone(token)
                if not phone:
                    raise ValueError(
                        f"Número de WhatsApp inválido: '{token}'. Use 10 dígitos (ej. 3166166514) o con prefijo 57."
                    )
                if phone not in seen:
                    seen.add(phone)
                    parsed.append(phone)
            normalized[db_key] = ",".join(parsed)

        for db_key, phone_csv in normalized.items():
            self.set_setting(db_key, phone_csv)

        return {
            "primary": normalized["wa_alert_phone_primary"],
            "offhours_39628": normalized["wa_alert_phone_offhours_39628"],
            "offhours_39627": normalized["wa_alert_phone_offhours_39627"],
        }

    def get_all_settings(self) -> dict[str, str]:
        """Retorna todas las claves guardadas en la tabla `configuracion`."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT clave, valor FROM configuracion").fetchall()
            return {str(r["clave"]): str(r["valor"]) for r in rows}

    @staticmethod
    def _group_name_for_zona(wa_groups: dict[str, str], zona: str) -> str:
        for name, z in (wa_groups or {}).items():
            if str(z) == zona:
                return str(name).strip()
        return ""

    @staticmethod
    def _parse_bool_setting(raw: str) -> bool:
        return str(raw or "").strip().lower() in {"1", "true", "yes", "si", "sí", "on"}

    def apply_settings_overrides(self, settings: Settings) -> Settings:
        """Aplica los overrides persistidos en SQLite sobre una instancia `Settings`."""
        saved = self.get_all_settings()
        if not saved:
            return settings

        changes: dict[str, Any] = {}
        for key in (
            "dry_run",
            "wa_process_own_photos",
            "wa_reply_in_dry_run",
            "require_price_match",
            "require_anulado_mark",
        ):
            if key in saved:
                changes[key] = self._parse_bool_setting(saved[key])

        if "bot_db_user_label" in saved and saved["bot_db_user_label"].strip():
            changes["bot_db_user_label"] = saved["bot_db_user_label"].strip()[:40]
        if "gemini_model" in saved and saved["gemini_model"].strip():
            changes["gemini_model"] = saved["gemini_model"].strip()
        if "gemini_api_key" in saved and saved["gemini_api_key"].strip():
            changes["gemini_api_key"] = saved["gemini_api_key"].strip()
        if "dashboard_password" in saved:
            changes["dashboard_password"] = saved["dashboard_password"]

        if "min_confidence" in saved:
            changes["min_confidence"] = max(0.1, min(float(saved["min_confidence"]), 1.0))
        if "price_tolerance_cop" in saved:
            changes["price_tolerance_cop"] = max(0.0, float(saved["price_tolerance_cop"]))
        if "wa_followup_text_seconds" in saved:
            changes["wa_followup_text_seconds"] = max(0, min(int(float(saved["wa_followup_text_seconds"])), 30))
        if "wa_process_last_on_start" in saved:
            changes["wa_process_last_on_start"] = max(0, min(int(float(saved["wa_process_last_on_start"])), 15))

        if "wa_group_servired" in saved or "wa_group_multired" in saved:
            g_serv = saved.get("wa_group_servired", self._group_name_for_zona(settings.wa_groups, "39628")).strip()
            g_mult = saved.get("wa_group_multired", self._group_name_for_zona(settings.wa_groups, "39627")).strip()
            new_groups: dict[str, str] = {}
            if g_serv:
                new_groups[g_serv] = "39628"
            if g_mult:
                new_groups[g_mult] = "39627"
            if new_groups:
                changes["wa_groups"] = new_groups

        if "wa_alert_phone_primary" in saved:
            changes["wa_alert_phone"] = normalize_wa_phone_list(saved["wa_alert_phone_primary"])
        if "wa_alert_phone_offhours_39628" in saved:
            changes["wa_alert_phone_offhours_39628"] = normalize_wa_phone_list(saved["wa_alert_phone_offhours_39628"])
        if "wa_alert_phone_offhours_39627" in saved:
            changes["wa_alert_phone_offhours_39627"] = normalize_wa_phone_list(saved["wa_alert_phone_offhours_39627"])

        return replace(settings, **changes) if changes else settings

    def save_bot_settings(self, updates: dict[str, Any], current_settings: Settings) -> Settings:
        """Valida y persiste la configuración operativa del bot en SQLite."""
        if not isinstance(updates, dict):
            raise ValueError("El formato de configuración debe ser un objeto JSON.")

        def _to_bool(val: Any) -> bool:
            if isinstance(val, bool):
                return val
            return str(val or "").strip().lower() in {"1", "true", "yes", "si", "sí", "on"}

        to_store: dict[str, str] = {}

        for bool_key in (
            "dry_run",
            "wa_process_own_photos",
            "wa_reply_in_dry_run",
            "require_price_match",
            "require_anulado_mark",
        ):
            if bool_key in updates:
                to_store[bool_key] = "true" if _to_bool(updates[bool_key]) else "false"

        if "min_confidence" in updates:
            val = float(updates["min_confidence"])
            if not (0.1 <= val <= 1.0):
                raise ValueError("La confianza mínima debe estar entre 0.10 y 1.00.")
            to_store["min_confidence"] = f"{val:.2f}".rstrip("0").rstrip(".") if "." in f"{val:.2f}" else str(val)

        if "price_tolerance_cop" in updates:
            tol = float(updates["price_tolerance_cop"])
            if tol < 0:
                raise ValueError("La tolerancia de precio no puede ser negativa.")
            to_store["price_tolerance_cop"] = str(int(tol) if tol.is_integer() else tol)

        if "wa_followup_text_seconds" in updates:
            sec = int(float(updates["wa_followup_text_seconds"]))
            if not (0 <= sec <= 30):
                raise ValueError("La espera de texto aclaratorio debe estar entre 0 y 30 segundos.")
            to_store["wa_followup_text_seconds"] = str(sec)

        if "wa_process_last_on_start" in updates:
            last_n = int(float(updates["wa_process_last_on_start"]))
            if not (0 <= last_n <= 15):
                raise ValueError("El barrido al iniciar debe estar entre 0 y 15 fotos.")
            to_store["wa_process_last_on_start"] = str(last_n)

        if "gemini_model" in updates:
            model_clean = str(updates["gemini_model"] or "").strip()
            if not model_clean:
                raise ValueError("El modelo de Gemini es obligatorio.")
            to_store["gemini_model"] = model_clean

        if "bot_db_user_label" in updates:
            label_clean = str(updates["bot_db_user_label"] or "").strip()
            if not label_clean:
                raise ValueError("La etiqueta de usuario BD no puede estar vacía.")
            to_store["bot_db_user_label"] = label_clean[:40]

        if "wa_group_servired" in updates or "wa_group_multired" in updates:
            cur_serv = self._group_name_for_zona(current_settings.wa_groups, "39628")
            cur_mult = self._group_name_for_zona(current_settings.wa_groups, "39627")
            next_serv = (
                str(updates.get("wa_group_servired") or "").strip()
                if "wa_group_servired" in updates
                else cur_serv
            )
            next_mult = (
                str(updates.get("wa_group_multired") or "").strip()
                if "wa_group_multired" in updates
                else cur_mult
            )
            if not next_serv and not next_mult:
                raise ValueError("Debes mantener al menos un grupo de WhatsApp configurado.")
            if next_serv and next_mult and next_serv.lower() == next_mult.lower():
                raise ValueError("Los nombres de grupo de SERVIRED y MULTIRED no pueden ser iguales.")
            to_store["wa_group_servired"] = next_serv
            to_store["wa_group_multired"] = next_mult

        if "gemini_api_key" in updates:
            api_key_clean = str(updates["gemini_api_key"] or "").strip()
            if api_key_clean:
                to_store["gemini_api_key"] = api_key_clean

        if _to_bool(updates.get("clear_dashboard_password", False)):
            to_store["dashboard_password"] = ""
        elif "dashboard_password" in updates:
            dash_pw = str(updates["dashboard_password"] or "")
            if dash_pw != "":
                to_store["dashboard_password"] = dash_pw

        for k, v in to_store.items():
            self.set_setting(k, v)

        return self.apply_settings_overrides(current_settings)

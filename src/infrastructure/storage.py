"""Persistencia SQLite para bitácora de auditoría y control anti-duplicados."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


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
                    payload_json TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_ticket_estado ON solicitudes (zona, serie, numero, estado)"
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
                       SUM(CASE WHEN estado IN ('RECHAZADO', 'REVISION_MANUAL', 'ERROR') THEN 1 ELSE 0 END) AS fallos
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
                    }
                )

            return {
                "total": total,
                "today_total": today_total,
                "by_estado": by_estado,
                "today_by_estado": today_by_estado,
                "by_zona": by_zona,
                "valor_anulado_total": float(valor_row["total_valor"] or 0.0) if valor_row else 0.0,
                "valor_anulado_hoy": float(valor_row["today_valor"] or 0.0) if valor_row else 0.0,
                "daily_7d": daily_7d,
            }

    def list_solicitudes(
        self,
        *,
        estado: str = "",
        zona: str = "",
        search: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Lista solicitudes paginadas con filtros opcionales por estado, zona y texto."""
        clauses: list[str] = []
        params: list[Any] = []

        estado_clean = (estado or "").strip().upper()
        if estado_clean:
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

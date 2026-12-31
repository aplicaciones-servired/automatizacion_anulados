"""Cliente HTTP para consultar y registrar anulaciones en Control de Anulados."""

from __future__ import annotations

import logging
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

import requests

from src.core.models import LookupResult, VALID_MOTIVOS, VALID_NOTAS, normalize_numero

logger = logging.getLogger(__name__)


class _SearchPageParser(HTMLParser):
    """Extrae alertas, fila resultado en `#example`, botón `#editUsu` y valores base del modal."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.alerts: list[str] = []
        self.empty_messages: list[str] = []
        self.example_rows: list[list[str]] = []
        self.trigger_attrs: dict[str, str] = {}
        self.modal_defaults: dict[str, str] = {}
        self.badges: list[str] = []

        self._in_alert = False
        self._alert_buf: list[str] = []
        self._in_empty = False
        self._empty_buf: list[str] = []
        self._in_example_tbody = False
        self._in_tbody = False
        self._in_example_table = False
        self._in_tr = False
        self._in_td = False
        self._td_buf: list[str] = []
        self._current_row: list[str] = []
        self._in_badge = False
        self._badge_buf: list[str] = []
        self._in_insert_form = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k: (v or "") for k, v in attrs}
        t = tag.lower()
        cls = attrs_dict.get("class", "")

        if t == "div" and "ca-alert" in cls and "hidden" not in cls.split():
            self._in_alert = True
            self._alert_buf = []
        elif t == "div" and "ca-empty" in cls:
            self._in_empty = True
            self._empty_buf = []
        elif t == "table" and attrs_dict.get("id") == "example":
            self._in_example_table = True
        elif t == "tbody" and self._in_example_table:
            self._in_example_tbody = True
        elif t == "tr" and self._in_example_tbody:
            self._in_tr = True
            self._current_row = []
        elif t == "td" and self._in_tr:
            self._in_td = True
            self._td_buf = []
        elif t == "span" and "ca-badge" in cls and self._in_td:
            self._in_badge = True
            self._badge_buf = []
        elif t in ("a", "button") and attrs_dict.get("data-toggle") == "modal" and attrs_dict.get("data-target") == "#editUsu":
            for k, v in attrs_dict.items():
                if k.startswith("data-") and k not in {"data-toggle", "data-target", "data-dismiss"}:
                    self.trigger_attrs[k[5:]] = v
        elif t == "form" and attrs_dict.get("action") == "insert-central.php":
            self._in_insert_form = True
        elif t == "input" and self._in_insert_form:
            name = attrs_dict.get("name")
            if name:
                self.modal_defaults[name] = attrs_dict.get("value", "")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "div" and self._in_alert:
            txt = " ".join("".join(self._alert_buf).split())
            if txt:
                self.alerts.append(txt)
            self._in_alert = False
        elif t == "div" and self._in_empty:
            txt = " ".join("".join(self._empty_buf).split())
            if txt:
                self.empty_messages.append(txt)
            self._in_empty = False
        elif t == "span" and self._in_badge:
            txt = " ".join("".join(self._badge_buf).split())
            if txt:
                self.badges.append(txt)
            self._in_badge = False
        elif t == "td" and self._in_td:
            self._current_row.append(" ".join("".join(self._td_buf).split()))
            self._in_td = False
        elif t == "tr" and self._in_tr:
            if self._current_row:
                self.example_rows.append(self._current_row)
            self._in_tr = False
        elif t == "tbody" and self._in_example_tbody:
            self._in_example_tbody = False
        elif t == "table" and self._in_example_table:
            self._in_example_table = False
        elif t == "form" and self._in_insert_form:
            self._in_insert_form = False

    def handle_data(self, data: str) -> None:
        if self._in_alert:
            self._alert_buf.append(data)
        if self._in_empty:
            self._empty_buf.append(data)
        if self._in_td:
            self._td_buf.append(data)
        if self._in_badge:
            self._badge_buf.append(data)


class _ListarTableParser(HTMLParser):
    """Extrae filas de la tabla `#tabla` en `listar-servired.php` / `listar-multired.php`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self.alerts: list[str] = []
        self._in_table = False
        self._in_tbody = False
        self._in_tr = False
        self._in_td = False
        self._td_buf: list[str] = []
        self._current_row: list[str] = []
        self._in_alert = False
        self._alert_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k: (v or "") for k, v in attrs}
        t = tag.lower()
        cls = attrs_dict.get("class", "")
        if t == "table" and attrs_dict.get("id") == "tabla":
            self._in_table = True
        elif t == "tbody" and self._in_table:
            self._in_tbody = True
        elif t == "tr" and self._in_tbody:
            self._in_tr = True
            self._current_row = []
        elif t == "td" and self._in_tr:
            self._in_td = True
            self._td_buf = []
        elif t == "div" and "ca-alert" in cls and "hidden" not in cls.split():
            self._in_alert = True
            self._alert_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "td" and self._in_td:
            self._current_row.append(" ".join("".join(self._td_buf).split()))
            self._in_td = False
        elif t == "tr" and self._in_tr:
            if self._current_row:
                self.rows.append(self._current_row)
            self._in_tr = False
        elif t == "tbody" and self._in_tbody:
            self._in_tbody = False
        elif t == "table" and self._in_table:
            self._in_table = False
        elif t == "div" and self._in_alert:
            txt = " ".join("".join(self._alert_buf).split())
            if txt:
                self.alerts.append(txt)
            self._in_alert = False

    def handle_data(self, data: str) -> None:
        if self._in_td:
            self._td_buf.append(data)
        if self._in_alert:
            self._alert_buf.append(data)


def _to_float(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = raw.replace("$", "").replace(" ", "").replace(",", ".").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_search_response(html: str, zona: str, serie: str, numero: str) -> LookupResult:
    """Convierte el HTML de respuesta de `buscar-central.php` en un `LookupResult`."""
    parser = _SearchPageParser()
    parser.feed(html)

    alert_text = " | ".join(parser.alerts)
    empty_text = " | ".join(parser.empty_messages)
    badges_upper = [b.upper() for b in parser.badges]

    if not parser.example_rows:
        return LookupResult(
            found=False,
            not_found=True,
            zona=zona,
            serie=serie,
            numero=numero,
            alert_message=alert_text or empty_text or "Sin resultados para la serie y numero indicados.",
        )

    row = parser.example_rows[0]
    def col(idx: int) -> str:
        return row[idx] if idx < len(row) else ""

    estado_badge = ", ".join(parser.badges) or col(12)
    already_annulled = any("YA REGISTRADO" in b for b in badges_upper) or "YA REGISTRADO" in estado_badge.upper()
    closed = (
        any("CERRADA" in b for b in badges_upper)
        or "CERRADA" in estado_badge.upper()
        or "cierre" in alert_text.lower()
        or "no es posible realizar la anulaci" in alert_text.lower()
    )

    modal_fields: dict[str, str] = {}
    if parser.trigger_attrs:
        modal_fields = dict(parser.modal_defaults)
        modal_fields.update(parser.trigger_attrs)

    existing_match = re.search(r"c[oó]digo\s*#(\d+)", alert_text, re.IGNORECASE)
    existing_codigo = existing_match.group(1) if existing_match else None

    can_annul = bool(parser.trigger_attrs) and not already_annulled and not closed

    return LookupResult(
        found=True,
        can_annul=can_annul,
        already_annulled=already_annulled,
        closed=closed,
        not_found=False,
        zona=zona,
        serie=serie,
        numero=numero,
        fecha=col(0),
        hora=col(1),
        serie_completa=col(2),
        consecutivo=col(3),
        loteria=col(4),
        fecha_sorteo=col(5),
        hora_final=col(6),
        valor=_to_float(col(7)),
        utilidad=_to_float(col(8)),
        documento=col(9),
        vendedor=col(10),
        hora_consulta=col(11),
        estado_badge=estado_badge,
        existing_codigo=existing_codigo,
        alert_message=alert_text,
        modal_fields=modal_fields,
    )


def parse_listar_codigo(html: str, serie_completa: str) -> str | None:
    """Extrae el `Codigo` (ID) de una fila coincidente en `listar-servired.php` / `listar-multired.php`."""
    parser = _ListarTableParser()
    parser.feed(html)
    target = serie_completa.strip().upper()

    for row in parser.rows:
        if len(row) >= 4 and row[3].strip().upper() == target and row[0].strip().isdigit():
            return row[0].strip()

    if len(parser.rows) == 1 and parser.rows[0] and parser.rows[0][0].strip().isdigit():
        return parser.rows[0][0].strip()
    return None


def extract_codigo_from_response(html: str) -> str | None:
    """Intenta extraer el `Codigo` / ID generado directamente de la respuesta HTML."""
    for pattern in (
        r"(?:c[oó]digo|id(?:\s+generado)?|registro)\s*(?:n[°ºo.]?|:|#)?\s*[:#]?\s*(\d{3,10})",
        r"data-codigo=[\"'](\d{3,10})[\"']",
    ):
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            return match.group(1)
    return None


class _InsertResultParser(HTMLParser):
    """Parsea la tarjeta `ca-resultado` emitida por `ca_render_resultado` en `insert-central.php`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.success: bool | None = None
        self.title = ""
        self.subtitle = ""
        self._in_title = False
        self._title_buf: list[str] = []
        self._in_subtitle = False
        self._subtitle_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k: (v or "") for k, v in attrs}
        cls = attrs_dict.get("class", "").split()
        t = tag.lower()
        if t == "div" and "ca-resultado" in cls:
            if "ca-resultado--exito" in cls:
                self.success = True
            elif "ca-resultado--error" in cls:
                self.success = False
        elif t == "h2" and "ca-resultado__titulo" in cls:
            self._in_title = True
            self._title_buf = []
        elif t == "p" and "ca-resultado__subtitulo" in cls:
            self._in_subtitle = True
            self._subtitle_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "h2" and self._in_title:
            self.title = " ".join("".join(self._title_buf).split())
            self._in_title = False
        elif t == "p" and self._in_subtitle:
            self.subtitle = " ".join("".join(self._subtitle_buf).split())
            self._in_subtitle = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        if self._in_subtitle:
            self._subtitle_buf.append(data)


def parse_insert_result(html: str) -> tuple[bool | None, str, str]:
    """Retorna `(es_exito, titulo, subtitulo)` de la respuesta de `insert-central.php`."""
    parser = _InsertResultParser()
    parser.feed(html)
    return (parser.success, parser.title, parser.subtitle)


class ControlAnuladosClient:
    """Cliente HTTP con manejo de sesión PHP y re-login automático."""

    def __init__(self, base_url: str, username: str, password: str, timeout: int = 15) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.username = username
        self.password = password
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        self._authenticated = False

    def _url(self, path: str) -> str:
        return urljoin(self.base_url, path)

    @staticmethod
    def _decode_utf8(resp: requests.Response) -> str:
        if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
            resp.encoding = "utf-8"
        return resp.text

    @staticmethod
    def _needs_login(resp: requests.Response) -> bool:
        return 'name="txtlogin"' in resp.text or "index.php" in resp.url

    def login(self) -> None:
        """Inicia sesión en `index.php` y valida acceso a `buscar-central.php`."""
        if not self.username or not self.password:
            raise RuntimeError("Faltan CA_USER o CA_PASS en el archivo .env.")

        self.session.get(self._url("index.php"), timeout=self.timeout)
        self.session.post(
            self._url("index.php"),
            data={"txtlogin": self.username, "txtpass": self.password},
            allow_redirects=True,
            timeout=self.timeout,
        )
        check = self.session.get(self._url("buscar-central.php"), timeout=self.timeout)
        if check.status_code != 200 or self._needs_login(check):
            self._authenticated = False
            raise RuntimeError("No fue posible iniciar sesión en Control de Anulados (verifique usuario/contraseña).")
        self._authenticated = True
        logger.info("Sesión iniciada correctamente en Control de Anulados.")

    def _ensure_session(self) -> None:
        if not self._authenticated:
            self.login()

    def buscar_formulario(
        self,
        zona: str,
        serie: str,
        numero: str,
        *,
        allow_expired: bool = False,
    ) -> LookupResult:
        """Consulta un formulario en `buscar-central.php` (solo lectura)."""
        _ = allow_expired
        self._ensure_session()
        num_norm = normalize_numero(numero)
        payload = {
            "ZONA": str(zona).strip(),
            "serie": str(serie).strip().upper(),
            "numero": num_norm,
            "buscar": "",
        }
        resp = self.session.post(self._url("buscar-central.php"), data=payload, timeout=self.timeout)
        if self._needs_login(resp):
            logger.info("Sesión expirada al buscar; reintentando login.")
            self.login()
            resp = self.session.post(self._url("buscar-central.php"), data=payload, timeout=self.timeout)

        resp.raise_for_status()
        return parse_search_response(
            self._decode_utf8(resp),
            zona=str(zona).strip(),
            serie=str(serie).strip().upper(),
            numero=num_norm,
        )

    @staticmethod
    def build_insert_payload(
        lookup: LookupResult,
        motivo: str,
        nota: str,
        observaciones: str = "",
    ) -> dict[str, str]:
        """Construye el payload exacto esperado por `insert-central.php`."""
        if motivo not in VALID_MOTIVOS:
            raise ValueError(f"Motivo inválido: {motivo}")
        if nota not in VALID_NOTAS:
            raise ValueError(f"Causal (NOTA) inválida: {nota}")

        payload = dict(lookup.modal_fields)
        if "zona" not in payload or not payload["zona"]:
            payload["zona"] = lookup.zona
        if "serie" not in payload or not payload["serie"]:
            payload["serie"] = lookup.serie_completa or f"{lookup.serie}{lookup.numero}"
        if "consecutivo" not in payload or not payload["consecutivo"]:
            payload["consecutivo"] = lookup.consecutivo
        if "fecha" not in payload or not payload["fecha"]:
            payload["fecha"] = lookup.fecha
        if "hora" not in payload or not payload["hora"]:
            payload["hora"] = lookup.hora
        if "loteria" not in payload or not payload["loteria"]:
            payload["loteria"] = lookup.loteria
        if "fecha_sorteo" not in payload or not payload["fecha_sorteo"]:
            payload["fecha_sorteo"] = lookup.fecha_sorteo
        if "hora_final" not in payload or not payload["hora_final"]:
            payload["hora_final"] = lookup.hora_final
        if ("valor" not in payload or not payload["valor"]) and lookup.valor is not None:
            payload["valor"] = str(int(lookup.valor) if lookup.valor.is_integer() else lookup.valor)
        if ("utilidad_c" not in payload or not payload["utilidad_c"]) and lookup.utilidad is not None:
            payload["utilidad_c"] = str(int(lookup.utilidad) if lookup.utilidad.is_integer() else lookup.utilidad)
        if "documento_c" not in payload or not payload["documento_c"]:
            payload["documento_c"] = lookup.documento
        if "nombre_c" not in payload or not payload["nombre_c"]:
            payload["nombre_c"] = lookup.vendedor
        if "hora_consulta" not in payload or not payload["hora_consulta"]:
            payload["hora_consulta"] = lookup.hora_consulta

        payload["motivo"] = motivo
        payload["nota"] = nota
        payload["observaciones_registro"] = observaciones.strip()
        payload.setdefault("estado", "PENDIENTE")
        payload["estado_entrega"] = "N" if motivo == "NO IMPRESO" else payload.get("estado_entrega") or "P"
        return payload

    def buscar_codigo_registrado(self, zona: str, serie_completa: str) -> str | None:
        """Consulta `listar-servired.php` o `listar-multired.php` para obtener el `Codigo` generado."""
        self._ensure_session()
        endpoint = "listar-servired.php" if str(zona).strip() == "39628" else "listar-multired.php"
        resp = self.session.get(
            self._url(endpoint),
            params={"campo": serie_completa, "buscar": "1"},
            timeout=self.timeout,
        )
        if self._needs_login(resp):
            self.login()
            resp = self.session.get(
                self._url(endpoint),
                params={"campo": serie_completa, "buscar": "1"},
                timeout=self.timeout,
            )
        resp.raise_for_status()
        return parse_listar_codigo(self._decode_utf8(resp), serie_completa)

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
        """Registra la anulación en `insert-central.php` (o la simula si `dry_run=True`)."""
        payload = self.build_insert_payload(lookup, motivo=motivo, nota=nota, observaciones=observaciones)
        if fecha_override:
            payload["fecha"] = fecha_override
        if hora_override:
            payload["hora"] = hora_override
            payload["hora_consulta"] = hora_override
        serie_completa = payload.get("serie") or f"{lookup.serie}{lookup.numero}"

        if dry_run:
            return (
                True,
                None,
                payload,
                "Simulación DRY_RUN: formulario validado y listo para insert-central.php (no enviado).",
            )

        if not lookup.modal_fields:
            return (
                False,
                None,
                payload,
                "Faltan los campos internos del formulario (firma_reglas / modal) para registrar en insert-central.php.",
            )

        self._ensure_session()
        resp = self.session.post(
            self._url("insert-central.php"),
            data=payload,
            allow_redirects=True,
            timeout=self.timeout,
        )
        if self._needs_login(resp):
            return (False, None, payload, "La sesión expiró al enviar insert-central.php.")

        resp.raise_for_status()
        html = self._decode_utf8(resp)
        insert_ok, title, subtitle = parse_insert_result(html)
        result_msg = f"{title}: {subtitle}".strip(": ") if (title or subtitle) else ""

        if insert_ok is False:
            return (False, None, payload, result_msg or "El aplicativo rechazó el registro de la anulación.")

        parser = _ListarTableParser()
        parser.feed(html)
        alert_text = " | ".join(parser.alerts)
        combined_msg = result_msg or alert_text

        if insert_ok is None and (
            "error" in combined_msg.lower() or "no es posible" in combined_msg.lower() or "inval" in combined_msg.lower()
        ):
            return (False, None, payload, combined_msg)

        codigo = parse_listar_codigo(html, serie_completa) or extract_codigo_from_response(html)
        if not codigo:
            codigo = self.buscar_codigo_registrado(lookup.zona, serie_completa)

        if codigo:
            return (True, codigo, payload, combined_msg or "Anulación registrada correctamente.")

        if insert_ok is True:
            return (
                True,
                None,
                payload,
                combined_msg or "Anulación registrada, pero no se pudo leer el Código en el listado.",
            )

        return (
            False,
            None,
            payload,
            combined_msg or "Se envió la solicitud a insert-central.php pero no se pudo confirmar el registro.",
        )

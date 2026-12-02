"""Carga de configuración desde `.env` y variables de entorno."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


def parse_env_file(env_path: Path) -> dict[str, str]:
    """Lee un archivo `.env` sencillo usando solo la librería estándar."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        values[key] = val
    return values


def _as_bool(raw: str | None, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def normalize_wa_phone(raw: str | None) -> str:
    """Normaliza un número celular WhatsApp a formato internacional (ej. `324 2675789` -> `573242675789`)."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) < 10:
        return ""
    if len(digits) == 10 and digits.startswith("3"):
        return f"57{digits}"
    return digits


def split_wa_phones(raw: str | None) -> list[str]:
    """Divide una cadena de números (separados por coma, `;` o salto de línea), normaliza y deduplica."""
    result: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\r\n]+", raw or ""):
        token = part.strip()
        if not token:
            continue
        phone = normalize_wa_phone(token)
        if phone and phone not in seen:
            seen.add(phone)
            result.append(phone)
    return result


def normalize_wa_phone_list(raw: str | None) -> str:
    """Normaliza uno o varios teléfonos WhatsApp y los une separados por coma."""
    return ",".join(split_wa_phones(raw))


@dataclass(frozen=True)
class Settings:
    """Configuración inmutable de la aplicación."""

    base_dir: Path
    base_url: str
    ca_user: str
    ca_pass: str
    backend_mode: str
    bot_db_user_label: str
    oracle_host: str
    oracle_port: int
    oracle_sid: str
    oracle_user: str
    oracle_pass: str
    oracle_client_dir: str
    mysql_host: str
    mysql_port: int
    mysql_db: str
    mysql_user: str
    mysql_pass: str
    dry_run: bool
    gemini_api_key: str
    gemini_model: str
    wa_groups: dict[str, str]
    wa_poll_seconds: int
    wa_reply_in_dry_run: bool
    wa_process_own_photos: bool
    wa_headless: bool
    wa_alert_phone: str
    wa_alert_phone_offhours_39628: str
    wa_alert_phone_offhours_39627: str
    wa_process_last_on_start: int
    wa_followup_text_seconds: int
    min_confidence: float
    require_price_match: bool
    price_tolerance_cop: float
    require_anulado_mark: bool
    dashboard_host: str
    dashboard_port: int
    dashboard_password: str
    data_dir: Path
    db_path: Path
    fotos_dir: Path
    profile_dir: Path
    logs_dir: Path
    puntos_venta_path: Path

    @classmethod
    def load(cls, base_dir: Path | None = None) -> "Settings":
        """Carga configuración combinando `.env` y variables de entorno del sistema."""
        root = (base_dir or Path(__file__).resolve().parents[2]).resolve()
        file_env = parse_env_file(root / ".env")

        def get(key: str, default: str = "") -> str:
            if key in os.environ and os.environ[key] != "":
                return os.environ[key]
            return file_env.get(key, default)

        base_url = get("CA_BASE_URL", "http://172.20.1.92/SERVICIOS.TI.JAMUNDI/controlanulados2/").rstrip("/") + "/"
        backend_mode = (get("BACKEND_MODE", "db") or "db").strip().lower()
        if backend_mode not in {"db", "web"}:
            backend_mode = "db"
        bot_db_user_label = (get("BOT_DB_USER_LABEL", "BOT_ANULADOS") or "BOT_ANULADOS").strip()

        default_ora_client = ""
        for candidate in (
            "/opt/oracle/instantclient",
            r"C:\app\Aplicaciones\product\21c\dbhomeXE\bin",
        ):
            if Path(candidate).exists():
                default_ora_client = candidate
                break
        oracle_client_dir = get("ORACLE_CLIENT_DIR", default_ora_client).strip()
        if oracle_client_dir and not Path(oracle_client_dir).exists() and default_ora_client:
            oracle_client_dir = default_ora_client

        wa_servired = get("WA_GROUP_SERVIRED", "ANULADOS SERVIRED").strip()
        wa_multired = get("WA_GROUP_MULTIRED", "ANULADOS MULTIRED").strip()

        wa_groups: dict[str, str] = {}
        if wa_servired:
            wa_groups[wa_servired] = "39628"
        if wa_multired:
            wa_groups[wa_multired] = "39627"

        data_dir = root / "data"
        fotos_dir = data_dir / "fotos"
        profile_dir = data_dir / "whatsapp_profile"
        logs_dir = root / "logs"

        return cls(
            base_dir=root,
            base_url=base_url,
            ca_user=get("CA_USER"),
            ca_pass=get("CA_PASS"),
            backend_mode=backend_mode,
            bot_db_user_label=bot_db_user_label,
            oracle_host=get("ORACLE_HOST").strip(),
            oracle_port=int(get("ORACLE_PORT", "1521") or "1521"),
            oracle_sid=get("ORACLE_SID").strip(),
            oracle_user=get("ORACLE_USER").strip(),
            oracle_pass=get("ORACLE_PASS"),
            oracle_client_dir=oracle_client_dir,
            mysql_host=get("MYSQL_HOST").strip(),
            mysql_port=int(get("MYSQL_PORT", "3306") or "3306"),
            mysql_db=get("MYSQL_DB", "GAMBLE").strip() or "GAMBLE",
            mysql_user=get("MYSQL_USER").strip(),
            mysql_pass=get("MYSQL_PASS"),
            dry_run=_as_bool(get("DRY_RUN", "true"), True),
            gemini_api_key=get("GEMINI_API_KEY").strip(),
            gemini_model=get("GEMINI_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen",
            wa_groups=wa_groups,
            wa_poll_seconds=max(2, int(get("WA_POLL_SECONDS", "6") or "6")),
            wa_reply_in_dry_run=_as_bool(get("WA_REPLY_IN_DRY_RUN", "false"), False),
            wa_process_own_photos=_as_bool(get("WA_PROCESS_OWN_PHOTOS", "true"), True),
            wa_headless=_as_bool(get("WA_HEADLESS", "false"), False),
            wa_alert_phone=normalize_wa_phone_list(get("WA_ALERT_PHONE", "")),
            wa_alert_phone_offhours_39628=normalize_wa_phone_list(
                get("WA_ALERT_PHONE_OFFHOURS_39628", get("WA_ALERT_PHONE_OFFHOURS_JAMUNDI", "3166166514,3102422669"))
            ),
            wa_alert_phone_offhours_39627=normalize_wa_phone_list(
                get("WA_ALERT_PHONE_OFFHOURS_39627", get("WA_ALERT_PHONE_OFFHOURS_YUMBO", "3188095393"))
            ),
            wa_process_last_on_start=max(0, int(get("WA_PROCESS_LAST_ON_START", "2") or "2")),
            wa_followup_text_seconds=max(0, min(int(get("WA_FOLLOWUP_TEXT_SECONDS", "6") or "6"), 30)),
            min_confidence=float(get("MIN_CONFIDENCE", "0.75") or "0.75"),
            require_price_match=_as_bool(get("REQUIRE_PRICE_MATCH", "true"), True),
            price_tolerance_cop=float(get("PRICE_TOLERANCE_COP", "0") or "0"),
            require_anulado_mark=_as_bool(get("REQUIRE_ANULADO_MARK", "true"), True),
            dashboard_host=(get("DASHBOARD_HOST", "0.0.0.0") or "0.0.0.0").strip(),
            dashboard_port=int(get("DASHBOARD_PORT", "8080") or "8080"),
            dashboard_password=get("DASHBOARD_PASSWORD", ""),
            data_dir=data_dir,
            db_path=data_dir / "anulados.db",
            fotos_dir=fotos_dir,
            profile_dir=profile_dir,
            logs_dir=logs_dir,
            puntos_venta_path=root / "catalogos" / "puntos_venta.csv",
        )

    def ensure_dirs(self) -> None:
        """Crea las carpetas locales de datos y bitácora si no existen."""
        for directory in (self.data_dir, self.fotos_dir, self.profile_dir, self.logs_dir):
            directory.mkdir(parents=True, exist_ok=True)

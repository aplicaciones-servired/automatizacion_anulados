"""Punto de entrada principal para ejecutar el bot automático de WhatsApp."""

from __future__ import annotations

import argparse
import logging
import sys

from src.core.config import Settings
from src.infrastructure.db_backend import create_backend_client
from src.business.processor import AnnulmentProcessor
from src.infrastructure.storage import AuditStorage
from src.transport.whatsapp_bot import run_whatsapp_loop


def configure_logging(settings: Settings) -> None:
    settings.ensure_dirs()
    log_file = settings.logs_dir / "bot.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Bot automático de WhatsApp para Control de Anulados.")
    parser.add_argument(
        "--ultimos",
        type=int,
        default=None,
        help="Procesar las últimas N fotos visibles en cada grupo al iniciar (default: valor de WA_PROCESS_LAST_ON_START en .env, por defecto 2; usar 0 para omitir todas)",
    )
    args = parser.parse_args()

    settings = Settings.load()
    configure_logging(settings)
    logger = logging.getLogger("run_bot")

    backend_desc = "BD directa Oracle+MySQL" if settings.backend_mode == "db" else "Web HTTP (controlanulados2)"
    logger.info("Backend de consultas/registro: %s", backend_desc)

    client = create_backend_client(settings)
    client.login()

    storage = AuditStorage(settings.db_path)
    processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)
    process_last_n = max(0, args.ultimos) if args.ultimos is not None else settings.wa_process_last_on_start
    run_whatsapp_loop(settings=settings, processor=processor, process_last_n=process_last_n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

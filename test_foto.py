"""Herramienta CLI para probar lectura de foto, consulta y validación en DRY_RUN."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from src.core.config import Settings
from src.infrastructure.db_backend import create_backend_client
from src.core.models import ExtractedTicket, normalize_numero
from src.business.processor import AnnulmentProcessor
from src.infrastructure.storage import AuditStorage


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prueba el flujo completo sobre una foto o datos manuales.")
    parser.add_argument("--zona", required=True, choices=["39628", "39627"], help="39628=SERVIRED, 39627=MULTIRED")
    parser.add_argument("--foto", type=Path, help="Ruta a la foto de la colilla")
    parser.add_argument("--texto", default="", help="Texto/motivo enviado junto a la foto")
    parser.add_argument("--serie", help="Modo prueba directa sin Gemini/OCR: G1S, G1M, 100 o 200")
    parser.add_argument("--numero", help="Modo prueba directa: número de formulario (hasta 10 dígitos)")
    parser.add_argument("--motivo", help="Modo prueba directa: EN BLANCO, BIEN IMPRESO, MAL IMPRESO, NO IMPRESO, PROMOCIONAL")
    parser.add_argument("--nota", help="Modo prueba directa: causal exacta del aplicativo")
    parser.add_argument("--valor", type=int, help="Modo prueba directa: precio en pesos de la foto para validar coincidencia")
    parser.add_argument("--obs", default="", help="Observación adicional opcional")
    parser.add_argument("--live", action="store_true", help="Desactiva DRY_RUN solo si realmente deseas registrar la anulación")
    return parser


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = build_parser().parse_args()

    settings = Settings.load()
    object.__setattr__(settings, "dry_run", not args.live)

    client = create_backend_client(settings)
    client.login()

    storage = AuditStorage(settings.db_path)
    processor = AnnulmentProcessor(settings=settings, client=client, storage=storage)

    override = None
    if args.serie and args.numero and args.motivo and args.nota:
        override = ExtractedTicket(
            tiene_marca_anulado=True,
            serie=args.serie.strip().upper(),
            numero=normalize_numero(args.numero),
            motivo=args.motivo.strip().upper(),
            nota=args.nota.strip(),
            observaciones=args.obs.strip(),
            valor_foto=args.valor,
            confianza=1.0,
            explicacion="Prueba manual directa por CLI",
            motor="manual",
        )
    elif not args.foto:
        raise SystemExit("Debes indicar --foto <ruta> o los parámetros manuales (--serie --numero --motivo --nota).")

    if override is not None:
        outcome = processor.process_request(
            zona=args.zona,
            grupo=f"CLI_{args.zona}",
            remitente="Prueba CLI",
            texto_mensaje=args.texto,
            foto_path=args.foto,
            override_extraction=override,
            persist=args.live,
        )
        outcomes = [outcome]
        reply_text = outcome.reply_text
    else:
        assert args.foto is not None
        outcomes, reply_text = processor.process_message(
            zona=args.zona,
            grupo=f"CLI_{args.zona}",
            remitente="Prueba CLI",
            texto_mensaje=args.texto,
            foto_path=args.foto,
            persist=args.live,
        )

    print("\n=== RESULTADO ===")
    payload_out = outcomes[0].model_dump() if len(outcomes) == 1 else [o.model_dump() for o in outcomes]
    print(json.dumps(payload_out, ensure_ascii=False, indent=2))
    print("\n=== MENSAJE PARA WHATSAPP ===")
    print(reply_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Extracción de datos (uno o varios formularios) desde la foto y el mensaje de WhatsApp."""

from __future__ import annotations

import base64
from collections.abc import Mapping
import io
import json
import logging
import re
import time
import unicodedata
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageEnhance, ImageOps

from src.core.models import (
    ExtractedBatch,
    ExtractedTicket,
    PRINT_DEFECT_NOTAS,
    VALID_MOTIVOS,
    VALID_NOTAS,
    VALID_SERIES,
    normalize_numero,
)

logger = logging.getLogger(__name__)

FALLBACK_GEMINI_MODELS: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
)
HIGH_PRECISION_ESCALATION_MODEL = "gemini-4-carbon"
_SUSPICIOUS_MARK_TRACE_KEYWORDS = (
    "firma",
    "rubrica",
    "trazo",
    "ondulad",
    "garabato",
    "ray",
    "diagonal",
    "vertical",
    "curv",
    "bucle",
)
_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
_DAILY_QUOTA_COOLDOWN_SECONDS = 600.0
_RPM_QUOTA_COOLDOWN_SECONDS = 45.0
_MODEL_COOLDOWN_UNTIL: dict[str, float] = {}
_ANULADO_MARK_RE = re.compile(
    r"(?:\bANUL\.(?=\s|$|[,;:!])|\b(?:ANUL(?:AD[OA]?S?|D[OA]S?|AR(?:ON)?|AL[OA]|O|ACION)?|AUNLAD[OA]?S?|ANVLAD[OA]?S?|NULAD[OA]S?)\b)",
    re.IGNORECASE,
)
_NEGATIVE_MARK_PHRASES = (
    "no se ve",
    "no aparece",
    "no tiene",
    "no contiene",
    "no se observa",
    "no esta escrita",
    "no está escrita",
    "sin la palabra",
    "sin marca",
    "sin anulado",
    "sin anular",
    "no anulado",
    "no anular",
    "ausente",
)


def has_anulado_mark_text(text: str) -> bool:
    """Retorna True si el texto contiene ANULADO/ANULADA/ANULADOS/ANULAR/ANULACIÓN o abreviaciones manuscritas equivalentes."""
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return bool(_ANULADO_MARK_RE.search(stripped))


def _is_positive_anulado_mark_evidence(text: str) -> bool:
    """Retorna True si la transcripción cita explícitamente la marca física ANULADO/ANULAR sin negarla."""
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return False
    low = _strip_accents_lower(cleaned)
    if low in {"no", "sin", "ninguno", "ninguna", "n/a", "na"} or low.startswith(
        ("no ", "no,", "no.", "sin ", "ningun ", "ninguna ", "n/a")
    ):
        return False
    if any(phrase in low for phrase in _NEGATIVE_MARK_PHRASES):
        return False
    return has_anulado_mark_text(cleaned)

_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "serie": {
            "type": "string",
            "description": "Prefijo de serie del formulario: G1S, G1M, 100 o 200. NUNCA uses MYS (Frm:MYS... es el consecutivo). Si no es legible, cadena vacia.",
        },
        "numero": {
            "type": "string",
            "description": "Numero de 10 digitos despues del prefijo de serie (completar con ceros a la izquierda si aplica).",
        },
        "serie_impresa_en_tiquete": {
            "type": "boolean",
            "description": (
                "true si la serie del formulario (ID:/Id:/SER: con G1S, G1M, 100 o 200) SI aparece impresa "
                "termicamente por la maquina en la colilla (aunque el tiquete este incompleto, cortado, remontado "
                "o tenga escrito a mano 'no imprimio'). false siempre que la serie NO haya sido impresa por la maquina "
                "(nota manuscrita a lapicero/esfero sin lineas impresas termicas/matriciales como F.V:, F.S:, Frm:MYS, "
                "TER: o Nro.Juego), incluso si esta escrita sobre papel oficial con marca de agua Gane y franja azul 'Loteria del Valle'."
            ),
        },
        "tiene_marca_agua_gane": {
            "type": "boolean",
            "description": (
                "Observa la segunda imagen con saturacion realzada: true si el fondo del papel detras de los numeros "
                "tiene logos diagonales repetidos de color naranja/amarillo que dicen 'Gane' o la franja vertical azul "
                "'Compre Ya Loteria del Valle' en el borde derecho. false si el fondo del papel es blanco liso y uniforme "
                "sin los logos 'Gane' ni franja azul (NUNCA supongas que existen si no se ven claramente)."
            ),
        },
        "motivo": {
            "type": "string",
            "description": "Exactamente uno de: EN BLANCO, BIEN IMPRESO, MAL IMPRESO, NO IMPRESO, PROMOCIONAL.",
        },
        "nota": {
            "type": "string",
            "description": (
                "Exactamente una de estas causales: Error en el valor del formulario | Error en el numero de serie | "
                "Error en la loteria | Formulario impreso en papel blanco | Impresion incompleta (termino de rollo) | "
                "Serie ilegible | Serie duplicada | Informacion remontada | Informacion incompleta | No imprimio la serie | "
                "Formulario no llego fisico | Formulario cortado o danado | Impreso en lapiz | Otros"
            ),
        },
        "observaciones": {
            "type": "string",
            "description": (
                "Unicamente la observacion o motivo corto en mayusculas (ej. 'NO IMPRIMIO', "
                "'SE ACABO EL ROLLO', 'ERROR EN LOTERIA'), sin repetir nombre, cedula, loteria ni valor."
            ),
        },
        "valor_foto": {
            "type": "integer",
            "description": (
                "Precio TOTAL exacto por formulario en pesos colombianos tomado de Total$ / Tot$ / TOTAL $ "
                "(verificando Sub$ + Iva$ = Total$), incluso si esta encerrado en un circulo o resaltado "
                "(ej. Total$8,000 -> 8000, TOTAL $9,000 -> 9000, valor: $ 2380 -> 2380, 'Valor: 5.000 c/u' -> 5000). "
                "NUNCA sumes unicamente las filas de Valor de Nro.Juego ignorando multiples loterias. 0 si no es legible."
            ),
        },
        "cedula_foto": {
            "type": "string",
            "description": "Digitos visibles de la cedula del vendedor/colocador (ej. 1243138673 o 1002987941). Vacio si no se ve.",
        },
        "loteria_foto": {
            "type": "string",
            "description": (
                "Nombre o codigo de loteria/sorteo visto en la foto o texto. Si corresponde a Año Nuevo "
                "('AÑO NUEVO', 'AN4', 'AN3'), Quincenazo ('QUINCENAZO', 'QZO') o Dominguero ('DOMINGUERO', '4DM'), "
                "incluyelo siempre (ej. 'BOGOT - AÑO NUEVO', 'QUINCENAZO', 'DOMINGUERO'). Vacio si no se ve."
            ),
        },
        "punto_venta_foto": {
            "type": "string",
            "description": (
                "Nombre o numero del punto de venta visto en la foto o texto de WhatsApp "
                "(ej. 'Portal Jamundi 2', 'Carbonero', 'Punto 88', 'Pto 27', 'Terranova 3'). Vacio si no aparece."
            ),
        },
        "confianza": {
            "type": "number",
            "description": "Nivel de confianza entre 0.0 y 1.0 sobre serie, numero, precio y motivo.",
        },
        "texto_marca_anulado": {
            "type": "string",
            "description": (
                "Transcripcion literal de la palabra ANULADO, ANULADA, ANULADOS, ANULAR o ANULACION si aparece "
                "escrita a mano (sola o dentro de una frase en la nota como 'Anular porque no imprimio' o 'Para anular', "
                "incluyendo letra cursiva, trazo fino, diagonal, vertical o escrita directamente "
                "ENCIMA del texto impreso como F.V, F.S, Frm, ID.TRA, TER o apuestas) o sellada sobre el papel en la foto. "
                "Cadena vacia si no aparece en la foto."
            ),
        },
        "tiene_marca_anulado": {
            "type": "boolean",
            "description": (
                "true UNICAMENTE si en la FOTO aparece escrita a mano, rayada o sellada sobre este formulario/papel "
                "(en cualquier estilo o orientacion: imprenta, cursiva, trazo fino, horizontal, vertical o diagonal, "
                "incluso escrita directamente encima de los datos impresos) la palabra ANULADO, ANULADA, ANULADOS, ANULAR o ANULACION. "
                "false si no aparece escrita en la foto (aunque el mensaje de WhatsApp diga anular o anulado)."
            ),
        },
    },
    "required": [
        "serie",
        "numero",
        "serie_impresa_en_tiquete",
        "tiene_marca_agua_gane",
        "motivo",
        "nota",
        "observaciones",
        "valor_foto",
        "cedula_foto",
        "loteria_foto",
        "punto_venta_foto",
        "confianza",
        "texto_marca_anulado",
        "tiene_marca_anulado",
    ],
}

_EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "es_anulacion": {
            "type": "boolean",
            "description": (
                "true si es una solicitud de anulacion de colilla/formulario de chance, Baloto, promocional o loteria en linea "
                "(colilla termica con 'LOTERIA ... EN LINEA' y 'Serie: G1S/G1M/100/200'); "
                "false si es devolucion de loterias fisicas preimpresas (sin colilla termica), recibo de otro servicio, meme, sticker o foto sin relacion."
            ),
        },
        "explicacion": {
            "type": "string",
            "description": "Explicacion corta de lo que se leyo en la foto y el mensaje.",
        },
        "formularios": {
            "type": "array",
            "description": "Lista de formularios encontrados en la foto (1 elemento si hay uno, 2 o mas si hay varios en la misma hoja/foto).",
            "items": _ITEM_SCHEMA,
        },
    },
    "required": ["es_anulacion", "explicacion", "formularios"],
}

_GEMINI_PROMPT = """Eres un asistente experto en analizar fotos de colillas/formularios de chance y loteria de Servired / Multired (Gane) y mensajes de WhatsApp para anularlos en Control de Anulados.

Se adjuntan DOS imagenes del mismo documento:
- Imagen 1: la foto original (para leer textos impresos, manuscritos, numeros y valores).
- Imagen 2: una version con saturacion de color aumentada especificamente para revelar si el fondo del papel tiene marcas de agua oficiales de Gane (logos diagonales naranja/amarillo que dicen "Gane" y/o franja vertical azul "Compre Ya Loteria del Valle" en el borde derecho) o si es papel blanco liso sin marcas de agua.

Analiza cuidadosamente ambas imagenes y el texto del mensaje enviado en el grupo.

Reglas de lectura de la foto:
0. Primero determina `es_anulacion`:
   - Si la foto/mensaje corresponde a **devolucion de loterias fisicas preimpresas** (billetes físicos tradicionales o listado sin colilla térmica `G1S`/`G1M`/`100`/`200`), recibos de giros/recargas, memes, stickers, saludos o algo que NO es anular formularios, responde `es_anulacion = false` y `formularios = []`.
   - **Loterías en línea SÍ son anulables (`es_anulacion = true`)**: una colilla térmica que diga `LOTERIA ... EN LINEA` (ej. `LOTERIA DEL VALLE EN LINEA`) con `Serie: G1S...`/`G1M...`/`100...`/`200...` —aunque muestre `Fraccion : 1/3` y `Valor : $6,000`— **NO** es una devolución de lotería física; responde `es_anulacion = true` y extrae el formulario.
1. Busca los codigos de formulario en la foto:
   - En colillas termicas tradicionales de chance/Baloto: despues de `ID:` (chance, ej. `ID: G1M0005454690`, `ID: G1S0004995795`) o despues de `SER:` (Baloto, ej. `SER: G1M0005519675`).
   - En colillas de **Lotería en línea** (`LOTERIA ... EN LINEA`): la serie real del formulario está tras **`Serie:`** (ej. `Serie: G1S0005588331` -> `serie = "G1S"`, `numero = "0005588331"`). **NO** la confundas con `Numero - Serie` del billete (ej. `3404-024`), `Sorteo Nro`, `Cod.Seg`, `No.Tr`, `Pto` ni el `Id:` hexadecimal (ej. `Id:46055DA1-31E`).
   - En tiquetes de terminal movil / Quincenazo (`QZO`) / Dominguero (`4DM`) / chance serie `100` o `200`: la serie real del formulario es el **`Id:` numerico de 13 digitos** ubicado justo debajo de `V:<cedula>`, el cual empieza por **`100`** o **`200`** (ej. `Id:2000238463620` -> `serie = "200"`, `numero = "0238463620"`; `Id:1000633507833` -> `serie = "100"`, `numero = "0633507833"`; `Id:1000809743506` -> `serie = "100"`, `numero = "0809743506"`).
   - **CRITICO — NUNCA devuelvas `MYS`**: `Frm:MYS...` (ej. `Frm:MYS0035618508`, `Frm:MYS0054126942`, `Frm:MYS0070743536`) es unicamente el **consecutivo**, NO la serie del formulario. Tampoco confundas el segundo `Id:` hexadecimal despues de `F.Sor:` (ej. `Id:84512A42B6C8`, `Id:15A3630C242D`), ni `ID.TRA:`, `COD.SEG:`, `V:<cedula>`, `Ag:<pdv>`, `C:76892` ni `Ter:`. En tiquetes moviles `V:` es la cedula del vendedor (`cedula_foto`).
   - En notas manuscritas (`NO IMPRESO`): la asesora escribe `Id: G1S-0004957196`, `G1M-0005309967`, `2000238463620`, `1000633507833`, etc. En letra manuscrita `G` puede parecer `6` y `1` puede parecer trazado inclinado o `I`; los prefijos validos de `serie` son UNICAMENTE `G1S`, `G1M`, `100` o `200` seguidos de 10 digitos.
   - **MULTIPLES FORMULARIOS EN UNA FOTO**: Si en la misma foto hay varios formularios independientes (por ejemplo 2, 4, 6 o mas colillas completas acomodadas en cuadricula o fila, como lotes de Quincenazos o Domingueros, incluso con "ANULADO" rayado encima), devuelve **un objeto en `formularios` por cada colilla visible**, leyendo el `Id:100...` / `Id:200...` / `ID:` de cada una, su `valor_foto` individual (ej. `Tot$4000`/`QZO 4000` -> `4000`, `Tot$2000`/`4DM 2000` -> `2000`, `valor 2400` -> `2400`, `5.000 c/u` -> `5000`), `cedula_foto`, `motivo`, `nota` y `observaciones`. Si en algun tiquete particular el rayado tapa un digito del `Id:` o el precio, pon `confianza` menor a 0.50 SOLO en ese tiquete y lee con normalidad los demas tiquetes nítidos.
   - **UN SOLO FORMULARIO CORTADO O PARTIDO EN DOS PEDAZOS**: Cuando se acaba el rollo o el tiquete se rompe/corta en dos mitades puestas una debajo o al lado de la otra (por ejemplo, la parte superior con `V:`, `ID: G1S/G1M/100/200`, `F.V:`, `ID.TRA:` y la parte inferior con `Frm: MYS...`, `TER:`, las apuestas, `Total$...`, sin un segundo `ID:` de serie propio), **NO son dos formularios sino UNO SOLO**. Devuelve un único objeto en `formularios` combinando los datos de ambas mitades (la serie/número de la parte superior junto con el valor, lotería y la marca `ANULADO`/`ANULAR` que aparezca en cualquiera de las dos partes o cruzando el corte). Solo devuelve 2 o más elementos cuando existan 2 o más colillas independientes con su propio encabezado o nota manuscrita independiente.
   - **MISMA SERIE IMPRESA DOS VECES (SERIE DUPLICADA)**: Si la impresora imprimió dos veces el MISMO formulario con exactamente el MISMO `ID:` / `SER:` (ej. arriba y abajo dice el mismo `ID: G1S0005252290`), o si la nota/mensaje dice `"salio 2 veces"`, `"salio dos veces"`, `"misma serie"`, `"serie duplicada"` o `"imprimio doble"`, **NO devuelvas 2 objetos con la misma serie y número**: devuelve **UN ÚNICO objeto** en `formularios` y clasifícalo obligatoriamente como `motivo = "MAL IMPRESO"` y `nota = "Serie duplicada"`.
2. Lee con total precision el **precio/valor TOTAL** (`Total$8,000` -> `8000`, `TOTAL $9,000` -> `9000`, `Valor : $6,000` -> `6000`, `Tot$4000` / `QZO 4000` -> `4000`, `Tot$2000` / `4DM 2000` -> `2000`, `valor 2400` -> `2400`, `Total$1,680` -> `1680`, `valor: $ 2380` -> `2380`, `Valor: 5.000 c/u` -> `5000`) y la cedula (`V:700534187`, `V:1002987941`, `V:1032386540`, `1.059.238.467`, `CC 1243138673`, etc.), ya que el sistema validara que serie y precio coincidan exactamente antes de anular. **CRITICO sobre `Total$`**: usa siempre la cifra de `Total$` / `TOTAL $` (confirmando `Sub$ + Iva$ = Total$`), incluso cuando este encerrada en un circulo o subrayada con lapicero; **NUNCA** sumes solo las filas de `Valor` de los juegos (`500+500+500+500=2000`) ignorando que el formulario juega en varias loterias (por ejemplo `VALLE-MANIZ-CHNOC-CAFNO`, donde 4 loterias × $2.000 = `Total$8,000`).
3. Clasifica `motivo` y `nota` combinando la foto (incluyendo anotaciones manuscritas **horizontales o verticales en los bordes**, como `"Imprimio en blanco"`) y el texto del mensaje:
   - Primero evalúa `serie_impresa_en_tiquete` y `tiene_marca_agua_gane`:
     - Si el formulario **NO** imprimió la serie (`serie_impresa_en_tiquete = false`, por ejemplo una nota 100% manuscrita a lapicero/esfero sin líneas impresas térmicas/matriciales como `F.V:`, `F.S:`, `Frm:MYS`, `TER:` ni `Nro.Juego` —**ya sea sobre papel oficial con marca de agua Gane y franja azul 'Loteria del Valle' o sobre papel blanco**— con el `Id:` / serie escrito a mano porque la máquina no imprimió):
       usa siempre `serie_impresa_en_tiquete = false`, **`motivo = NO IMPRESO`**, **`nota = No imprimio la serie`** (y `observaciones = "NO IMPRIMIO"` si aparece escrito). **NUNCA** uses `MAL IMPRESO / Informacion incompleta` ni `EN BLANCO` para una nota manuscrita sin impresión de la máquina.
     - **CRITICO — papel blanco liso (`EN BLANCO`)**: Si `serie_impresa_en_tiquete = true` (la máquina SÍ imprimió el tiquete) y en la **Imagen 2 (saturación aumentada)** el fondo del papel NO tiene los logos diagonales repetidos naranja/amarillo `"Gane"` ni la franja azul `"Loteria del Valle"` (`tiene_marca_agua_gane = false`), O si mencionan/escribieron a mano (incluso vertical en un margen) `imprimio en blanco`, `error rollo`, `error de rollo`, `rollo equivocado`, `rollo blanco`, `papel blanco`, `papeleria blanca` (incluyendo Quincenazo, Dominguero o Año Nuevo):
       pon `tiene_marca_agua_gane = false`, **`motivo = EN BLANCO`** y **`nota = Formulario impreso en papel blanco`** (NO uses `MAL IMPRESO`, `BIEN IMPRESO` ni `PROMOCIONAL` cuando imprimió en papel blanco sin marca de agua).
     - **CRITICO — si `serie_impresa_en_tiquete = true` y SÍ tiene marca de agua oficial (`tiene_marca_agua_gane = true`)**: **NUNCA** uses `NO IMPRESO` ni `No imprimio la serie`, aunque la asesora escriba a mano `"No imprimio"`, `"No imprimio la loteria"` o `"No imprimio el total"`. Clasifícalo como `MAL IMPRESO` con causal `Informacion incompleta` (o `Informacion remontada` si las líneas impresas están montadas/aplastadas entre sí, o `Impresion incompleta (termino de rollo)` si indican fin de rollo).
   - Si mencionan que se **acabo** o **termino** el rollo (`termino rollo`, `acabo el rollo`, papel cortado/incompleto al imprimir):
     motivo = `MAL IMPRESO`, nota = `Impresion incompleta (termino de rollo)`.
   - Si imprimió la **misma serie dos veces** / duplicada (`salio 2 veces`, `salio dos veces`, `misma serie`, `serie duplicada`, `imprimio doble`, o aparecen dos impresiones en la foto con exactamente el mismo `ID:`):
     usa **SIEMPRE** `motivo = MAL IMPRESO` y `nota = Serie duplicada` (NUNCA `BIEN IMPRESO`, aunque cada copia se vea nítida y su valor sea menor a `$6.000`).
   - Si la impresion esta corrida/montada/superpuesta encima de otro texto, o si escriben `"salio mal el paso"`, `"mal el paso"`, `"paso mal"` o `"se monto"` (ej. `Vendedor:` impreso encima de `Serie:`):
     motivo = `MAL IMPRESO`, nota = `Informacion remontada` (o `Informacion incompleta` si faltan datos).
   - **Lotería en línea (`LOTERIA ... EN LINEA`)**: **NUNCA** uses `PROMOCIONAL` aunque aparezca impresa la etiqueta `"Promocional :"`. Solo se anula si salió mal impresa (`MAL IMPRESO`).
   - Si falta información impresa (por ejemplo salió sin la cédula del cajero `V:`, encabezado cortado, falta lotería/total) o salió borroso/incompleto/dañado/remontado/duplicado —**incluso en Quincenazo (`QZO`), Dominguero (`4DM`) o Año Nuevo**— usa **SIEMPRE** `motivo = MAL IMPRESO` con la causal correspondiente (`Informacion incompleta`, `Informacion remontada`, `Impresion incompleta (termino de rollo)`, `Serie duplicada`, `Formulario cortado o danado` o `Serie ilegible`), **NUNCA** `PROMOCIONAL` ni `BIEN IMPRESO`.
   - Usa `motivo = PROMOCIONAL` ÚNICAMENTE (y **SIEMPRE**) cuando sea un **Quincenazo (`QZO`)**, **Dominguero (`4DM`)** o **Año Nuevo / Fin de año (`AÑO NUEVO`, `FIN DE AÑO`, `AN4`, `AN3`)** **bien impreso** en papel oficial Gane sin daños ni faltantes de impresión —**incluso si la asesora escribió a mano `"bien impreso"` o `"Fin de año"`** (`"Fin de año"` significa sorteo de Año Nuevo, **NUNCA** `"fin de rollo"` / `"termino de rollo"`)— con **`nota = Otros`**. Usa `Error en la loteria`, `Error en el valor del formulario` o `Error en el numero de serie` **únicamente** si ese error aparece escrito explícitamente en la foto o el mensaje (NUNCA lo inventes ni lo uses por defecto).
   - Si el tiquete esta bien impreso (NO es Quincenazo, Dominguero ni Año Nuevo) y escriben/dicen que se equivocaron de loteria, de valor o de numero:
     motivo = `BIEN IMPRESO`, y nota = `Error en la loteria` o `Error en el valor del formulario` o `Error en el numero de serie` segun corresponda. Si solo dice `"bien impreso"` sin indicar ningún error específico, usa **`nota = Otros`** (NUNCA inventes `Error en el valor del formulario`).
   - **CALIGRAFÍA FEA O ABREVIATURAS MANUSCRITAS**: Interpreta abreviaciones o trazos feos de las asesoras: `"err val"` / `"error valor"` / `"val"` -> `Error en el valor del formulario`; `"err lot"` / `"lot equiv"` -> `Error en la loteria`; `"ter rollo"` / `"acabo rollo"` -> `Impresion incompleta (termino de rollo)`; `"no imp"` -> `No imprimio la serie` (o `Informacion incompleta` si la máquina sí imprimió la serie).
4. Si un dato es dudoso o ilegible, o si el texto de WhatsApp indica una serie o un precio distinto al visible en la foto, NO lo inventes: pon `confianza` menor a 0.50 y explicalo en `explicacion`.
5. Si en la foto (manuscrito) o en el texto de WhatsApp aparece el nombre o numero del punto de venta (ej. 'Portal Jamundi 2', 'Carbonero', 'Punto 88', 'Pto 27', 'Terranova 3'), escribelo tal cual en `punto_venta_foto` (sin incluir el nombre del vendedor ni la cedula). Si no aparece, deja cadena vacia. Ademas, si en la colilla o manuscrito aparece **Año Nuevo / Fin de año** (`AÑO NUEVO`, `FIN DE AÑO`, `AN4`, `AN3`), **Quincenazo** (`QZO`) o **Dominguero** (`4DM`), incluye siempre ese nombre/codigo dentro de `loteria_foto` (ej. `BOGOT - AÑO NUEVO`, `QUINCENAZO`, `DOMINGUERO`). Si en la colilla dice `LOTERIA ... EN LINEA`, incluye siempre **`EN LINEA`** en `loteria_foto` (ej. `LOTERIA DEL VALLE EN LINEA`).
6. **MARCA OBLIGATORIA "ANULADO" / "ANULAR" EN LA FOTO (`texto_marca_anulado` y `tiene_marca_anulado`)**: Revisa con mucho cuidado toda la **imagen** —parte superior, parte media, parte inferior y copias repetidas— buscando letra **imprenta o CURSIVA FEA/DEFORMADA, en trazo fino o grueso, escrita en sentido horizontal, vertical o diagonal, incluso escrita DIRECTAMENTE ENCIMA del texto impreso** (`F.V`, `F.S`, `Frm`, `ID.TRA`, `TER`, nombre de lotería o columnas de apuestas) con lapicero/marcador/lápiz o sello diciendo `ANULADO`, `ANULADA`, `ANULADOS`, `ANULAR`, `ANULACIÓN` o abreviado/deformado por letra rápida (`Anul.`, `Anulad`, `Anulo`, con la `A` como triángulo/`4`, `n/u/l` en ondas pegadas, `d/o` abiertos o `r` parecida a `v`). **ATENCIÓN**: en colillas Gane/Servired/Multired, las asesoras frecuentemente escriben `"Anulado"` o `"Anular"` en **cursiva muy rápida, ondulada y casi vertical/diagonal ascendente atravesando la tabla de apuestas (`Nro.Juego` / `Valor`)** — que a primera vista puede parecer una firma, rúbrica o garabato vertical con una `A` grande abajo y ondas `n-u-l-a-d-o` hacia arriba — mientras que el nombre/cédula del vendedor suele ir horizontal en el borde superior o inferior. Antes de descartar ese trazo como "firma", "rúbrica" o "garabato", inspecciónalo letra por letra. Cuenta **tanto si está escrita sola** como si aparece **dentro de una frase manuscrita en el papel** (por ejemplo `"Anular porque no imprimio"` o `"Para anular"`). Si el trazo intenta claramente escribir ANULADO/ANULAR aunque sea en letra fea o incompleta, marca `tiene_marca_anulado = true` (sigue siendo `false` si realmente NO existe ninguna palabra así en la foto). Si un formulario está cortado o partido en dos pedazos y la palabra `ANULADO`/`ANULAR` aparece en cualquiera de sus mitades o cruzando el corte entre ambas, marca `tiene_marca_anulado = true` para ese formulario. Si hay varios formularios independientes en la misma foto, evalua cada uno (o si la palabra cruza claramente el grupo de tiquetes). Transcribe primero la palabra encontrada en `texto_marca_anulado` (o `""` si no está) y pon `tiene_marca_anulado = true` SOLO si alguna de esas palabras es visible fisicamente dentro de la foto; si no esta escrita sobre el formulario en la foto, pon `tiene_marca_anulado = false` aunque el texto del mensaje de WhatsApp diga "anular" o "anulado".

Responde unicamente con el JSON solicitado."""

_PROMO_CODE_RE = re.compile(r"\b(?:QZO|4DM|AN[34])\b", flags=re.IGNORECASE)
_EXPLICIT_VALUE_ERROR_KEYS = (
    "error en el valor",
    "error en valor",
    "error valor",
    "err val",
    "valor equivoc",
    "valor incorrect",
    "mal valor",
)


def _norm_ascii_lower(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(ch) != "Mn"
    )


def _is_promocional_product_text(text: str) -> bool:
    norm = _norm_ascii_lower(text)
    if not norm or "en linea" in norm:
        return False
    return (
        any(k in norm for k in ("ano nuevo", "fin de ano", "quincenazo", "dominguero", "promocional"))
        or bool(_PROMO_CODE_RE.search(norm))
    )


def _has_explicit_value_error_text(text: str) -> bool:
    norm = _norm_ascii_lower(text)
    return bool(norm) and any(k in norm for k in _EXPLICIT_VALUE_ERROR_KEYS)


_SERIE_ALIASES = {
    "61M": "G1M",
    "GIM": "G1M",
    "6IM": "G1M",
    "61S": "G1S",
    "GIS": "G1S",
    "6IS": "G1S",
}


def prepare_image_jpeg_bytes(image_path: Path, max_side: int = 2048) -> bytes:
    """Corrige orientación EXIF y optimiza tamaño de la imagen para visión/OCR."""
    with Image.open(image_path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        w, h = img.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        return buf.getvalue()


def prepare_mark_check_jpeg_bytes(image_path: Path, max_side: int = 2048) -> bytes:
    """Genera variante con autocontraste y nitidez para resaltar trazos manuscritos finos sobre impresión."""
    with Image.open(image_path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        w, h = img.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        img = ImageOps.autocontrast(img, cutoff=1)
        img = ImageEnhance.Sharpness(img).enhance(1.5)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        return buf.getvalue()


def _encode_jpeg_bytes(img: Image.Image, max_side: int = 1400, quality: int = 90) -> bytes:
    copy = img.copy()
    copy.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copy.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _crop_ticket_region(base: Image.Image) -> Image.Image:
    """Recorta automáticamente el papel del tiquete eliminando escritorio/teclado cuando hay margen amplio."""
    w, h = base.size
    if w < 120 or h < 120:
        return base
    thumb = base.copy()
    thumb.thumbnail((240, 240))
    tw, th = thumb.size
    if tw < 20 or th < 20:
        return base
    px = thumb.load()
    if px is None:
        return base

    row_hits = [0] * th
    col_hits = [0] * tw
    for y in range(th):
        for x in range(tw):
            r, g, b = px[x, y]
            lum = (r * 299 + g * 587 + b * 114) // 1000
            if lum >= 135 and (max(r, g, b) - min(r, g, b)) <= 70:
                row_hits[y] += 1
                col_hits[x] += 1

    ys = [y for y, c in enumerate(row_hits) if c >= tw * 0.14]
    xs = [x for x, c in enumerate(col_hits) if c >= th * 0.14]
    if not ys or not xs:
        return base

    x0 = max(0, int((xs[0] / tw - 0.06) * w))
    x1 = min(w, int(((xs[-1] + 1) / tw + 0.06) * w))
    y0 = max(0, int((ys[0] / th - 0.06) * h))
    y1 = min(h, int(((ys[-1] + 1) / th + 0.06) * h))

    crop_w = x1 - x0
    crop_h = y1 - y0
    if crop_w < w * 0.25 or crop_h < h * 0.25:
        return base
    area_ratio = (crop_w * crop_h) / float(w * h)
    if area_ratio < 0.18 or area_ratio > 0.88:
        return base
    return base.crop((x0, y0, x1, y1))


def prepare_focused_ticket_jpeg_bytes(image_path: Path, max_side: int = 2048) -> bytes:
    """Recorta el tiquete (si hay fondo) y realza contraste/nitidez para descifrar letra manuscrita difícil."""
    with Image.open(image_path) as raw_img:
        base = ImageOps.exif_transpose(raw_img).convert("RGB")
        focused = _crop_ticket_region(base)
        focused = ImageEnhance.Contrast(ImageOps.autocontrast(focused, cutoff=1)).enhance(1.15)
        focused = ImageEnhance.Sharpness(focused).enhance(1.7)
        return _encode_jpeg_bytes(focused, max_side=max_side, quality=92)


def prepare_mark_check_views_jpeg_bytes(image_path: Path, max_side: int = 1400) -> list[bytes]:
    """Genera 3 vistas adaptativas recortadas al tiquete (normal, rotada 70° y filtro de tinta roja/fucsia o azul)."""
    with Image.open(image_path) as raw_img:
        base = ImageOps.exif_transpose(raw_img).convert("RGB")
        focused = _crop_ticket_region(base)

        normal = ImageEnhance.Sharpness(
            ImageEnhance.Contrast(ImageOps.autocontrast(focused, cutoff=1)).enhance(1.15)
        ).enhance(1.7)
        rot70 = ImageEnhance.Sharpness(
            ImageEnhance.Contrast(
                ImageOps.autocontrast(focused.rotate(-70, expand=True, fillcolor=(255, 255, 255)), cutoff=1)
            ).enhance(1.15)
        ).enhance(1.7)

        thumb = focused.copy()
        thumb.thumbnail((600, 600))
        tw, th = thumb.size
        px = thumb.load()
        red_ink_px = 0
        blue_ink_px = 0
        if px is not None:
            for y in range(int(th * 0.15), int(th * 0.85)):
                for x in range(int(tw * 0.15), int(tw * 0.85)):
                    r0, g0, b0 = px[x, y]
                    if (r0 - g0) > 22 and g0 < 165 and (g0 - b0) < 35:
                        red_ink_px += 1
                    if (b0 - r0) > 25 and r0 < 145:
                        blue_ink_px += 1

        r, g, b = focused.split()
        if red_ink_px >= 150 and red_ink_px >= blue_ink_px:
            g_dark = g.point(lambda v: 255 if v < 175 else 0)
            not_yellow = ImageChops.subtract(g, b).point(lambda v: 255 if v < 40 else 0)
            red_ink = ImageChops.subtract(r, g).point(lambda v: min(255, max(0, v - 16) * 10))
            red_diff = ImageChops.darker(ImageChops.darker(red_ink, g_dark), not_yellow).point(lambda v: 255 - v)
            ink_rot = red_diff.convert("RGB").rotate(-65, expand=True, fillcolor=(255, 255, 255))
        else:
            blue_diff = ImageChops.subtract(b, r).point(lambda v: max(0, 255 - max(0, v - 8) * 8))
            ink_rot = blue_diff.convert("RGB").rotate(-70, expand=True, fillcolor=(255, 255, 255))

        return [
            _encode_jpeg_bytes(normal, max_side=max_side),
            _encode_jpeg_bytes(rot70, max_side=max_side),
            _encode_jpeg_bytes(ink_rot, max_side=max_side),
        ]


def prepare_watermark_check_jpeg_bytes(image_path: Path, max_side: int = 1280) -> bytes:
    """Genera variante con saturación de color realzada para revelar marcas de agua Gane vs papel blanco liso."""
    with Image.open(image_path) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        w, h = img.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        img = ImageEnhance.Color(img).enhance(3.5)
        img = ImageEnhance.Contrast(img).enhance(1.25)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        return buf.getvalue()


def _extract_interaction_text(data: dict) -> str:
    """Extrae el texto JSON de respuesta del endpoint `v1beta/interactions`."""
    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
        return data["output_text"].strip()

    for container_key in ("outputs", "steps"):
        items = data.get(container_key)
        if not isinstance(items, list):
            continue
        texts: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text" and isinstance(item.get("text"), str):
                texts.append(item["text"])
            content = item.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                        texts.append(part["text"])
        if texts:
            return "".join(texts).strip()

    raise RuntimeError(f"Respuesta inesperada de Gemini Interactions API: {json.dumps(data)[:500]}")


_DUPLICATE_SERIES_PHRASES: tuple[str, ...] = (
    "serie duplicada",
    "misma serie",
    "serie repetida",
    "repetida la serie",
    "salio 2 veces",
    "salio dos veces",
    "imprimio 2 veces",
    "imprimio dos veces",
    "imprimio doble",
    "doble impresion",
    "salio doble",
)


def _strip_accents_lower(text: str) -> str:
    nfd = unicodedata.normalize("NFD", (text or "").lower())
    return " ".join("".join(ch for ch in nfd if unicodedata.category(ch) != "Mn").split())


def _has_suspicious_handwritten_trace(text: str) -> bool:
    """Retorna True si la transcripción describe una firma, rúbrica o trazo diagonal/vertical sospechoso."""
    low = _strip_accents_lower(text)
    if not low:
        return False
    return any(keyword in low for keyword in _SUSPICIOUS_MARK_TRACE_KEYWORDS)


def _has_duplicate_series_phrase(text: str) -> bool:
    """Detecta frases explícitas de serie duplicada / impresa dos veces."""
    low = _strip_accents_lower(text)
    if not low:
        return False
    return any(phrase in low for phrase in _DUPLICATE_SERIES_PHRASES)


def _normalize_item(
    raw: dict,
    *,
    es_anulacion: bool,
    explicacion: str,
    motor: str,
    message_text: str = "",
) -> ExtractedTicket:
    serie_raw = (raw.get("serie") or "").strip().upper().replace("-", "")
    serie = _SERIE_ALIASES.get(serie_raw, serie_raw)
    if serie not in VALID_SERIES:
        serie = None

    numero = normalize_numero(str(raw.get("numero") or "")) or None

    motivo_raw = (raw.get("motivo") or "").strip().upper()
    motivo = motivo_raw if motivo_raw in VALID_MOTIVOS else None

    nota_raw = (raw.get("nota") or "").strip()
    nota = next((n for n in VALID_NOTAS if n.lower() == nota_raw.lower()), None)

    valor_raw = raw.get("valor_foto")
    valor_foto = int(valor_raw) if isinstance(valor_raw, (int, float)) and valor_raw > 0 else None

    cedula = "".join(ch for ch in str(raw.get("cedula_foto") or "") if ch.isdigit()) or None
    loteria = str(raw.get("loteria_foto") or "").strip() or None
    punto_venta = str(raw.get("punto_venta_foto") or "").strip() or None
    obs = str(raw.get("observaciones") or "").strip()
    conf = float(raw.get("confianza") or 0.0)
    conf = max(0.0, min(1.0, conf))
    mark_text = str(raw.get("texto_marca_anulado") or "").strip()
    tiene_marca_anulado = bool(raw.get("tiene_marca_anulado", False)) or _is_positive_anulado_mark_evidence(mark_text)

    serie_impresa = bool(raw.get("serie_impresa_en_tiquete", False))
    if serie_impresa and (motivo == "NO IMPRESO" or (nota or "").lower() == "no imprimio la serie"):
        motivo = "MAL IMPRESO"
        context_low = f"{obs} {explicacion}".lower()
        if any(k in context_low for k in ("rollo", "termino de rollo", "acabo el rollo", "acabó el rollo")):
            nota = "Impresion incompleta (termino de rollo)"
        elif any(k in context_low for k in ("remont", "encima", "aplast")):
            nota = "Informacion remontada"
        else:
            nota = "Informacion incompleta"

    if nota in PRINT_DEFECT_NOTAS and motivo in {"PROMOCIONAL", "BIEN IMPRESO", None}:
        motivo = "MAL IMPRESO"

    raw_has_wm = raw.get("tiene_marca_agua_gane")
    tiene_marca_agua_gane = raw_has_wm if isinstance(raw_has_wm, bool) else None
    if serie_impresa:
        white_context = f"{obs} {explicacion}".lower()
        explicit_white_text = any(
            k in white_context
            for k in (
                "imprimio en blanco",
                "imprimió en blanco",
                "papel blanco",
                "rollo blanco",
                "papeleria blanca",
                "papelería blanca",
            )
        )
        if tiene_marca_agua_gane is False or explicit_white_text or nota == "Formulario impreso en papel blanco":
            motivo = "EN BLANCO"
            nota = "Formulario impreso en papel blanco"

    if motivo not in {"NO IMPRESO", "EN BLANCO"} and _has_duplicate_series_phrase(
        f"{obs} {explicacion} {message_text}"
    ):
        motivo = "MAL IMPRESO"
        nota = "Serie duplicada"

    promo_context = f"{loteria or ''} {obs} {message_text}"
    if motivo == "BIEN IMPRESO" and _is_promocional_product_text(promo_context):
        motivo = "PROMOCIONAL"

    if (
        motivo == "PROMOCIONAL"
        and nota == "Error en el valor del formulario"
        and not _has_explicit_value_error_text(f"{obs} {message_text}")
    ):
        nota = "Otros"

    return ExtractedTicket(
        es_anulacion=es_anulacion,
        tiene_marca_anulado=tiene_marca_anulado,
        serie=serie,
        numero=numero,
        motivo=motivo,
        nota=nota,
        observaciones=obs,
        valor_foto=valor_foto,
        cedula_foto=cedula,
        loteria_foto=loteria,
        punto_venta_foto=punto_venta,
        confianza=conf,
        explicacion=str(raw.get("explicacion") or explicacion or "").strip(),
        motor=motor,
    )


_SPLIT_NOTAS = {
    "Impresion incompleta (termino de rollo)",
    "Formulario cortado o danado",
}
_SPLIT_KEYWORDS = (
    "rollo",
    "cortad",
    "partid",
    "mitad",
    "pedaz",
    "fragment",
    "dos partes",
    "2 partes",
    "mismo formulario",
    "mismo tiquete",
    "misma colilla",
)


def _merge_split_ticket_fragments(
    items: list[ExtractedTicket],
    raw_items: list[dict],
    explicacion: str,
) -> list[ExtractedTicket]:
    """Fusiona dos mitades de un mismo tiquete cortado si el OCR/VLM las separó en 2 entradas."""
    if len(items) != 2 or len(raw_items) != 2:
        return items

    first_ok = bool(items[0].serie and items[0].numero)
    second_ok = bool(items[1].serie and items[1].numero)
    if first_ok and not items[1].serie:
        id_idx, frag_idx = 0, 1
    elif second_ok and not items[0].serie:
        id_idx, frag_idx = 1, 0
    else:
        return items

    identified = items[id_idx]
    fragment = items[frag_idx]
    raw_frag = raw_items[frag_idx]
    raw_serie_fragment = str(raw_frag.get("serie") or "").strip().upper().replace("-", "")

    # Si el segundo elemento trae un número propio distinto y no proviene de Frm:MYS, puede ser otro tiquete real.
    if fragment.numero and raw_serie_fragment != "MYS" and fragment.numero != identified.numero:
        return items

    if (
        identified.valor_foto is not None
        and fragment.valor_foto is not None
        and identified.valor_foto != fragment.valor_foto
    ):
        return items

    if identified.cedula_foto and fragment.cedula_foto:
        if (
            identified.cedula_foto not in fragment.cedula_foto
            and fragment.cedula_foto not in identified.cedula_foto
        ):
            return items

    combined_text = (
        f"{identified.observaciones} {fragment.observaciones} "
        f"{identified.explicacion} {fragment.explicacion} {explicacion}"
    ).lower()
    has_positive_signal = any(
        (
            raw_serie_fragment == "MYS",
            not identified.tiene_marca_anulado and fragment.tiene_marca_anulado,
            identified.valor_foto is None and fragment.valor_foto is not None,
            identified.loteria_foto is None and fragment.loteria_foto is not None,
            identified.nota in _SPLIT_NOTAS or fragment.nota in _SPLIT_NOTAS,
            any(kw in combined_text for kw in _SPLIT_KEYWORDS),
        )
    )
    if not has_positive_signal:
        return items

    merged = identified.model_copy(
        update={
            "tiene_marca_anulado": identified.tiene_marca_anulado or fragment.tiene_marca_anulado,
            "valor_foto": identified.valor_foto or fragment.valor_foto,
            "motivo": identified.motivo or fragment.motivo,
            "nota": identified.nota or fragment.nota,
            "observaciones": identified.observaciones or fragment.observaciones,
            "cedula_foto": identified.cedula_foto or fragment.cedula_foto,
            "loteria_foto": identified.loteria_foto or fragment.loteria_foto,
            "punto_venta_foto": identified.punto_venta_foto or fragment.punto_venta_foto,
        }
    )
    logger.info(
        "Fragmento complementario fusionado en formulario único %s%s (marca_anulado=%s, valor=%s).",
        merged.serie,
        merged.numero,
        merged.tiene_marca_anulado,
        merged.valor_foto,
    )
    return [merged]


def _deduplicate_same_series_items(items: list[ExtractedTicket]) -> list[ExtractedTicket]:
    """Fusiona copias repetidas con exactamente la misma `serie` y `numero` como un solo `MAL IMPRESO / Serie duplicada`."""
    if len(items) < 2:
        return items

    grouped: dict[tuple[str, str], list[ExtractedTicket]] = {}
    for item in items:
        if item.serie and item.numero:
            grouped.setdefault((item.serie, item.numero), []).append(item)

    if not any(len(group) > 1 for group in grouped.values()):
        return items

    result: list[ExtractedTicket] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in items:
        if not (item.serie and item.numero):
            result.append(item)
            continue
        key = (item.serie, item.numero)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        group = grouped[key]
        if len(group) == 1:
            result.append(item)
            continue

        first = group[0]
        obs = next((i.observaciones for i in group if i.observaciones), "") or "SERIE DUPLICADA"
        motivo_final = first.motivo if first.motivo == "EN BLANCO" else "MAL IMPRESO"
        nota_final = first.nota if first.motivo == "EN BLANCO" and first.nota else "Serie duplicada"
        merged = first.model_copy(
            update={
                "tiene_marca_anulado": any(i.tiene_marca_anulado for i in group),
                "valor_foto": next((i.valor_foto for i in group if i.valor_foto is not None), None),
                "cedula_foto": next((i.cedula_foto for i in group if i.cedula_foto), None),
                "loteria_foto": next((i.loteria_foto for i in group if i.loteria_foto), None),
                "punto_venta_foto": next((i.punto_venta_foto for i in group if i.punto_venta_foto), None),
                "confianza": max(i.confianza for i in group),
                "observaciones": obs,
                "motivo": motivo_final,
                "nota": nota_final,
            }
        )
        logger.info(
            "Copias con serie duplicada %s%s (%s veces) fusionadas en 1 registro [%s / %s].",
            merged.serie,
            merged.numero,
            len(group),
            merged.motivo,
            merged.nota,
        )
        result.append(merged)
    return result


def _normalize_batch(raw: dict, motor: str, message_text: str = "") -> ExtractedBatch:
    es_anulacion = bool(raw.get("es_anulacion", True))
    explicacion = str(raw.get("explicacion") or "").strip()
    raw_items = raw.get("formularios")

    # Compatibilidad si algún modelo devolviera formato plano
    if not isinstance(raw_items, list):
        if "serie" in raw or "numero" in raw:
            raw_items = [raw]
        else:
            raw_items = []

    dict_raw_items = [item for item in raw_items if isinstance(item, dict)]
    items = [
        _normalize_item(
            item,
            es_anulacion=es_anulacion,
            explicacion=explicacion,
            motor=motor,
            message_text=message_text,
        )
        for item in dict_raw_items
    ]
    items = _merge_split_ticket_fragments(items, dict_raw_items, explicacion)
    items = _deduplicate_same_series_items(items)
    return ExtractedBatch(
        es_anulacion=es_anulacion,
        explicacion=explicacion,
        formularios=items,
        motor=motor,
    )


def reset_gemini_model_cooldowns() -> None:
    """Limpia el enfriamiento temporal de modelos Gemini (útil en pruebas o al reiniciar)."""
    _MODEL_COOLDOWN_UNTIL.clear()


def _is_hard_quota_error(status_code: int, body_text: str) -> bool:
    """Detecta errores 429 de cuota diaria o sin acceso en Free Tier donde reintentar es inútil."""
    if status_code != 429:
        return False
    low = (body_text or "").lower()
    return any(
        marker in low
        for marker in (
            "limit: 0",
            "per day",
            "requests per day",
            "daily limit",
            "free_tier_requests",
        )
    )


def _extract_error_brief(resp_text: str, max_len: int = 140) -> str:
    """Extrae un resumen legible del error devuelto por Gemini API."""
    text = (resp_text or "").strip()
    if text:
        try:
            payload = json.loads(text)
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict) and isinstance(err.get("message"), str):
                    text = err["message"]
        except ValueError:
            pass
    collapsed = " ".join(text.split())
    return collapsed[:max_len]


def _retry_delay_seconds(resp: requests.Response, default: float = 1.5, cap: float = 5.0) -> float:
    """Calcula la pausa antes de reintentar respetando `Retry-After` cuando es válido."""
    headers = getattr(resp, "headers", None)
    if isinstance(headers, Mapping):
        raw = headers.get("Retry-After") or headers.get("retry-after")
        if isinstance(raw, (int, float, str)):
            try:
                seconds = float(raw)
                if seconds > 0:
                    return min(seconds, cap)
            except (TypeError, ValueError):
                pass
    return default


def _candidate_models(primary: str) -> list[str]:
    ordered: list[str] = []
    for m in (primary, *FALLBACK_GEMINI_MODELS):
        cleaned = (m or "").strip()
        if cleaned and cleaned not in ordered:
            ordered.append(cleaned)
    return ordered


def _ordered_models_with_cooldown(primary: str) -> list[str]:
    """Retorna modelos candidatos omitiendo los que están en cooldown (si quedan disponibles)."""
    candidates = _candidate_models(primary)
    now = time.monotonic()
    available = [m for m in candidates if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now]
    return available if available else candidates


_ANULADO_MARK_CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "manuscritos_visibles": {
            "type": "string",
            "description": (
                "Lista breve de TODOS los textos escritos a mano o sellos visibles sobre el papel "
                "(parte superior, centro, parte inferior y textos rayados encima del texto impreso)."
            ),
        },
        "texto_marca_anulado": {
            "type": "string",
            "description": (
                "Texto exacto de la palabra ANULADO, ANULADA, ANULADOS, ANULAR o ANULACION si aparece "
                "escrita a mano (incluyendo cursiva, trazo fino, diagonal, vertical o encima del texto impreso) "
                "o sellada sobre el papel. Cadena vacia si no existe."
            ),
        },
        "tiene_marca_anulado": {
            "type": "boolean",
            "description": (
                "true si aparece fisicamente en la foto la palabra ANULADO, ANULADA, ANULADOS, ANULAR o ANULACION "
                "en cualquier estilo o orientacion (cursiva, diagonal, vertical o encima de impresiones); false si no."
            ),
        },
    },
    "required": ["manuscritos_visibles", "texto_marca_anulado", "tiene_marca_anulado"],
}

_ANULADO_MARK_CHECK_PROMPT = """Se muestran 3 vistas del MISMO formulario (recortado al papel) para detectar palabras escritas a mano:
- Imagen 1: vista normal con contraste y nitidez realzados.
- Imagen 2: vista rotada 70 grados para enderezar palabras escritas en diagonal o casi verticales.
- Imagen 3: filtro de tinta de lapicero (azul o roja/fucsia) rotada que borra la impresion negra y la marca de agua y deja unicamente los trazos escritos a mano.

Inspecciona EXCLUSIVAMENTE estas 3 vistas (especialmente la Imagen 2 y la Imagen 3) buscando si sobre el formulario o papel fisico aparece escrita a mano (de cualquier forma: sola o dentro de una frase como "Anular porque no imprimio" o "Para anular", en letra imprenta o CURSIVA FEA/DEFORMADA, trazo fino o grueso, horizontal, vertical o diagonal, incluso escrita DIRECTAMENTE ENCIMA del texto impreso como F.V, F.S, Frm, ID.TRA, TER, loteria o columnas de apuestas) o sellada la palabra ANULADO, ANULADA, ANULADOS, ANULAR o ANULACION, aunque falten letras finales o esten deformadas por letra rapida (`Anul.`, `Anulad`, `Anulo`, `A` como triangulo/`4`, `n/u/l` en ondas pegadas, `d/o` abiertos).

ATENCION ESPECIAL: en colillas Gane/Servired/Multired, las asesoras frecuentemente escriben "Anulado" o "Anular" en cursiva muy rapida, ondulada y casi vertical o diagonal ascendente atravesando la tabla de apuestas (`Nro.Juego` / `Valor`) — que a primera vista puede parecer una firma, rubrica o trazo ondulado vertical con una `A` grande abajo y ondas `n-u-l-a-d-o` hacia arriba — mientras que el nombre y cedula del vendedor suelen ir horizontales en el borde superior o inferior. Antes de descartarlo como "firma", "rubrica" o "trazo ondulado", inspeccionalo letra por letra en la Imagen 2 (rotada 70 grados) y la Imagen 3 (filtro de tinta).

Revisa con especial atencion toda el area del papel (parte superior, parte media, parte inferior y copias repetidas), porque muchas veces escriben "Anulado" o "Anular" en cursiva rapida o letra fea atravesando lineas impresas con tinta azul, roja, fucsia o negra.
Primero transcribe en `manuscritos_visibles` todos los textos manuscritos o rayones con letras que observes sobre la colilla, luego llena `texto_marca_anulado` con la palabra encontrada (o "" si realmente no hay ninguna) y responde `tiene_marca_anulado`."""


def _generation_config_for_model(model: str) -> dict[str, str]:
    """Ajusta `thinking_level` al mínimo efectivo para ahorrar tokens en OCR/JSON."""
    low = (model or "").lower()
    if "lite" in low or "3.6-flash" in low:
        return {"thinking_level": "minimal"}
    return {"thinking_level": "low"}


def _verify_anulado_mark_with_gemini(
    image_path: Path,
    *,
    api_key: str,
    preferred_model: str,
) -> tuple[bool, str]:
    """Segunda verificación visual enfocada en trazos manuscritos finos o letra difícil cuando la pasada 1 no detecta marca."""
    ordered = _ordered_models_with_cooldown(preferred_model)
    non_lite = [m for m in ordered if "lite" not in m.lower()]
    lite = [m for m in ordered if "lite" in m.lower()]
    candidates = [*non_lite, *lite]
    if not candidates:
        return (False, "")

    b64_views = [base64.b64encode(v).decode("ascii") for v in prepare_mark_check_views_jpeg_bytes(image_path)]
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    tried_carbon = False

    for candidate_model in candidates:
        if candidate_model == HIGH_PRECISION_ESCALATION_MODEL:
            tried_carbon = True
        payload = {
            "model": candidate_model,
            "store": False,
            "system_instruction": _ANULADO_MARK_CHECK_PROMPT,
            "generation_config": _generation_config_for_model(candidate_model),
            "input": [
                {"type": "text", "text": "Inspecciona las 3 vistas adjuntas y responde en JSON."},
                *(
                    {"type": "image", "data": b64_img, "mime_type": "image/jpeg", "resolution": "high"}
                    for b64_img in b64_views
                ),
            ],
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": _ANULADO_MARK_CHECK_SCHEMA,
            },
        }
        for attempt in range(2):
            try:
                resp = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/interactions",
                    headers=headers,
                    json=payload,
                    timeout=20,
                )
            except requests.RequestException as exc:
                if attempt == 0:
                    time.sleep(1.0)
                    continue
                logger.debug("Segunda verificación de marca en %s omitida por red: %s", candidate_model, exc)
                break

            if resp.status_code == 200:
                try:
                    parsed = json.loads(_extract_interaction_text(resp.json()))
                except Exception as exc:
                    logger.debug("Respuesta no JSON en segunda verificación (%s): %s", candidate_model, exc)
                    return (False, "")
                if not isinstance(parsed, dict):
                    return (False, "")
                mark_text = str(parsed.get("texto_marca_anulado") or "").strip()
                handwritten = str(parsed.get("manuscritos_visibles") or "").strip()
                found = (
                    bool(parsed.get("tiene_marca_anulado", False))
                    or _is_positive_anulado_mark_evidence(mark_text)
                    or _is_positive_anulado_mark_evidence(handwritten)
                )
                if (
                    not found
                    and candidate_model != HIGH_PRECISION_ESCALATION_MODEL
                    and not tried_carbon
                    and _has_suspicious_handwritten_trace(handwritten)
                ):
                    tried_carbon = True
                    carbon_payload = dict(
                        payload,
                        model=HIGH_PRECISION_ESCALATION_MODEL,
                        generation_config=_generation_config_for_model(HIGH_PRECISION_ESCALATION_MODEL),
                    )
                    try:
                        carbon_resp = requests.post(
                            "https://generativelanguage.googleapis.com/v1beta/interactions",
                            headers=headers,
                            json=carbon_payload,
                            timeout=25,
                        )
                        if carbon_resp.status_code == 200:
                            carbon_parsed = json.loads(_extract_interaction_text(carbon_resp.json()))
                            if isinstance(carbon_parsed, dict):
                                c_mark_text = str(carbon_parsed.get("texto_marca_anulado") or "").strip()
                                c_handwritten = str(carbon_parsed.get("manuscritos_visibles") or "").strip()
                                c_found = (
                                    bool(carbon_parsed.get("tiene_marca_anulado", False))
                                    or _is_positive_anulado_mark_evidence(c_mark_text)
                                    or _is_positive_anulado_mark_evidence(c_handwritten)
                                )
                                if c_found:
                                    logger.info(
                                        "Escalamiento de segunda verificación a %s confirmó marca ANULADO/ANULAR (%s).",
                                        HIGH_PRECISION_ESCALATION_MODEL,
                                        (c_mark_text or c_handwritten)[:80] or "confirmado",
                                    )
                                    return (True, c_mark_text or c_handwritten)
                    except Exception as exc:
                        logger.debug(
                            "Escalamiento de segunda verificación a %s omitido: %s",
                            HIGH_PRECISION_ESCALATION_MODEL,
                            exc,
                        )
                evidence = mark_text or handwritten
                return (found, evidence)

            if resp.status_code in (401, 403):
                return (False, "")
            if resp.status_code == 429:
                cooldown = (
                    _DAILY_QUOTA_COOLDOWN_SECONDS
                    if _is_hard_quota_error(resp.status_code, resp.text)
                    else _RPM_QUOTA_COOLDOWN_SECONDS
                )
                _MODEL_COOLDOWN_UNTIL[candidate_model] = time.monotonic() + cooldown
                break
            if resp.status_code in _TRANSIENT_STATUS_CODES and attempt == 0:
                time.sleep(_retry_delay_seconds(resp, default=1.0, cap=2.5))
                continue
            if resp.status_code >= 500:
                _MODEL_COOLDOWN_UNTIL[candidate_model] = time.monotonic() + _RPM_QUOTA_COOLDOWN_SECONDS
            break

    return (False, "")


def _needs_strong_model_escalation(batch: ExtractedBatch) -> bool:
    """Retorna True si una lectura de modelo `lite` quedó incompleta o con baja confianza."""
    if not batch.es_anulacion:
        return False
    if not batch.formularios:
        return True
    for item in batch.formularios:
        if item.confianza < 0.75:
            return True
        if not item.serie or not item.numero or not item.motivo or not item.nota or item.valor_foto is None:
            return True
    return False


def _score_extracted_batch(batch: ExtractedBatch) -> tuple[int, int, float]:
    """Puntúa qué tan completa y confiable es una extracción para comparar lecturas entre modelos."""
    if not batch.formularios:
        return (0, 0, 0.0)
    complete_items = sum(
        1
        for item in batch.formularios
        if item.serie and item.numero and item.motivo and item.nota and item.valor_foto is not None
    )
    filled_fields = sum(
        sum(
            1
            for flag in (
                bool(item.serie),
                bool(item.numero),
                bool(item.motivo),
                bool(item.nota),
                item.valor_foto is not None,
                bool(item.observaciones),
                bool(item.tiene_marca_anulado),
            )
            if flag
        )
        for item in batch.formularios
    )
    avg_conf = sum(item.confianza for item in batch.formularios) / len(batch.formularios)
    return (complete_items, filled_fields, avg_conf)


def _escalate_batch_with_strong_model(
    image_path: Path,
    prompt: str,
    *,
    api_key: str,
    current_model: str,
    message_text: str,
    original_batch: ExtractedBatch,
    strong_candidates: list[str] | None = None,
) -> tuple[ExtractedBatch, str]:
    """Reintenta la lectura con foto enfocada usando un modelo superior cuando hubo dudas o campos faltantes."""
    candidates = (
        strong_candidates
        if strong_candidates is not None
        else [
            m
            for m in _ordered_models_with_cooldown(current_model)
            if m != current_model and "lite" not in m.lower()
        ]
    )
    if not candidates:
        return (original_batch, current_model)

    b64_focused = base64.b64encode(prepare_focused_ticket_jpeg_bytes(image_path)).decode("ascii")
    b64_watermark = base64.b64encode(prepare_watermark_check_jpeg_bytes(image_path)).decode("ascii")
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }

    dynamic_prompt = prompt.removeprefix(_GEMINI_PROMPT).lstrip() or prompt
    for strong_model in candidates:
        payload = {
            "model": strong_model,
            "store": False,
            "system_instruction": _GEMINI_PROMPT,
            "generation_config": _generation_config_for_model(strong_model),
            "input": [
                {"type": "text", "text": dynamic_prompt},
                {"type": "image", "data": b64_focused, "mime_type": "image/jpeg", "resolution": "high"},
                {"type": "image", "data": b64_watermark, "mime_type": "image/jpeg", "resolution": "low"},
            ],
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": _EXTRACTION_SCHEMA,
            },
        }
        try:
            resp = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/interactions",
                headers=headers,
                json=payload,
                timeout=30,
            )
        except requests.RequestException as exc:
            logger.debug("Escalamiento a modelo fuerte %s omitido por red: %s", strong_model, exc)
            continue

        if resp.status_code != 200:
            if resp.status_code in (401, 403):
                return (original_batch, current_model)
            continue

        try:
            parsed = json.loads(_extract_interaction_text(resp.json()))
            escalated = _normalize_batch(parsed, motor=f"gemini:{strong_model}", message_text=message_text)
        except Exception as exc:
            logger.debug("Error parseando respuesta de escalamiento (%s): %s", strong_model, exc)
            continue

        if _score_extracted_batch(escalated) > _score_extracted_batch(original_batch):
            if (
                len(original_batch.formularios) == 1
                and len(escalated.formularios) == 1
                and original_batch.formularios[0].tiene_marca_anulado
                and not escalated.formularios[0].tiene_marca_anulado
            ):
                updated_item = escalated.formularios[0].model_copy(update={"tiene_marca_anulado": True})
                escalated = escalated.model_copy(update={"formularios": [updated_item]})
            logger.info(
                "Escalamiento a modelo %s mejoró la lectura (%s -> %s).",
                strong_model,
                current_model,
                strong_model,
            )
            return (escalated, strong_model)
        return (original_batch, strong_model)

    return (original_batch, current_model)


def extract_batch_with_gemini(
    image_path: Path,
    message_text: str,
    api_key: str,
    model: str = "gemini-4-hydrogen",
    learning_context: str = "",
    verify_unmarked: bool = True,
) -> ExtractedBatch:
    """Usa Gemini API (capa gratuita) vía REST Interactions API con reintentos y modelos de respaldo."""
    jpeg_bytes = prepare_image_jpeg_bytes(image_path)
    b64_img = base64.b64encode(jpeg_bytes).decode("ascii")
    watermark_bytes = prepare_watermark_check_jpeg_bytes(image_path)
    b64_watermark = base64.b64encode(watermark_bytes).decode("ascii")

    dynamic_prompt = f"Texto del mensaje en WhatsApp:\n{message_text.strip() or '(sin texto adicional)'}"
    if learning_context and learning_context.strip():
        dynamic_prompt = (
            f"{dynamic_prompt}\n\nMemoria y reglas aprendidas de casos reales previos:\n{learning_context.strip()}"
        )
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }

    errors: list[str] = []
    for candidate_model in _ordered_models_with_cooldown(model):
        payload = {
            "model": candidate_model,
            "store": False,
            "system_instruction": _GEMINI_PROMPT,
            "generation_config": _generation_config_for_model(candidate_model),
            "input": [
                {"type": "text", "text": dynamic_prompt},
                {"type": "image", "data": b64_img, "mime_type": "image/jpeg", "resolution": "high"},
                {"type": "image", "data": b64_watermark, "mime_type": "image/jpeg", "resolution": "low"},
            ],
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": _EXTRACTION_SCHEMA,
            },
        }
        for attempt in range(2):
            try:
                resp = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/interactions",
                    headers=headers,
                    json=payload,
                    timeout=45,
                )
            except requests.RequestException as exc:
                if attempt == 0:
                    logger.warning("Error de red en %s (%s); reintentando...", candidate_model, exc)
                    time.sleep(1.5)
                    continue
                errors.append(f"{candidate_model} (red): {str(exc)[:140]}")
                logger.warning("Fallo de red en modelo %s (%s); probando siguiente modelo de respaldo.", candidate_model, exc)
                break

            if resp.status_code == 200:
                _MODEL_COOLDOWN_UNTIL.pop(candidate_model, None)
                raw_text = _extract_interaction_text(resp.json())
                parsed = json.loads(raw_text)
                batch = _normalize_batch(parsed, motor=f"gemini:{candidate_model}", message_text=message_text)
                effective_model = candidate_model
                if "lite" in candidate_model.lower() and _needs_strong_model_escalation(batch):
                    batch, effective_model = _escalate_batch_with_strong_model(
                        image_path,
                        dynamic_prompt,
                        api_key=api_key,
                        current_model=candidate_model,
                        message_text=message_text,
                        original_batch=batch,
                    )
                elif (
                    candidate_model != HIGH_PRECISION_ESCALATION_MODEL
                    and _needs_strong_model_escalation(batch)
                ):
                    batch, effective_model = _escalate_batch_with_strong_model(
                        image_path,
                        dynamic_prompt,
                        api_key=api_key,
                        current_model=candidate_model,
                        message_text=message_text,
                        original_batch=batch,
                        strong_candidates=[HIGH_PRECISION_ESCALATION_MODEL],
                    )
                if (
                    verify_unmarked
                    and batch.es_anulacion
                    and len(batch.formularios) == 1
                    and batch.formularios[0].serie
                    and batch.formularios[0].numero
                    and not batch.formularios[0].tiene_marca_anulado
                ):
                    confirmed, evidence = _verify_anulado_mark_with_gemini(
                        image_path,
                        api_key=api_key,
                        preferred_model=effective_model,
                    )
                    if confirmed:
                        logger.info(
                            "Segunda verificación visual confirmó marca ANULADO/ANULAR en %s%s (%s).",
                            batch.formularios[0].serie,
                            batch.formularios[0].numero,
                            evidence[:80] or "confirmado",
                        )
                        updated_item = batch.formularios[0].model_copy(update={"tiene_marca_anulado": True})
                        batch = batch.model_copy(update={"formularios": [updated_item]})
                return batch

            if resp.status_code in (401, 403):
                raise RuntimeError(f"API key de Gemini inválida o sin permiso ({resp.status_code}): {resp.text[:300]}")

            brief = _extract_error_brief(resp.text)
            if _is_hard_quota_error(resp.status_code, resp.text):
                _MODEL_COOLDOWN_UNTIL[candidate_model] = time.monotonic() + _DAILY_QUOTA_COOLDOWN_SECONDS
                errors.append(f"{candidate_model} ({resp.status_code}): {brief}")
                logger.warning(
                    "Cuota agotada/no disponible en %s (%s): %s; probando siguiente modelo de respaldo.",
                    candidate_model,
                    resp.status_code,
                    brief,
                )
                break

            if resp.status_code in _TRANSIENT_STATUS_CODES and attempt == 0:
                logger.warning("Respuesta transitoria %s en %s (%s); reintentando...", resp.status_code, candidate_model, brief)
                time.sleep(_retry_delay_seconds(resp))
                continue

            if resp.status_code == 429:
                _MODEL_COOLDOWN_UNTIL[candidate_model] = time.monotonic() + _RPM_QUOTA_COOLDOWN_SECONDS
            errors.append(f"{candidate_model} ({resp.status_code}): {brief}")
            logger.warning(
                "Fallo en modelo %s (%s): %s; probando siguiente modelo de respaldo.",
                candidate_model,
                resp.status_code,
                brief,
            )
            break

    if errors:
        raise RuntimeError(f"Error Gemini API en todos los modelos ({len(errors)}): {' | '.join(errors)}")
    raise RuntimeError("No se pudo contactar Gemini API.")


def extract_with_gemini(
    image_path: Path,
    message_text: str,
    api_key: str,
    model: str = "gemini-4-hydrogen",
    learning_context: str = "",
    verify_unmarked: bool = True,
) -> ExtractedTicket:
    """Compatibilidad: retorna el primer formulario extraído por Gemini."""
    batch = extract_batch_with_gemini(
        image_path,
        message_text,
        api_key=api_key,
        model=model,
        learning_context=learning_context,
        verify_unmarked=verify_unmarked,
    )
    if not batch.es_anulacion:
        return ExtractedTicket(es_anulacion=False, explicacion=batch.explicacion, motor=batch.motor)
    if batch.formularios:
        return batch.formularios[0]
    return ExtractedTicket(es_anulacion=True, explicacion=batch.explicacion, motor=batch.motor)


_VALID_ZOOM_FOCUS = {"series", "anulado_mark", "price", "motivo"}


def _crop_vertical_band(img: Image.Image, y0_frac: float, y1_frac: float) -> Image.Image:
    w, h = img.size
    y0 = max(0, min(h - 1, int(round(h * y0_frac))))
    y1 = max(y0 + 1, min(h, int(round(h * y1_frac))))
    return img.crop((0, y0, w, y1))


def prepare_zoom_crops_jpeg_bytes(image_path: Path, focus: str, max_side: int = 1600) -> list[bytes]:
    """Genera 3 recortes con zoom y nitidez reforzada según el motivo de fallo antes de rechazar."""
    if focus not in _VALID_ZOOM_FOCUS:
        raise ValueError(f"Focus de zoom inválido: {focus!r}")

    with Image.open(image_path) as raw_img:
        base = ImageOps.exif_transpose(raw_img).convert("RGB")
        focused = _crop_ticket_region(base)
        sharp = ImageEnhance.Sharpness(
            ImageEnhance.Contrast(ImageOps.autocontrast(focused, cutoff=1)).enhance(1.22)
        ).enhance(2.1)

        if focus == "series":
            top_band = _crop_vertical_band(sharp, 0.0, 0.55)
            bottom_band = _crop_vertical_band(sharp, 0.40, 1.0)
            return [
                _encode_jpeg_bytes(top_band, max_side=max_side, quality=92),
                _encode_jpeg_bytes(bottom_band, max_side=max_side, quality=92),
                _encode_jpeg_bytes(sharp, max_side=max_side, quality=92),
            ]

        if focus == "anulado_mark":
            top_band = _crop_vertical_band(sharp, 0.0, 0.55)
            bottom_rot70 = _crop_vertical_band(sharp, 0.40, 1.0).rotate(
                -70, expand=True, fillcolor=(255, 255, 255)
            )
            ink_view = prepare_mark_check_views_jpeg_bytes(image_path, max_side=max_side)[2]
            return [
                _encode_jpeg_bytes(top_band, max_side=max_side, quality=92),
                _encode_jpeg_bytes(bottom_rot70, max_side=max_side, quality=92),
                ink_view,
            ]

        if focus == "price":
            bottom_band = _crop_vertical_band(sharp, 0.55, 1.0)
            top_band = _crop_vertical_band(sharp, 0.0, 0.45)
            return [
                _encode_jpeg_bytes(bottom_band, max_side=max_side, quality=92),
                _encode_jpeg_bytes(top_band, max_side=max_side, quality=92),
                _encode_jpeg_bytes(sharp, max_side=max_side, quality=92),
            ]

        # focus == "motivo"
        top_band = _crop_vertical_band(sharp, 0.0, 0.55)
        bottom_band = _crop_vertical_band(sharp, 0.40, 1.0)
        watermark = prepare_watermark_check_jpeg_bytes(image_path)
        return [
            _encode_jpeg_bytes(top_band, max_side=max_side, quality=92),
            _encode_jpeg_bytes(bottom_band, max_side=max_side, quality=92),
            watermark,
        ]


def _build_zoom_retry_prompt(
    *,
    focus: str,
    previous_ticket: ExtractedTicket,
    message_text: str,
    zona: str,
    failure_reason: str,
    learning_context: str,
) -> tuple[str, dict]:
    msg_part = message_text.strip() or "(sin texto adicional)"
    prev_serie = (previous_ticket.serie or "").strip().upper()
    prev_numero = normalize_numero(previous_ticket.numero or "")
    prev_full = f"{prev_serie}{prev_numero}".strip() or "(ilegible)"

    if focus == "anulado_mark":
        prompt = (
            "REINTENTO CON ZOOM PARA DETECTAR MARCA MANUSCRITA 'ANULADO' / 'ANULAR'.\n"
            "Se muestran 3 vistas con zoom del MISMO formulario recortado al papel:\n"
            "- Imagen 1: zoom de la mitad superior (0%-55%) en alta nitidez.\n"
            "- Imagen 2: zoom de la mitad inferior (40%-100%) rotada 70 grados en alta nitidez.\n"
            "- Imagen 3: filtro de tinta de lapicero (azul o roja/fucsia) rotada.\n\n"
            "Busca EXCLUSIVAMENTE si sobre el papel fisico aparece escrita a mano (imprenta o cursiva fea/deformada, "
            "horizontal, vertical o diagonal, incluso atravesando Nro.Juego/Valor/F.V/F.S/Frm/ID.TRA/TER o dentro de una "
            "frase como 'Para anular' / 'Anular porque...') o sellada la palabra ANULADO, ANULADA, ANULADOS, ANULAR o "
            "ANULACION o sus abreviaciones manuscritas (`Anul.`, `Anulad`, `Anulo`, `Nulado`).\n"
            "ATENCION: antes de descartar un trazo vertical/diagonal ondulado sobre la tabla de apuestas como 'firma' o "
            "'rubrica', inspeccionalo letra por letra en la Imagen 2 (rotada 70°) y la Imagen 3 (filtro de tinta).\n"
            "Primero transcribe en `manuscritos_visibles` los textos manuscritos o trazos con letras visibles; luego "
            "llena `texto_marca_anulado` (o '' si no existe) y `tiene_marca_anulado`."
        )
        return (prompt, _ANULADO_MARK_CHECK_SCHEMA)

    if focus == "series":
        zona_hint = (
            "39628 (SERVIRED -> prefijos validos: G1S, 100, 200)"
            if zona == "39628"
            else (
                "39627 (MULTIRED -> prefijos validos: G1M, 100, 200)"
                if zona == "39627"
                else "G1S, G1M, 100 o 200"
            )
        )
        prompt = (
            f"{_GEMINI_PROMPT}\n\n"
            "=== REINTENTO CON ZOOM DE SERIE Y NUMERO ===\n"
            f"La lectura previa '{prev_full}' NO fue encontrada en Oracle o no coincide con la zona {zona_hint}.\n"
            "Se muestran 3 vistas con zoom en alta nitidez:\n"
            "- Imagen 1: zoom franja superior (0%-55%) donde suelen ir `ID:`, `Id:`, `SER:`, `V:` o series escritas arriba.\n"
            "- Imagen 2: zoom franja media-inferior (40%-100%) para tiquetes partidos, copias repetidas o `S-G1M-...` / `S-G1S-...`.\n"
            "- Imagen 3: tiquete completo recortado y realzado.\n"
            "REVISA DIGITO POR DIGITO los 10 digitos despues del prefijo (NUNCA uses `Frm:MYS...`). "
            "Comprueba confusiones frecuentes: `0/8/6`, `1/7`, `3/8`, `5/6`, `2/7`, `4/9`, `G1S vs G1M`.\n"
            f"Texto del mensaje en WhatsApp:\n{msg_part}"
        )
    elif focus == "price":
        prev_val = f"${previous_ticket.valor_foto:,}".replace(",", ".") if previous_ticket.valor_foto else "(sin leer)"
        prompt = (
            f"{_GEMINI_PROMPT}\n\n"
            "=== REINTENTO CON ZOOM DE PRECIO TOTAL ===\n"
            f"El valor leido previamente ({prev_val}) no coincide con el registro del formulario.\n"
            "Se muestran 3 vistas con zoom en alta nitidez:\n"
            "- Imagen 1: zoom franja inferior (55%-100%) donde SIEMPRE aparece `Total$` / `Tot$`.\n"
            "- Imagen 2: zoom franja superior (0%-45%) por si el valor fue anotado a mano arriba.\n"
            "- Imagen 3: tiquete completo recortado y realzado.\n"
            "Lee EXCLUSIVAMENTE el valor TOTAL del formulario (`Total$`, `Total:`, `Tot$`, `TOTAL`), "
            "NUNCA una apuesta individual, NUNCA el `Sub$` ni el `Iva$`.\n"
            f"Texto del mensaje en WhatsApp:\n{msg_part}"
        )
    else:  # focus == "motivo"
        reason_hint = (failure_reason or "").strip() or "No se pudo validar el motivo/causal."
        prompt = (
            f"{_GEMINI_PROMPT}\n\n"
            "=== REINTENTO CON ZOOM DE MOTIVO Y DEFECTO DE IMPRESION ===\n"
            f"La validacion previa fallo por: {reason_hint}\n"
            "Se muestran 3 vistas:\n"
            "- Imagen 1: zoom mitad superior (0%-55%) en alta nitidez.\n"
            "- Imagen 2: zoom mitad inferior (40%-100%) en alta nitidez.\n"
            "- Imagen 3: vista de saturacion realzada para confirmar marca de agua 'Gane' / franja 'Loteria del Valle'.\n"
            "Verifica con cuidado si el formulario realmente esta `BIEN IMPRESO` o si tiene algun defecto de impresion "
            "(`MAL IMPRESO`: informacion incompleta, falta cedula `V:`, encabezado cortado, lineas remontadas, termino de rollo, "
            "serie duplicada) o si fue impreso en papel blanco sin marca de agua Gane (`EN BLANCO`).\n"
            f"Texto del mensaje en WhatsApp:\n{msg_part}"
        )

    if learning_context and learning_context.strip():
        prompt = f"{prompt}\n\nMemoria y reglas aprendidas de casos reales previos:\n{learning_context.strip()}"
    return (prompt, _EXTRACTION_SCHEMA)


def retry_ticket_with_zoom(
    image_path: Path,
    message_text: str,
    *,
    focus: str,
    previous_ticket: ExtractedTicket,
    api_key: str,
    model: str = "gemini-4-hydrogen",
    zona: str = "",
    failure_reason: str = "",
    learning_context: str = "",
) -> ExtractedTicket | None:
    """Ejecuta un reintento quirúrgico con 3 recortes con zoom antes de rechazar un formulario."""
    if focus not in _VALID_ZOOM_FOCUS or not api_key:
        return None

    try:
        views = prepare_zoom_crops_jpeg_bytes(image_path, focus)
    except Exception as exc:
        logger.debug("No se pudieron generar recortes de zoom (%s): %s", focus, exc)
        return None

    ordered = _ordered_models_with_cooldown(model)
    candidates: list[str] = []
    if model == HIGH_PRECISION_ESCALATION_MODEL:
        candidates.append(HIGH_PRECISION_ESCALATION_MODEL)
    for m in [*[x for x in ordered if "lite" not in x.lower()], *[x for x in ordered if "lite" in x.lower()]]:
        if m not in candidates:
            candidates.append(m)
    if not candidates:
        return None

    prompt, schema = _build_zoom_retry_prompt(
        focus=focus,
        previous_ticket=previous_ticket,
        message_text=message_text,
        zona=zona,
        failure_reason=failure_reason,
        learning_context=learning_context,
    )
    if focus == "anulado_mark":
        sys_instruction = prompt
        user_text = "Inspecciona las 3 vistas con zoom adjuntas y responde en JSON."
    else:
        sys_instruction = _GEMINI_PROMPT
        user_text = prompt.removeprefix(_GEMINI_PROMPT).lstrip() or prompt
    image_parts = [
        {
            "type": "image",
            "data": base64.b64encode(raw).decode("ascii"),
            "mime_type": "image/jpeg",
            "resolution": "low" if (focus == "motivo" and idx == 2) else "high",
        }
        for idx, raw in enumerate(views)
    ]
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }

    prev_serie = (previous_ticket.serie or "").strip().upper()
    prev_numero = normalize_numero(previous_ticket.numero or "")

    for candidate_model in candidates:
        payload = {
            "model": candidate_model,
            "store": False,
            "system_instruction": sys_instruction,
            "generation_config": _generation_config_for_model(candidate_model),
            "input": [{"type": "text", "text": user_text}, *image_parts],
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": schema,
            },
        }
        try:
            resp = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/interactions",
                headers=headers,
                json=payload,
                timeout=35,
            )
        except requests.RequestException as exc:
            logger.debug("Reintento zoom (%s) en %s omitido por red: %s", focus, candidate_model, exc)
            continue

        if resp.status_code in (401, 403):
            return None
        if resp.status_code == 429:
            cooldown = (
                _DAILY_QUOTA_COOLDOWN_SECONDS
                if _is_hard_quota_error(resp.status_code, resp.text)
                else _RPM_QUOTA_COOLDOWN_SECONDS
            )
            _MODEL_COOLDOWN_UNTIL[candidate_model] = time.monotonic() + cooldown
            continue
        if resp.status_code != 200:
            if resp.status_code >= 500:
                _MODEL_COOLDOWN_UNTIL[candidate_model] = time.monotonic() + _RPM_QUOTA_COOLDOWN_SECONDS
            continue

        try:
            parsed = json.loads(_extract_interaction_text(resp.json()))
        except Exception as exc:
            logger.debug("Respuesta no JSON en reintento zoom (%s, %s): %s", focus, candidate_model, exc)
            continue
        if not isinstance(parsed, dict):
            continue

        zoom_motor = f"{previous_ticket.motor}+zoom:{candidate_model}" if previous_ticket.motor else f"zoom:{candidate_model}"

        if focus == "anulado_mark":
            mark_text = str(parsed.get("texto_marca_anulado") or "").strip()
            handwritten = str(parsed.get("manuscritos_visibles") or "").strip()
            found = (
                bool(parsed.get("tiene_marca_anulado", False))
                or _is_positive_anulado_mark_evidence(mark_text)
                or _is_positive_anulado_mark_evidence(handwritten)
            )
            if found:
                logger.info(
                    "Reintento con zoom (anulado_mark) confirmó marca en %s (%s).",
                    candidate_model,
                    (mark_text or handwritten)[:80] or "confirmado",
                )
                return previous_ticket.model_copy(
                    update={"tiene_marca_anulado": True, "motor": zoom_motor}
                )
            return None

        batch = _normalize_batch(parsed, motor=zoom_motor, message_text=message_text)
        if not batch.formularios:
            return None
        new_item = batch.formularios[0]

        if focus == "series":
            new_serie = (new_item.serie or "").strip().upper()
            new_numero = normalize_numero(new_item.numero or "")
            if new_serie in VALID_SERIES and new_numero and (new_serie != prev_serie or new_numero != prev_numero):
                updates: dict[str, object] = {
                    "serie": new_serie,
                    "numero": new_numero,
                    "motor": zoom_motor,
                }
                if previous_ticket.tiene_marca_anulado and not new_item.tiene_marca_anulado:
                    updates["tiene_marca_anulado"] = True
                merged_item = new_item.model_copy(update=updates)
                logger.info(
                    "Reintento con zoom (series) corrigió %s%s -> %s%s (%s).",
                    prev_serie,
                    prev_numero,
                    new_serie,
                    new_numero,
                    candidate_model,
                )
                return merged_item
            return None

        if focus == "price":
            if new_item.valor_foto is not None and new_item.valor_foto > 0 and new_item.valor_foto != previous_ticket.valor_foto:
                updates = {
                    "valor_foto": new_item.valor_foto,
                    "motor": zoom_motor,
                    "confianza": max(previous_ticket.confianza, new_item.confianza),
                }
                logger.info(
                    "Reintento con zoom (price) corrigió precio %s -> %s (%s).",
                    previous_ticket.valor_foto,
                    new_item.valor_foto,
                    candidate_model,
                )
                return previous_ticket.model_copy(update=updates)
            return None

        # focus == "motivo"
        motivo_changed = (new_item.motivo or "") != (previous_ticket.motivo or "")
        nota_changed = (new_item.nota or "") != (previous_ticket.nota or "")
        conf_improved = new_item.confianza > previous_ticket.confianza
        if motivo_changed or nota_changed or conf_improved:
            updates = {
                "motivo": new_item.motivo or previous_ticket.motivo,
                "nota": new_item.nota or previous_ticket.nota,
                "observaciones": new_item.observaciones or previous_ticket.observaciones,
                "confianza": max(previous_ticket.confianza, new_item.confianza),
                "motor": zoom_motor,
            }
            if previous_ticket.tiene_marca_anulado and not new_item.tiene_marca_anulado:
                updates["tiene_marca_anulado"] = True
            logger.info(
                "Reintento con zoom (motivo) actualizó %s/%s -> %s/%s (%s).",
                previous_ticket.motivo,
                previous_ticket.nota,
                updates["motivo"],
                updates["nota"],
                candidate_model,
            )
            return previous_ticket.model_copy(update=updates)
        return None

    return None


def infer_motivo_nota_from_text(combined_text: str) -> tuple[str | None, str | None]:
    """Heurística para inferir `motivo` y `nota` a partir del texto del mensaje/OCR."""
    low = combined_text.lower()
    if any(k in low for k in ("no imprim", "sin imprimir")):
        return ("NO IMPRESO", "No imprimio la serie")
    if any(
        k in low
        for k in (
            "error rollo",
            "error de rollo",
            "rollo blanco",
            "rollo equivocado",
            "papeleria blanca",
            "papelería blanca",
            "papel blanco",
            "blanco",
        )
    ):
        return ("EN BLANCO", "Formulario impreso en papel blanco")
    if any(k in low for k in ("rollo", "termino el rollo", "acabó el rollo", "acabo el rollo", "incompleta")):
        return ("MAL IMPRESO", "Impresion incompleta (termino de rollo)")
    if any(k in low for k in ("remont", "encima", "mal el paso", "paso mal", "se monto")):
        return ("MAL IMPRESO", "Informacion remontada")
    if any(k in low for k in ("cortad", "dañad", "danad", "roto")):
        return ("MAL IMPRESO", "Formulario cortado o danado")
    if _has_duplicate_series_phrase(combined_text):
        return ("MAL IMPRESO", "Serie duplicada")
    if any(
        k in low
        for k in ("sin la cedula", "sin cedula", "sin la cédula", "sin cédula", "falta inform", "le falta")
    ):
        return ("MAL IMPRESO", "Informacion incompleta")
    if _is_promocional_product_text(low):
        if any(k in low for k in ("loteria", "lotería", "equivoc")):
            return ("PROMOCIONAL", "Error en la loteria")
        if _has_explicit_value_error_text(low):
            return ("PROMOCIONAL", "Error en el valor del formulario")
        return ("PROMOCIONAL", "Otros")
    if any(k in low for k in ("loteria", "lotería", "equivoc")):
        return ("BIEN IMPRESO", "Error en la loteria")
    if "valor" in low:
        return ("BIEN IMPRESO", "Error en el valor del formulario")
    if "mal impreso" in low:
        return ("MAL IMPRESO", "Informacion incompleta")
    if "bien impreso" in low:
        return ("BIEN IMPRESO", "Otros")
    return (None, None)


def extract_with_local_ocr(image_path: Path, message_text: str) -> ExtractedTicket:
    """Respaldo local con `rapidocr_onnxruntime` (si está instalado) + expresiones regulares."""
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "No hay GEMINI_API_KEY configurada en .env y no está instalado 'rapidocr-onnxruntime'. "
            "Configure una GEMINI_API_KEY gratuita o ejecute: pip install rapidocr-onnxruntime"
        ) from exc

    ocr = RapidOCR()
    jpeg_bytes = prepare_image_jpeg_bytes(image_path)
    result, _ = ocr(jpeg_bytes)
    lines = [item[1] for item in (result or []) if len(item) >= 2]
    ocr_text = "\n".join(lines)
    combined = f"{message_text}\n{ocr_text}"

    serie = None
    numero = None
    match = re.search(r"(G1S|G1M|100|200)\s*-?\s*([0-9]{5,10})", combined.upper())
    if match:
        serie = match.group(1)
        numero = normalize_numero(match.group(2))

    motivo, nota = infer_motivo_nota_from_text(combined)
    valor_match = re.search(r"\$\s*([0-9.,]{3,9})", combined)
    valor_digits = "".join(ch for ch in valor_match.group(1) if ch.isdigit()) if valor_match else ""
    valor_foto = int(valor_digits) if valor_digits else None
    pv_match = re.search(r"\b(?:PUNTO|PTO|PDV)\s*#?\s*\d{1,3}\b", combined.upper())
    punto_venta_foto = pv_match.group(0) if pv_match else None
    tiene_marca_anulado = has_anulado_mark_text(ocr_text)
    conf = 0.8 if (serie and numero and motivo and nota) else 0.4

    return ExtractedTicket(
        es_anulacion=True,
        tiene_marca_anulado=tiene_marca_anulado,
        serie=serie,
        numero=numero,
        motivo=motivo,
        nota=nota,
        observaciones=(message_text or "").strip().upper()[:180],
        valor_foto=valor_foto,
        punto_venta_foto=punto_venta_foto,
        confianza=conf,
        explicacion=f"OCR local detectó: {' | '.join(lines[:4])}",
        motor="rapidocr",
    )


def extract_tickets_batch(
    image_path: Path,
    message_text: str,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-4-hydrogen",
    learning_context: str = "",
    verify_unmarked: bool = True,
) -> ExtractedBatch:
    """Extrae 1 o varios formularios usando Gemini (principal) o OCR local (respaldo)."""
    if gemini_api_key:
        try:
            return extract_batch_with_gemini(
                image_path,
                message_text,
                api_key=gemini_api_key,
                model=gemini_model,
                learning_context=learning_context,
                verify_unmarked=verify_unmarked,
            )
        except Exception as exc:
            logger.warning("Fallo lectura con Gemini (%s); intentando OCR local.", exc)
            try:
                single = extract_with_local_ocr(image_path, message_text)
                return ExtractedBatch(es_anulacion=True, explicacion=single.explicacion, formularios=[single], motor=single.motor)
            except Exception:
                raise exc

    single = extract_with_local_ocr(image_path, message_text)
    return ExtractedBatch(es_anulacion=True, explicacion=single.explicacion, formularios=[single], motor=single.motor)


def extract_ticket_info(
    image_path: Path,
    message_text: str,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-4-hydrogen",
    learning_context: str = "",
    verify_unmarked: bool = True,
) -> ExtractedTicket:
    """Compatibilidad: retorna un único `ExtractedTicket`."""
    batch = extract_tickets_batch(
        image_path,
        message_text,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        learning_context=learning_context,
        verify_unmarked=verify_unmarked,
    )
    if not batch.es_anulacion:
        return ExtractedTicket(es_anulacion=False, explicacion=batch.explicacion, motor=batch.motor)
    if batch.formularios:
        return batch.formularios[0]
    return ExtractedTicket(es_anulacion=True, explicacion=batch.explicacion, motor=batch.motor)

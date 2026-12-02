"""Catálogo oficial de Puntos de Venta (PDV) y normalización para Observaciones."""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

_FILLER_WORDS = frozenset(
    {
        "DE",
        "DEL",
        "LA",
        "EL",
        "LOS",
        "LAS",
        "PUNTO",
        "PTO",
        "PDV",
        "TIENDA",
        "MOVIL",
        "TAT",
        "CORRESPONSAL",
        "PC",
        "CC",
        "BARRIO",
        "VEREDA",
        "VDA",
        "VIA",
        "NUEVO",
        "NUEVA",
        "PRINCIPAL",
        "PPAL",
    }
)


def _norm(text: str) -> str:
    """Normaliza un texto quitando tildes, separadores y espacios duplicados."""
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[_\-.,#]+", " ", stripped.upper())
    return " ".join(cleaned.split())


def _extract_numbers(norm_text: str) -> set[str]:
    """Extrae números presentes (incluidos sufijos tipo P27 o PTO27) sin ceros a la izquierda."""
    nums: set[str] = set()
    for token in re.findall(r"(?:PTO|PUNTO|PDV|P)?(\d+)", norm_text):
        stripped = token.lstrip("0") or "0"
        nums.add(stripped)
    return nums


def _core_tokens(norm_text: str) -> list[str]:
    return [tok for tok in norm_text.split() if tok and tok not in _FILLER_WORDS]


@dataclass(frozen=True)
class PuntoVenta:
    """Registro oficial de un punto de venta del catálogo."""

    zona: str
    codigo_pdv: str
    nombre_pdv: str
    subzona: str = ""
    direccion: str = ""


class PuntosVentaCatalog:
    """Catálogo en memoria de puntos de venta por empresa/zona (`39627` / `39628`)."""

    def __init__(self, items: list[PuntoVenta]) -> None:
        self.items = list(items)

    @classmethod
    def from_csv(cls, csv_path: Path) -> "PuntosVentaCatalog":
        """Carga `puntos_venta.csv` aceptando CSV/TSV de 3 o 5 columnas, con o sin encabezado."""
        if not csv_path.exists():
            return cls([])

        raw_lines = csv_path.read_text(encoding="utf-8-sig").splitlines()
        non_empty = [ln for ln in raw_lines if ln.strip()]
        if not non_empty:
            return cls([])

        delimiter = "\t" if "\t" in non_empty[0] and "," not in non_empty[0] else ","
        rows = list(csv.reader(non_empty, delimiter=delimiter))
        if not rows:
            return cls([])

        header_norm = [col.strip().lower() for col in rows[0]]
        has_header = any(col in header_norm for col in ("zona", "codigo_pdv", "nombre_pdv"))
        data_rows = rows[1:] if has_header else rows

        items: list[PuntoVenta] = []
        for cols in data_rows:
            cols = [c.strip() for c in cols]
            if not cols or not any(cols):
                continue

            if has_header:
                row_map = {header_norm[i]: (cols[i] if i < len(cols) else "") for i in range(len(header_norm))}
                zona = row_map.get("zona", "")
                subzona = row_map.get("subzona", "")
                codigo = row_map.get("codigo_pdv", "")
                nombre = " ".join((row_map.get("nombre_pdv") or "").split())
                direccion = " ".join((row_map.get("direccion") or "").split())
            elif len(cols) >= 5:
                zona, subzona, codigo = cols[0], cols[1], cols[2]
                nombre = " ".join(cols[3].split())
                direccion = " ".join(cols[4].split())
            elif len(cols) >= 3:
                zona, codigo = cols[0], cols[1]
                nombre = " ".join(cols[2].split())
                subzona = ""
                direccion = ""
            else:
                continue

            if nombre:
                items.append(
                    PuntoVenta(
                        zona=zona,
                        codigo_pdv=codigo,
                        nombre_pdv=nombre,
                        subzona=subzona,
                        direccion=direccion,
                    )
                )
        return cls(items)

    def get_by_codigo(self, codigo_pdv: str | None, zona: str | None = None) -> PuntoVenta | None:
        """Busca un punto de venta exacto por su código numérico (ej. `UBCNEG_TRTRIO_CODIGO`)."""
        digits = "".join(ch for ch in (codigo_pdv or "") if ch.isdigit())
        if not digits or not self.items:
            return None
        zona_filter = (zona or "").strip()
        for pv in self.items:
            if pv.codigo_pdv == digits and (not zona_filter or pv.zona == zona_filter):
                return pv
        return None

    def match(self, raw_text: str | None, zona: str | None = None) -> PuntoVenta | None:
        """Busca el punto de venta oficial más cercano dentro de la zona indicada."""
        q_norm = _norm(raw_text or "")
        if not q_norm or not self.items:
            return None

        zona_filter = (zona or "").strip()
        candidates = [pv for pv in self.items if not zona_filter or pv.zona == zona_filter]
        if not candidates:
            return None

        # 1. Coincidencia exacta por nombre normalizado
        for pv in candidates:
            if _norm(pv.nombre_pdv) == q_norm:
                return pv

        # 2. Coincidencia exacta por código PDV (4 a 6 dígitos)
        q_digits = re.fullmatch(r"(?:PDV|PTO|PUNTO|COD|CODIGO)?\s*(\d{4,6})", q_norm)
        if q_digits:
            code = q_digits.group(1)
            code_hits = [pv for pv in candidates if pv.codigo_pdv == code]
            if len(code_hits) == 1:
                return code_hits[0]

        # 3. Alias corto de número de punto ("pto27", "P27", "Punto 15", "P08")
        alias_match = re.fullmatch(r"(?:P|PTO|PUNTO|PDV)\s*0*(\d{1,3})", q_norm)
        if alias_match:
            num = alias_match.group(1)
            pat_p = re.compile(rf"\bP0*{re.escape(num)}\b")
            pat_punto = re.compile(rf"\bPUNTO\s+0*{re.escape(num)}\b")
            alias_hits = [
                pv for pv in candidates if pat_p.search(_norm(pv.nombre_pdv)) or pat_punto.search(_norm(pv.nombre_pdv))
            ]
            if len(alias_hits) == 1:
                return alias_hits[0]
            if len(alias_hits) > 1:
                exact_short = [pv for pv in alias_hits if _norm(pv.nombre_pdv) in {f"PUNTO {num}", f"P{num}"}]
                if len(exact_short) == 1:
                    return exact_short[0]
            return None

        # 4. Coincidencia por tokens núcleo + SequenceMatcher con guarda numérica estricta
        q_nums = _extract_numbers(q_norm)
        q_core = _core_tokens(q_norm)
        q_core_joined = " ".join(q_core)
        if not q_core or len(q_core_joined) < 4:
            return None

        q_core_set = set(q_core)
        scored: list[tuple[float, int, PuntoVenta]] = []
        for pv in candidates:
            c_norm = _norm(pv.nombre_pdv)
            c_nums = _extract_numbers(c_norm)
            if q_nums and not q_nums.issubset(c_nums):
                continue

            c_core = _core_tokens(c_norm)
            if not c_core:
                continue

            c_core_set = set(c_core)
            if q_core_set.issubset(c_core_set):
                extra = len(c_core) - len(q_core)
                score = 1.0 if extra == 0 else max(0.86, 0.96 - 0.01 * extra)
                scored.append((score, -extra, pv))
                continue

            ratio = SequenceMatcher(None, q_core_joined, " ".join(c_core)).ratio()
            if ratio >= 0.80:
                scored.append((ratio, -abs(len(c_core) - len(q_core)), pv))

        if not scored:
            return None

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        best_score, best_len_diff, best_pv = scored[0]
        if len(scored) > 1:
            second_score, second_len_diff, _ = scored[1]
            # Si hay empate exacto (ej. múltiples sedes numeradas sin haber indicado el número), no adivinar
            if abs(best_score - second_score) < 1e-6 and best_len_diff == second_len_diff:
                return None
            if best_score < 0.86 and (best_score - second_score) < 0.04:
                return None

        return best_pv

    def match_in_text(self, texto: str | None, zona: str | None = None) -> PuntoVenta | None:
        """Busca patrones tipo `pto27` o `punto 15` dentro de un texto libre de WhatsApp."""
        if not texto:
            return None
        for m in re.finditer(r"\b(?:pto|punto|pdv)\s*#?\s*\d{1,3}\b", texto, flags=re.IGNORECASE):
            hit = self.match(m.group(0), zona=zona)
            if hit is not None:
                return hit
        return None

    def save_to_csv(self, csv_path: Path) -> None:
        """Guarda el catálogo actual en disco en formato CSV UTF-8."""
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        has_extra = any(bool(pv.subzona or pv.direccion) for pv in self.items)
        ordered = sorted(self.items, key=lambda pv: (pv.zona, pv.codigo_pdv))
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            if has_extra:
                writer.writerow(["zona", "codigo_pdv", "nombre_pdv", "subzona", "direccion"])
                for pv in ordered:
                    writer.writerow([pv.zona, pv.codigo_pdv, pv.nombre_pdv, pv.subzona, pv.direccion])
            else:
                writer.writerow(["zona", "codigo_pdv", "nombre_pdv"])
                for pv in ordered:
                    writer.writerow([pv.zona, pv.codigo_pdv, pv.nombre_pdv])

    def upsert_item(self, pv: PuntoVenta, csv_path: Path | None = None) -> PuntoVenta:
        """Agrega o actualiza un punto de venta por `(zona, codigo_pdv)` y persiste si se indica ruta."""
        zona = str(pv.zona or "").strip()
        codigo = str(pv.codigo_pdv or "").strip()
        nombre = " ".join(str(pv.nombre_pdv or "").split()).upper()
        if zona not in {"39627", "39628"}:
            raise ValueError("Zona inválida para PDV. Use '39628' (SERVIRED) o '39627' (MULTIRED).")
        if not codigo or not nombre:
            raise ValueError("El código PDV y el nombre del punto de venta son obligatorios.")

        clean_pv = PuntoVenta(
            zona=zona,
            codigo_pdv=codigo,
            nombre_pdv=nombre,
            subzona=" ".join(str(pv.subzona or "").split()),
            direccion=" ".join(str(pv.direccion or "").split()),
        )
        replaced = False
        for idx, existing in enumerate(self.items):
            if existing.zona == clean_pv.zona and existing.codigo_pdv == clean_pv.codigo_pdv:
                self.items[idx] = clean_pv
                replaced = True
                break
        if not replaced:
            self.items.append(clean_pv)
        if csv_path is not None:
            self.save_to_csv(csv_path)
        return clean_pv

    def delete_item(self, zona: str, codigo_pdv: str, csv_path: Path | None = None) -> bool:
        """Elimina un punto de venta por `(zona, codigo_pdv)` y persiste si se indica ruta."""
        z_clean = str(zona or "").strip()
        c_clean = str(codigo_pdv or "").strip()
        before = len(self.items)
        self.items = [pv for pv in self.items if not (pv.zona == z_clean and pv.codigo_pdv == c_clean)]
        removed = len(self.items) < before
        if removed and csv_path is not None:
            self.save_to_csv(csv_path)
        return removed


def format_observacion(base_obs: str, punto_venta_raw: str | None, matched_pv: PuntoVenta | None) -> str:
    """Combina el punto de venta oficial (o manuscrito) con la observación corta del registro."""
    pv_label = matched_pv.nombre_pdv.strip().upper() if matched_pv else (punto_venta_raw or "").strip().upper()
    obs = " ".join((base_obs or "").split()).upper()

    if pv_label and obs:
        if _norm(pv_label) in _norm(obs):
            return obs[:180]
        return f"{pv_label} - {obs}"[:180]
    if pv_label:
        return pv_label[:180]
    return obs[:180]

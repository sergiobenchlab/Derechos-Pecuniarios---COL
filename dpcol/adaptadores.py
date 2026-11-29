"""Adaptadores por institución para formatos que el extractor genérico no lee bien.

Cada adaptador recibe la ruta del documento, el Cruzador de la institución y
(opcional) el texto ya extraído, y devuelve filas con el mismo esquema que
dpcol.extraer (ID_PRGRM, PRC, PRD_PRC, PAGINA, METODO, CRUCE, COHORTE,
ENCABEZADO, TEXTO_FILA). Sus filas tienen prioridad máxima al consolidar.

- Externado (1706): tabla de 17 columnas por programa (código SNIES), valores en
  miles; matrícula 2026 de admitidos (columna 12): semestre 1 en posgrado, primera
  fila del bloque (cohorte más reciente) en pregrado.
- UCC (1818): una resolución por campus; tablas en imagen dentro de páginas con
  texto -> OCR forzado; valor del crédito para estudiantes nuevos (primera columna;
  0 = no abre cohorte).
- CUN (4813): ciclos propedéuticos, tres filas por programa (TÉCNICO / TECNOLÓGICO /
  PROFESIONAL) con columnas NUEVOS y ANTIGUOS; cada ciclo se asigna al programa del
  nivel correspondiente.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

from .extraer import Cruzador, Programa, montos, paginas_layout, parsear_numero, plano

_RE_MILES_CELDA = re.compile(r"\d{1,3}(?:\.\d{3})*")


def _num_celda(c) -> float:
    c = (c or "").strip().split(" ")[0]
    return parsear_numero(c) if _RE_MILES_CELDA.fullmatch(c) else float("nan")


def _fila(p: Programa, valor: float, unidad: str, pag: int, cruce: str, texto: str, cohorte: str = "nuevos") -> dict:
    return {"ID_PRGRM": p.id_prgrm, "PRC": float(valor), "PRD_PRC": unidad, "PAGINA": pag, "METODO": "adaptador",
            "CRUCE": cruce, "ENCABEZADO": "", "COHORTE": cohorte, "TEXTO_FILA": texto[:300]}


# --------------------------------------------------------------------- Externado

def externado(pdf_path: Path, cruz: Cruzador, **_) -> list[dict]:
    import pdfplumber

    bloques: dict[int, list[tuple[str, float, int, str]]] = {}
    with pdfplumber.open(pdf_path) as pdf:
        for npag, pg in enumerate(pdf.pages, start=1):
            for t in pg.extract_tables() or []:
                if not t or max(len(r) for r in t) < 17:
                    continue
                snies = None
                for r in t:
                    r = [(c or "").replace("\n", " ").strip() for c in r] + [""] * 17
                    if re.fullmatch(r"\d{3,6}", r[0]):
                        snies = int(r[0])
                        bloques.setdefault(snies, [])
                    if snies is None:
                        continue
                    v = _num_celda(r[12])
                    if v == v and v > 0:
                        bloques[snies].append((re.sub(r"\D", "", r[4]), v, npag, " | ".join(r[:17])))
    filas = []
    for snies, b in bloques.items():
        p = cruz.por_snies.get(snies)
        if not p or not b:
            continue
        sem1 = [x for x in b if x[0] == "1"]
        sem, v, pag, txt = (sem1 or b)[0]
        filas.append(_fila(p, v * 1000, "Semestral", pag, "adaptador_externado_snies", txt))
    return filas


# --------------------------------------------------------------------------- UCC

_RE_NUM_UCC = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+|\d{5,6}|0)(?![\d.,]*\d)")


def _ocr_paginas(pdf_path: Path, dpi: int = 250) -> list[str]:
    import fitz
    import pytesseract
    from PIL import Image

    textos = []
    with fitz.open(pdf_path) as doc:
        for pg in doc:
            img = Image.open(io.BytesIO(pg.get_pixmap(dpi=dpi).tobytes("png")))
            textos.append(pytesseract.image_to_string(img, lang="spa", config="--psm 6"))
    return textos


def lineas_ucc(paginas: list[str], cruz: Cruzador) -> list[dict]:
    filas = []
    for npag, txt in enumerate(paginas, start=1):
        unidad = "Credito"
        for linea in txt.splitlines():
            nums = list(_RE_NUM_UCC.finditer(linea))
            if len(nums) < 2:
                continue
            nombre = re.sub(r"^[\W_]+", "", linea[: nums[0].start()]).strip(" |¡!")
            cands, tipo = cruz.por_nombre(nombre)
            if not cands:
                continue
            primero = parsear_numero(nums[0].group(1))
            if not primero or primero < 50_000:
                continue  # 0: el programa no abre cohorte nueva en 2026
            for p in cands:
                filas.append(_fila(p, primero, unidad, npag, "adaptador_ucc_" + tipo, linea.strip()))
    return filas


def ucc(pdf_path: Path, cruz: Cruzador, **_) -> list[dict]:
    campus = plano(Path(pdf_path).stem.split("_", 2)[-1].replace("_", " "))
    propios = [p for p in cruz.programas if campus and campus in plano(p.municipio)]
    sub = Cruzador(propios) if propios else cruz
    return lineas_ucc(_ocr_paginas(pdf_path), sub)


# --------------------------------------------------------------------------- CUN

_CICLOS = {"tecnico": re.compile(r"\btecnic[oa]\b"), "tecnologico": re.compile(r"\btecnologic[oa]\b"),
           "profesional": re.compile(r"\bprofesional\b")}
_NIVEL_CICLO = {"tecnico": re.compile(r"tecnica|tecnico"), "tecnologico": re.compile(r"tecnolog"),
                "profesional": re.compile(r"universit")}


def lineas_cun(paginas: list[str], cruz: Cruzador) -> list[dict]:
    por_nivel = {c: Cruzador([p for p in cruz.programas if rx.search(plano(p.nivel))]) for c, rx in _NIVEL_CICLO.items()}
    filas = []
    for npag, txt in enumerate(paginas, start=1):
        grupo: list[tuple[str, str, list[float], str]] = []   # (ciclo, nombre, valores, línea)

        def cerrar():
            nombre = max((g[1] for g in grupo), key=len, default="")
            for ciclo, _, vals, linea in grupo:
                if not vals or vals[0] < 50_000:
                    continue  # NUEVOS = 0: no abre cohorte
                cands, tipo = por_nivel[ciclo].por_nombre(nombre)
                for p in cands:
                    filas.append(_fila(p, vals[0], "Semestral", npag, f"adaptador_cun_{ciclo}_{tipo}", linea.strip()))

        for linea in txt.splitlines():
            lp = plano(linea)
            ciclo = next((c for c, rx in _CICLOS.items() if rx.search(lp)), None)
            if not ciclo:
                continue
            vals = montos(linea) or ([0.0] if re.search(r"(?<![\d.])0(?![\d.])", linea) else [])
            if not vals:
                continue
            nombre = re.sub(r"\s{2,}", " ", _CICLOS[ciclo].sub(" ", lp)).strip()
            nombre = re.sub(r"(?:\s*\d[\d. ]*)+$", "", nombre).strip()
            if grupo and any(g[0] == ciclo for g in grupo):
                cerrar()
                grupo = []
            grupo.append((ciclo, nombre, vals, linea))
        if grupo:
            cerrar()
    return filas


def cun(pdf_path: Path, cruz: Cruzador, **_) -> list[dict]:
    return lineas_cun(paginas_layout(pdf_path), cruz)


ADAPTADORES = {"1706": externado, "1818": ucc, "4813": cun}

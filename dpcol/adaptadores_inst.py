"""Adaptadores por institución (segunda tanda): formatos que el extractor genérico
no lee o lee mal. Cada función recibe la ruta del documento, el Cruzador de la
institución y el texto ya extraído (`paginas`, caché de validación) y devuelve
filas con el esquema de dpcol.extraer. Una lista vacía significa que el
documento no le corresponde al adaptador.

Los adaptadores marcados en EXCLUSIVOS reemplazan por completo la extracción
genérica de la institución (el genérico asignaba valores equivocados).
"""
from __future__ import annotations

import re
from pathlib import Path

from . import extraer as _ext
from .extraer import Cruzador, Programa, plano

# ------------------------------------------------------------------ utilidades

_RE_DINERO = re.compile(r"(?<![\d])(\d{1,3}(?:\s?[.,:'’]\s?\d{3})+|\d{1,3}(?: \d{3})+)(?![\d])")


def dinero(texto: str, minimo: float = 50_000, maximo: float = 400_000_000) -> list[float]:
    """Montos tolerantes a OCR: '10.144,100', '16 580 000', "4'370.822", '1,231,000'.
    En pesos colombianos sin centavos todo separador es de miles."""
    out = []
    for m in _RE_DINERO.finditer(str(texto or "")):
        v = float(re.sub(r"\D", "", m.group(1)))
        if minimo <= v <= maximo:
            out.append(v)
    return out


def _fila(p: Programa, valor: float, unidad: str, pag, cruce: str, texto: str, cohorte: str = "nuevos") -> dict:
    return {"ID_PRGRM": p.id_prgrm, "PRC": float(valor), "PRD_PRC": unidad, "PAGINA": pag, "METODO": "adaptador",
            "CRUCE": cruce, "ENCABEZADO": "", "COHORTE": cohorte, "TEXTO_FILA": str(texto)[:300]}


def _nivel(p: Programa) -> str:
    n = plano(p.nivel)
    if "doctor" in n:
        return "doctorado"
    if "maestr" in n:
        return "maestria"
    if "especializ" in n:
        return "especializacion"
    if "tecnolog" in n:
        return "tecnologico"
    if "tecnic" in n:
        return "tecnico"
    return "universitario"


def _posgrado(p: Programa) -> bool:
    return _nivel(p) in ("especializacion", "maestria", "doctorado")


def _texto(paginas: list[str]) -> str:
    return "\n".join(paginas or [])


def _ocr_psm6(pdf_path: Path, paginas: list[int] | None = None, dpi: int = 300) -> dict[int, str]:
    import io

    import fitz
    import pytesseract
    from PIL import Image

    out = {}
    with fitz.open(pdf_path) as doc:
        for i, pg in enumerate(doc, start=1):
            if paginas and i not in paginas:
                continue
            img = Image.open(io.BytesIO(pg.get_pixmap(dpi=dpi).tobytes("png")))
            out[i] = pytesseract.image_to_string(img, lang="spa", config="--psm 6")
    return out


def _cruzar(cruz: Cruzador, nombre: str, contexto: str = "") -> tuple[list[Programa], str]:
    return cruz.por_nombre(nombre, contexto)


# ------------------------------------------------------- 2811 Escuela de Ingeniería

def escuelaing(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    t = _texto(paginas)
    tp = plano(t)
    filas = []
    if "programas de posgrado" in tp and "valor del credito" in tp:
        m = re.search(rf"para el a[nñ]o\s+{_ext.ANIO}\s+en\s+\$?\s*([\d.,]+)", t)
        exc = re.search(r"Especializaci[oó]n\s+en\s+(Econom[ií]a\s+para\s+Ingenieros)[^$]*\$\s*([\d.,]+)", t)
        if not m:
            return []
        general = dinero(m.group(1))[0]
        especial = dinero(exc.group(2))[0] if exc else None
        for p in cruz.programas:
            if not _posgrado(p):
                continue
            if especial and "economia para ingenieros" in plano(p.nombre):
                filas.append(_fila(p, especial, "Credito", 1, "adaptador_escuelaing_credito_excepcion", exc.group(0)))
            else:
                filas.append(_fila(p, general, "Credito", 1, "adaptador_escuelaing_credito", m.group(0)))
        return filas
    if "ingenieria biomedica" in tp[:600] and "estudiantes nuevos" in tp:
        m = re.search(r"Estudiantes nuevos:[^$]*\$\s*([\d.,]+)", t)
        for p in cruz.programas:
            if m and "biomedica" in plano(p.nombre) and not _posgrado(p):
                filas.append(_fila(p, dinero(m.group(1))[0], "Semestral", 1, "adaptador_escuelaing_biomedica", m.group(0)))
        return filas
    if "programas de pregrado" in tp:
        # La tabla por categoría socioeconómica llega ilegible; el acto fija la matrícula máxima por área
        # (= categoría más alta = valor reportado a SNIES).
        m = re.search(r"matr[ií]cula m[aá]xima ser[aá] de\s*\$\s*([\d.,]+)[^$]*\$\s*([\d.,]+)[^$]*\$\s*([\d.,]+)", t)
        if not m:
            return []
        ing, eco, mat = (dinero(g)[0] for g in m.groups())
        for p in cruz.programas:
            n = plano(p.nombre)
            if _posgrado(p) or "biomedica" in n:
                continue
            v = mat if "matematica" in n else eco if ("economia" in n or "administracion" in n) else ing
            filas.append(_fila(p, v, "Semestral", 2, "adaptador_escuelaing_matricula_maxima", m.group(0)))
    return filas


# ---------------------------------------------------------------------- 2813 EIA

def eia(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    filas = []
    for npag, txt in enumerate(paginas or [], start=1):
        previo = ""
        activo = True
        for linea in txt.splitlines():
            s = linea.strip()
            if not s:
                continue
            ps = plano(s)
            if ps.startswith("otros derechos"):
                activo = False
            elif ps.startswith("matriculas de programas"):
                activo = True
            if activo and re.fullmatch(r"\$\s*\d{1,3}(?:[ .]\d{3})+", s) and previo:
                cands, tipo = _cruzar(cruz, previo)
                for p in cands:
                    filas.append(_fila(p, dinero(s)[0], "Semestral", npag, "adaptador_eia_" + tipo, f"{previo} {s}"))
            if not re.search(r"\d", s):
                previo = s
    return filas


# ------------------------------------------------- valor único para todos los programas

def _valor_unico(cruz: Cruzador, patron: str, t: str, etiqueta: str) -> list[dict]:
    m = re.search(patron, t, flags=re.S | re.I)
    if not m:
        return []
    v = dinero(m.group(1))
    if not v:
        return []
    return [_fila(p, v[0], "Semestral", None, etiqueta, re.sub(r"\s+", " ", m.group(0))) for p in cruz.programas]


def fessanjose(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    return _valor_unico(cruz, r"valor de la matr[ií]cula por estudiante para todos los\s+Programas.*?\(\$\s*([\d’'.,]+)\)",
                        _texto(paginas), "adaptador_fessanjose_valor_unico")


def tecmd(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    # el acuerdo solo fija la matrícula de programas con registro calificado 2023-2024; es el único valor publicado
    return _valor_unico(cruz, r"Derechos de matr[ií]cula de programa semestral.*?\$\s*([\d.,]+)",
                        _texto(paginas), "adaptador_tecmd_valor_unico_rc_2023_2024")


# ---------------------------------------------------------------------- 2704 CESA

def cesa(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    if Path(ruta).suffix.lower() not in (".xlsx", ".xls"):
        return []
    import openpyxl

    wb = openpyxl.load_workbook(ruta, data_only=True)
    filas = []
    for ws in wb:
        nombre = None
        for r in ws.iter_rows(values_only=True):
            celdas = [c for c in r if c is not None]
            if not celdas or not isinstance(celdas[0], str):
                continue
            etiqueta = plano(celdas[0])
            nums = [c for c in celdas[1:] if isinstance(c, (int, float)) and c > 50_000]
            if etiqueta.startswith("valor matricula pregrado") and nums:
                for p in cruz.programas:
                    if _nivel(p) == "universitario":
                        filas.append(_fila(p, nums[-1], "Semestral", None, "adaptador_cesa_pregrado", celdas))
            elif etiqueta.startswith("valor") and nombre and nums:
                unidad = ("Total" if "programa" in etiqueta else "Cuatrimestral" if "cuatrimestre" in etiqueta
                          else "Semestral")
                cands, tipo = _cruzar(cruz, nombre)
                for p in cands:
                    filas.append(_fila(p, nums[-1], unidad, None, "adaptador_cesa_" + tipo, f"{nombre}: {celdas}"))
            elif not etiqueta.startswith(("valor", "incremento")):
                nombre = celdas[0]
    return filas


# ------------------------------------------------------------------- 2712 Konrad Lorenz

_RE_BLOQUE_KONRAD = re.compile(r"^[a-z]\)\s*(?:Programa\s+de\s+)?(.+?):\s*$", re.I)


def konrad(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    filas = []
    for npag, txt in enumerate(paginas or [], start=1):
        lineas = [s.strip() for s in txt.splitlines() if s.strip()]
        nombre = None
        for i, s in enumerate(lineas):
            m = _RE_BLOQUE_KONRAD.match(s)
            if m:
                nombre = m.group(1)
                continue
            if nombre and plano(s).startswith("estudiantes nuevos"):
                vals = []
                for s2 in lineas[i + 1:i + 4]:
                    vals += dinero(s2)
                if len(vals) >= 2:
                    cands, tipo = _cruzar(cruz, nombre)
                    for p in cands:
                        filas.append(_fila(p, vals[1], "Semestral", npag, "adaptador_konrad_" + tipo,
                                           f"{nombre}: nuevos 2025 {vals[0]:,.0f} -> 2026 {vals[1]:,.0f}"))
                nombre = None
    return filas


# --------------------------------------------------------- 2720 Juan de Castellanos

_RE_JDC = re.compile(r"\(\$\s*([\d.]+)\)\s*para\s+los\s+estudiantes\s+(?:del?|de\s+la)\s+(?:programa\s+de\s+)?"
                     r"([A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ ,\-]+?)(?=\s*[.;]|\s+El\b|\s+[a-záéíóúñ])")


def juandecastellanos(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    filas = []
    for npag, txt in enumerate(paginas or [], start=1):
        plano_pag = re.sub(r"\s+", " ", txt)
        for m in _RE_JDC.finditer(plano_pag):
            nombre = m.group(2).strip(" ,-")
            cands, tipo = _cruzar(cruz, nombre)
            for p in cands:
                filas.append(_fila(p, dinero(m.group(1))[0], "Semestral", npag, "adaptador_jdc_" + tipo, m.group(0)))
    return filas


# ----------------------------------------------------------------------- 2744 CESMAG

_RE_PCT = re.compile(r"(\d)[,.]?(\d{2})\s*[%9]")


def lineas_cesmag(textos: dict[int, str], cruz: Cruzador) -> list[dict]:
    filas = []
    for npag, txt in textos.items():
        if "ARTÍCULO 1" not in txt.upper() and "ARTICULO 1" not in txt.upper():
            continue
        dentro = False
        pendiente = ""
        for linea in txt.splitlines():
            up = plano(linea)
            if up.startswith("articulo 1"):
                dentro = True
                continue
            if up.startswith("articulo 2"):
                break
            if not dentro:
                continue
            m = re.match(r"^\W*([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑa-zñ.,\- ]{3,}?)\s*[|\[\]_.]*\s*(?=\d|\||$)", linea)
            nombre = (m.group(1).strip(" .-_") if m else "")
            vals = dinero(linea, minimo=100_000, maximo=2_000_000)
            if nombre and not vals and not _RE_PCT.search(linea):
                pendiente = nombre  # nombre partido en dos líneas
                continue
            if not vals:
                continue
            completo = f"{pendiente} {nombre}".strip() if pendiente else nombre
            pendiente = ""
            pcts = [float(f"{a}.{b}") for a, b in _RE_PCT.findall(linea)]
            v2025 = vals[0]
            inc = max([x for x in pcts if 5.5 < x < 9.0], default=None)
            v2026 = next((v for v in vals[1:] if 1.04 <= v / v2025 <= 1.09), None)
            origen = "explicito"
            if v2026 is None and inc:
                v2026, origen = round(v2025 * (1 + inc / 100), -3), "calculado_2025x(1+incremento)"
            if v2026 is None:
                continue
            for nombre_prueba in (completo, nombre):
                cands, tipo = _cruzar(cruz, nombre_prueba)
                if cands:
                    break
            for p in cands:
                filas.append(_fila(p, v2026, "Credito", npag, f"adaptador_cesmag_{origen}_{tipo}", linea.strip()))
    return filas


def cesmag(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    if Path(ruta).suffix.lower() != ".pdf":
        return []
    return lineas_cesmag(_ocr_psm6(ruta), cruz)


# ------------------------------------------------------------------- 2728 Areandina

def areandina(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    """Tabla por sede/nivel/modalidad/programa/código Banner/semestre/valor. Cada registro
    ocupa 2-3 renglones; se ancla en el código Banner (AACO...) y se toma el valor del
    primer semestre disponible (estudiantes nuevos)."""
    import pdfplumber

    if Path(ruta).suffix.lower() != ".pdf":
        return []
    registros: dict[tuple, tuple] = {}
    with pdfplumber.open(ruta) as pdf:
        for npag, pg in enumerate(pdf.pages, start=1):
            pal = pg.extract_words(keep_blank_chars=False, use_text_flow=False)
            anclas = sorted([w for w in pal if w["text"].startswith("AACO")], key=lambda w: w["top"])
            if not anclas:
                continue
            ys = [a["top"] for a in anclas]
            for k, a in enumerate(anclas):
                ini = (ys[k - 1] + ys[k]) / 2 if k else ys[k] - 14
                fin = (ys[k] + ys[k + 1]) / 2 if k + 1 < len(ys) else ys[k] + 22
                banda = sorted([w for w in pal if ini <= w["top"] < fin], key=lambda w: (round(w["top"]), w["x0"]))
                x_cod = a["x0"]
                nivel = next((w["text"] for w in banda if re.match(r"(Pregrado|Especializ|Tecn|Maestr|Profesional)",
                                                                     w["text"])), "")
                modal = next((w["text"] for w in banda if re.match(r"(Presencial|Virtual|Distancia|H[ií]brid)",
                                                                     w["text"])), "")
                x_mod = max([w["x1"] for w in banda if w["text"] in (nivel, modal)], default=0)
                x_niv = min([w["x0"] for w in banda if w["text"] in (nivel, modal)], default=x_cod)
                sede = "".join(w["text"] for w in sorted([w for w in banda if w["x1"] <= x_niv + 1],
                                                         key=lambda w: w["top"]))
                nombre = " ".join(w["text"] for w in sorted([w for w in banda if x_mod < w["x0"] < x_cod - 1],
                                                            key=lambda w: (round(w["top"]), w["x0"])))
                codigo = "".join(w["text"] for w in banda
                                 if abs(w["x0"] - x_cod) < 25 and re.fullmatch(r"[A-Z0-9]+", w["text"])
                                 and not w["text"].isdigit())
                derecha = [w for w in banda if w["x0"] > x_cod + 20]
                sem = next((int(w["text"]) for w in sorted(derecha, key=lambda w: w["x0"])
                            if re.fullmatch(r"\d{1,2}", w["text"])), None)
                vals = [(w["x0"], dinero(w["text"])[0]) for w in derecha if dinero(w["text"])]
                if not vals or sem is None or not nombre:
                    continue
                valor = sorted(vals)[0][1]  # columna "Primer semestre" (periodo 2026-1)
                clave = (codigo, sede, modal)
                if clave not in registros or sem < registros[clave][0]:
                    registros[clave] = (sem, valor, nombre, sede, modal, nivel, npag)
    filas = []
    for (codigo, _, _), (sem, valor, nombre, sede, modal, nivel, npag) in registros.items():
        nombre_l = re.sub(r"\s*-\s*VIRTUAL\s*$", "", nombre, flags=re.I)
        cands, tipo = cruz.por_nombre(nombre_l, sede)
        if len(cands) > 1 and modal:
            m = [p for p in cands if plano(modal)[:5] in plano(p.modalidad)]
            cands = m or cands
        if len(cands) > 1:
            s = [p for p in cands if plano(sede)[:5] and plano(sede)[:5] in plano(p.municipio)]
            cands = s or cands
        for p in cands:
            filas.append(_fila(p, valor, "Semestral", npag, "adaptador_areandina_" + tipo,
                               f"{sede} | {nivel} | {modal} | {nombre} | {codigo} | sem {sem} | {valor:,.0f}"))
    return filas


# ----------------------------------------------------------------------- 5802 ECCI

def ecci(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    from .extraer import paginas_layout

    if Path(ruta).suffix.lower() != ".pdf":
        return []
    filas = []
    for npag, txt in enumerate(paginas_layout(ruta), start=1):
        tp = plano(txt)
        if str(_ext.ANIO) not in tp or not re.search(r"programas (tecnologicos|profesionales|posgrado|especializ|maestr)", tp):
            continue
        previo = ""
        modal_pag = "virtual" if re.search(r"\bvirtual", tp[:400]) else "presencial"
        for linea in txt.splitlines():
            vals = [v for v in dinero(linea) if v >= 1_000_000]  # matrícula; el valor del crédito no
            nombre = re.sub(r"^[\W_]*[IiJj1!■|]?\s+", "", linea.split(re.search(r"\d", linea).group(0), 1)[0]
                            if re.search(r"\d", linea) else linea).strip(" :|'■")
            if not vals:
                previo = nombre if re.search(r"[A-Z]{3}", nombre) else ""
                continue
            if len(nombre) < 4:
                nombre = previo
            if not nombre:
                continue
            nombre = re.sub(r"^TG\.?\s*EN\s+", "TECNOLOGÍA EN ", nombre)
            nombre = re.sub(r"^PROF\.?\s*EN\s+", "", nombre)
            cands, tipo = cruz.por_nombre(nombre)
            if len(cands) > 1:
                cands = [p for p in cands if modal_pag[:5] in plano(p.modalidad)] or cands
            for p in cands:
                filas.append(_fila(p, vals[-1], "Semestral", npag, "adaptador_ecci_" + tipo, linea.strip()))
            previo = ""
    return filas


# ------------------------------------------------------------------ 2709 San Martín

_ART_MATRICULA_SM = {"1", "2", "3", "4", "5", "14"}


def sanmartin(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    filas = []
    activo = False
    articulo = ""
    sede = ""
    programa = ""
    for npag, txt in enumerate(paginas or [], start=1):
        for linea in txt.splitlines():
            s = linea.strip(" |[]")
            ps = plano(s)
            m = re.match(r"articulo (\d+)", ps)
            if m:
                articulo = m.group(1)
                activo = articulo in _ART_MATRICULA_SM
                sede = programa = ""
                continue
            if ps.startswith("capitulo"):
                activo = False
            if not activo:
                continue
            ms = re.match(r"sede ([a-z ]+?)(?: \d.*)?$", ps)
            if ms:
                sede = ms.group(1).replace(" mb", "").strip()
                continue
            vals = dinero(s, minimo=1_000_000)
            cuerpo = re.split(r"[$]|\s[SsEe5][sS]?\s+\d|\s\d", s, maxsplit=1)[0].strip(" |[]-.")
            if not vals:
                if articulo == "14" and cuerpo.isupper() and len(cuerpo) > 6:
                    programa = cuerpo
                continue
            if articulo == "14":
                if not programa:
                    continue
                nombre, contexto, modal = programa, cuerpo, "distancia"
            else:
                nombre = re.sub(r"\(.*?\)|cohorte.*$", "", cuerpo, flags=re.I).strip()
                contexto, modal = sede, "presencial"
            cands, tipo = cruz.por_nombre(nombre, contexto)
            cands = [p for p in cands if modal[:5] in plano(p.modalidad)] or cands
            if contexto:
                c2 = [p for p in cands if plano(contexto)[:5] in plano(p.municipio)]
                cands = c2 if c2 else ([] if len(cands) > 1 else cands)
            for p in cands:
                filas.append(_fila(p, vals[0], "Semestral", npag, f"adaptador_sanmartin_art{articulo}_{tipo}",
                                   f"{sede or contexto} | {s}"))
    pags_pos = [i for i, t in enumerate(paginas or [], start=1)
                if re.search(r"articulo (23|24)\b", plano(t)) and "posgrado" in plano(t)]
    if pags_pos and Path(ruta).suffix.lower() == ".pdf" and Path(ruta).exists():
        for npag in pags_pos:
            lineas, valores = _ocr_posiciones(Path(ruta), npag)
            for texto, art, valor in filas_tabla_por_posicion(lineas, valores):
                filas += _cruce_posgrado_sm(texto, valor, _ART_POSGRADO_SM[art], cruz, npag, art)
    return filas


# Título segundo del acuerdo: art. 23 = matrícula semestral de posgrado, art. 24 = anual. La tabla es una imagen
# y cada modo de OCR pierde una fila distinta, así que los valores se ubican por posición vertical.
_ART_POSGRADO_SM = {"23": "Semestral", "24": "Anual"}
_CIUDADES_SM = ("bogota", "cali", "puerto colombia", "medellin", "sabaneta", "pasto", "villavicencio", "apartado")


def _ocr_posiciones(pdf: Path, npag: int, dpi: int = 300):
    """Líneas por modo {psm: [(texto, arriba, abajo)]} (4 y 6) y montos (valor, centro_y) de los modos 4, 6 y 11."""
    import io

    import fitz
    import pytesseract
    from PIL import Image

    with fitz.open(pdf) as doc:
        img = Image.open(io.BytesIO(doc[npag - 1].get_pixmap(dpi=dpi).tobytes("png"))).convert("L")
    lineas, valores = {}, []
    for psm in (4, 6, 11):
        d = pytesseract.image_to_data(img, lang="spa", config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
        grupos: dict = {}
        for i, w in enumerate(d["text"]):
            if not str(w).strip():
                continue
            top, h = d["top"][i], d["height"][i]
            for v in dinero(w, minimo=1_000_000):
                valores.append((v, top + h / 2))
            if psm in (4, 6):
                g = grupos.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), [[], top, top + h])
                g[0].append(str(w))
                g[1], g[2] = min(g[1], top), max(g[2], top + h)
        if grupos:
            lineas[psm] = sorted(((" ".join(g[0]), g[1], g[2]) for g in grupos.values()), key=lambda x: x[1])
    return lineas, valores


def _entradas_tabla(lineas) -> list[list]:
    entradas, art, previa = [], "", None
    for texto, arriba, abajo in lineas:
        t = plano(re.sub(r"[$]?\s*\d{1,3}(?:[.,]\d{3})+", "", texto)).strip(" |-.,")
        m = re.match(r"articulo (\d+)", t)
        if m:
            art = m.group(1)
            previa = None
            continue
        if art not in _ART_POSGRADO_SM:
            continue
        alto = max(abajo - arriba, 20)
        if re.match(r"(especializacion|maestria|doctorado)\b", t):
            previa = [texto, arriba, abajo, art]
            entradas.append(previa)
        elif previa and t and len(t) < 60 and arriba - previa[2] < 1.2 * alto and not re.match(r"pagina|programa", t):
            previa[0] += " " + texto
            previa[2] = abajo
        else:
            previa = None
    return entradas


def filas_tabla_por_posicion(lineas_por_modo, valores) -> list[tuple[str, str, float]]:
    """(texto del programa, artículo, valor). Un programa ocupa una o más líneas seguidas; recibe el monto cuyo
    centro vertical cae dentro de sus líneas (con margen). Si recibe montos distintos queda sin valor (ambiguo).
    Cada modo de OCR puede dañar el comienzo de una fila distinta: se unen las filas de todos los modos y, si dos
    se superponen en altura, se conserva la de texto más largo."""
    if isinstance(lineas_por_modo, list):
        lineas_por_modo = {0: lineas_por_modo}
    entradas = []
    for lineas in lineas_por_modo.values():
        for e in _entradas_tabla(lineas):
            otra = next((x for x in entradas if min(x[2], e[2]) - max(x[1], e[1]) > 0.5 * min(x[2] - x[1], e[2] - e[1])),
                        None)
            if otra is None:
                entradas.append(e)
            elif len(e[0]) > len(otra[0]):
                otra[:] = [e[0], min(otra[1], e[1]), max(otra[2], e[2]), e[3]]
            else:
                otra[1:3] = [min(otra[1], e[1]), max(otra[2], e[2])]
    entradas.sort(key=lambda x: x[1])
    asignados: dict[int, set] = {}
    for v, y in valores:   # cada monto va a la fila más cercana, si cae dentro de ella (con margen)
        cerca = [(abs(y - (e[1] + e[2]) / 2), i) for i, e in enumerate(entradas)
                 if e[1] - 0.3 * (e[2] - e[1]) <= y <= e[2] + 0.3 * (e[2] - e[1])]
        if cerca:
            asignados.setdefault(min(cerca)[1], set()).add(v)
    out = []
    for i, (texto, _, _, art) in enumerate(entradas):
        vals = asignados.get(i, set())
        if len(vals) == 1:
            t = re.sub(r"[$S]?\s*\d{1,3}(?:[.,]\d{3})+", " ", texto)
            t = re.sub(r"(\s+\S{1,2})+\s*$", "", " ".join(t.split()))
            out.append((t.strip(" |$"), art, vals.pop()))
    return out


def _cruce_posgrado_sm(texto: str, valor: float, unidad: str, cruz: Cruzador, npag: int, art: str) -> list[dict]:
    pt = plano(texto)
    # el nombre termina en ", sede(s)", en un guion o en la primera ciudad ("producción animal- Puerto Colombia y Cali")
    corte = re.search(r",?\s*\bsedes?\b|\s*-\s|\s(?=(?:%s)\b)" % "|".join(_CIUDADES_SM), pt)
    nombre, cola = (pt[:corte.start()], pt[corte.end():]) if corte else (pt, "")
    ciudades = [c for c in _CIUDADES_SM if c in cola]
    cands, tipo = cruz.por_nombre(nombre)
    cands = [p for p in cands if _posgrado(p)]
    if ciudades:
        cands = [p for p in cands if any(c in plano(p.municipio) for c in ciudades)]
    return [_fila(p, valor, unidad, npag, f"adaptador_sanmartin_art{art}_{tipo}", texto) for p in cands]


# ------------------------------------------------------ 1825 Autónoma de Manizales

def uam(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    if Path(ruta).suffix.lower() != ".pdf":
        return []
    filas = []
    vistos = set()
    for npag, txt in _ocr_psm6(ruta).items():
        if f"MATRICULAS {_ext.ANIO}" not in txt.upper().replace("Í", "I"):
            continue
        for linea in txt.splitlines():
            m = re.match(r"^\W*(\d{3,6})\s*[|\[\]l]?\s*([a-záéíóúñ].*)$", linea)
            if not m:
                continue
            p = cruz.por_snies.get(int(m.group(1)))
            vals = dinero(m.group(2), minimo=1_000_000, maximo=30_000_000)
            if not p or not vals or p.id_prgrm in vistos:
                continue
            if "jornada extendida" in plano(m.group(2)) and "diurno" not in plano(m.group(2)):
                continue  # el valor pleno es el de jornada diurna
            vistos.add(p.id_prgrm)
            filas.append(_fila(p, vals[0], "Semestral", npag, "adaptador_uam_codigo_snies", linea.strip()))
    return filas


# ------------------------------------------------------------------ 1812 Medellín

_AREAS_MEDELLIN = [
    ("derecho", r"derecho|contratacion|notariado|responsabilidad civil|probatorio|tierras|seguridad social|procesal"),
    ("ingenierias", r"ingenier|vias|geotecnia|construcci|software|ciencia de datos|recursos hidricos|energia"),
    ("comunicacion", r"comunicaci|marca|relaciones publicas|marketing politico|entretenimiento|audiovisual"),
    ("ciencias sociales y humanas", r"educacion|docencia|genero|conflicto|psicolog|ciencia politica"),
    ("ciencias basicas", r"modelacion|computacion cientifica|ambiental"),
    ("diseno", r"diseno|moda|negocios creativos"),
    ("economico administrativa", r"."),
]
_FACULTADES_MEDELLIN = [
    ("ciencias economicas y administrativas", r"administracion|contaduria|economia|mercadeo|negocios|finanzas"),
    ("comunicacion", r"comunicacion|audiovisual|entretenimiento|grafica"),
    ("ingenierias", r"ingenieria|computacion"),
    ("derecho", r"^derecho$|investigacion criminal"),
    ("diseno", r"diseno|moda"),
]


def _area_medellin(nombre: str, tabla) -> str:
    n = plano(nombre)
    return next(a for a, rx in tabla if re.search(rx, n))


def medellin(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    """Pregrado: tarifa por escala socioeconómica y facultad; el precio Benchlab es el promedio
    de las escalas (criterio de la base anterior). Posgrado: valor del crédito por nivel y área."""
    if Path(ruta).suffix.lower() != ".pdf":
        return []
    textos = _ocr_psm6(ruta)
    filas = []
    # -- pregrado: Artículos con "Facultad de X ... según la escala"
    escalas: dict[str, dict[int, float]] = {}
    facultad = None
    for npag in sorted(textos):
        for linea in textos[npag].splitlines():
            pl = plano(linea)
            mf = re.search(r"programas de pregrado (?:de|adscritos a) la facultad de ([a-z ]+?)(?: segun| se |$)", pl)
            if mf:
                facultad = next((f for f, _ in _FACULTADES_MEDELLIN if mf.group(1).strip().startswith(f[:8])), None)
                continue
            if re.match(r"^\W*articulo \d+", pl) and "facultad" not in pl:
                facultad = None
            if not facultad:
                continue
            m = re.match(r"^\W*(\d)\s*[|]?\s*\$?\s*\S+\s+6\s*%\s*\W*\$?\s*(\S+)", linea)
            if m:
                v = dinero(m.group(2).replace(":", "."), minimo=2_000_000, maximo=20_000_000)
                esc = int(m.group(1))
                if v and 1 <= esc <= 6:
                    escalas.setdefault(facultad, {}).setdefault(esc, v[0])
    for fac, vals in escalas.items():
        if len(vals) < 5:
            continue  # escala ilegible: no se promedia con datos incompletos
        prom = round(sum(vals.values()) / len(vals))
        for p in cruz.programas:
            if _nivel(p) == "universitario" and _area_medellin(p.nombre, _FACULTADES_MEDELLIN + [("_", r".")]) == fac:
                filas.append(_fila(p, prom, "Semestral", None, f"adaptador_medellin_promedio_{len(vals)}_escalas",
                                   f"facultad {fac}: {sorted(vals.items())}"))
    # -- posgrado: "<Nivel> ..., en el área de <Área>, el valor del crédito será de $X"
    reglas: dict[tuple[str, str, bool], float] = {}
    todo = re.sub(r"\s+", " ", " ".join(textos[k] for k in sorted(textos)))
    for m in re.finditer(r"(Doctorado|Maestr[ií]a|Especializaci[oó]n)([^$]{0,160}?)en el [aá]rea (?:de |)([A-Za-zÁÉÍÓÚáéíóúñ\- ]+?),"
                         r"([^$]{0,80}?)el valor del cr[eé]dito ser[aá] de \$?\s*([\d.,]+)", todo):
        resto = plano(m.group(2) + " " + m.group(4))
        if "articulacion" in resto or "sede bogota" in resto:
            continue
        nivel = plano(m.group(1))[:5]
        area = plano(m.group(3)).replace("economico administrativa", "economico administrativa")
        v = dinero(m.group(5).rstrip(".,"), minimo=300_000, maximo=3_000_000)
        if v:
            reglas.setdefault((nivel, area, "virtual" in resto), v[0])
    for p in cruz.programas:
        if not _posgrado(p):
            continue
        nivel = {"doctorado": "docto", "maestria": "maest", "especializacion": "espec"}[_nivel(p)]
        area = _area_medellin(p.nombre, _AREAS_MEDELLIN)
        virtual = "virtual" in plano(p.modalidad)
        v = reglas.get((nivel, area, virtual)) or reglas.get((nivel, area, False))
        if v:
            filas.append(_fila(p, v, "Credito", None, f"adaptador_medellin_credito_{area.replace(' ', '_')}",
                               f"{nivel} | área {area} | virtual={virtual}"))
    return filas


# ------------------------------------------------------------- 1710 UPB (seccionales)

_RE_SNIES_BLOQUE = re.compile(r"\(\s*SNIES\s*(\d{3,6})\s*\)", re.I)


def upb(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    """Resoluciones rectorales de seccional (p. ej. Montería): bloques "PROGRAMA (SNIES nnnn)" seguidos de
    una tabla con la matrícula semestral promedio y el valor del crédito; primero estudiantes continuos
    (categorías A/B/C) y luego NUEVOS (tasa única). Se toma la primera matrícula ≥ 1 M de cada bloque
    (la tabla siguiente con descuento no se usa), con cohorte según la sección. Las circulares de
    tarifas provisionales no se usan (las reemplaza la tarifa oficial)."""
    from .extraer import paginas_layout

    if Path(ruta).suffix.lower() != ".pdf":
        return []
    textos = paginas_layout(ruta)
    if "tarifas provisionales" in plano(" ".join(textos[:1])):
        return []
    filas = []
    cohorte, actual, categorias = "", None, set()
    for npag, txt in enumerate(textos, start=1):
        for linea in txt.splitlines():
            pl = plano(linea)
            if "alumnos nuevos" in pl:
                cohorte = "nuevos"
            elif "alumnos continuos" in pl or "continuos y reintegros" in pl:
                cohorte = "antiguos"
            m = _RE_SNIES_BLOQUE.search(linea)
            if m:
                actual, categorias = cruz.por_snies.get(int(m.group(1))), set()
                continue
            if actual is None:
                continue
            vals = dinero(linea, minimo=1_000_000, maximo=60_000_000)
            if not vals:
                continue
            # la matrícula siempre supera al valor del crédito del mismo renglón
            cat = re.match(r"^\s*([A-F])\s", linea) if cohorte == "antiguos" else None
            if cat:   # continuos: una matrícula por categoría socioeconómica (A, B, C...)
                if cat.group(1) in categorias:   # la tabla siguiente (con descuento) repite categorías: no se usa
                    actual = None
                    continue
                categorias.add(cat.group(1))
                f = _fila(actual, max(vals), "Semestral", npag, "adaptador_upb_snies_antiguos", linea.strip(),
                          cohorte=cohorte)
                f.update(SEGMENTO=f"Categoría {cat.group(1)}", TIPO_TARIFA="CATEGORIA_SOCIOECONOMICA")
                filas.append(f)
                continue
            filas.append(_fila(actual, max(vals), "Semestral", npag, f"adaptador_upb_snies_{cohorte or 'sin_cohorte'}",
                               linea.strip(), cohorte=cohorte))
            actual = None
    return filas


# ----------------------------------------------------- 1830 Autónoma de Occidente

def _plano_ocr(t: str) -> str:
    """Nombre en minúsculas sin tildes, con confusiones típicas de OCR ("N4", "t'4", "¡4" -> m)."""
    t = re.sub(r"(?<=[A-Za-zÁÉÍÓÚáéíóú])(?:[NnTtIl¡'’,]{1,2}4|4|tvl|rv)(?=[A-Za-zÁÉÍÓÚáéíóú,])|I\\4|l\\4", "M", str(t or ""))
    return plano(t)


# prefijo de nivel con ruido de OCR: "esdecializacion", "esoecializacion", "sne ializacion", "i aestria"
_RE_PREFIJO_NIVEL = re.compile(r"^\W*\S{0,4}\s?\S{0,6}(?:ializaci[oó]n|aestr[ií]a|octorado|ecnolog[ií]a)\s+(?:en\s+)?")


def _cruce_difuso(cruz: Cruzador, nombre: str, candidatos: list[Programa], umbral: float = 0.82) -> list[Programa]:
    from difflib import SequenceMatcher

    k = _RE_PREFIJO_NIVEL.sub("", _plano_ocr(nombre))
    if len(k) < 4:
        return []
    puntos = sorted(((SequenceMatcher(None, k, _RE_PREFIJO_NIVEL.sub("", plano(p.nombre))).ratio(), p) for p in candidatos),
                    key=lambda x: -x[0])
    if not puntos or puntos[0][0] < umbral:
        return []
    mejor = puntos[0][0]
    return [p for r, p in puntos if r >= mejor - 0.005 and r >= umbral] if len(puntos) == 1 or puntos[1][0] < mejor - 0.04 \
        else [p for r, p in puntos if r == mejor]


_ART_UAO_OMITIR = {"5", "6", "9", "12", "21", "22"}   # antiguos (hasta 2017), excesos de créditos, reglas


def numero_articulo(token: str, anterior: int) -> int:
    """Número de artículo leído por OCR, donde el ordinal "o" se confunde con 0 o 6 ("1o"->"10", "2oo"->"200",
    "6o"->"66", "fO"->10). Los artículos van en orden: se elige la lectura más pequeña mayor que el anterior."""
    num = token.lower().replace("f", "1").replace("l", "1").replace("o", "0")
    cands = sorted({int(num[:k]) for k in range(1, len(num) + 1) if num[:k].isdigit()})
    mayores = [c for c in cands if c > anterior]
    return mayores[0] if mayores else cands[-1]


def uao(ruta: Path, cruz: Cruzador, **_) -> list[dict]:
    """Resolución del Consejo Superior por artículos: 2 (nuevos, diurno presencial), 4 (nuevos, nocturno;
    respaldo), 7 contaduría (nuevos), 8 crédito modalidad híbrida, 10/13 virtual (total | semestre |
    crédito -> semestre), 11 tecnológico presencial/híbrido (valor único en el texto), 14-19 posgrado
    (semestral o por crédito). Artículos de estudiantes antiguos y de excesos de créditos se omiten."""
    from .extraer import paginas_layout

    if Path(ruta).suffix.lower() != ".pdf":
        return []
    textos = paginas_layout(ruta)
    if "matricula" not in plano(" ".join(textos[:1])):
        return []
    # resolución solo de programas virtuales (p. ej. la 2026 "...programas virtuales de pregrado profesional y tecnológico")
    doc_virtual = bool(re.search(r"programas virtuales|modalidad virtual", plano(" ".join(textos[:1]))[:3000])) and \
        "presencial" not in plano(" ".join(textos[:1]))[:1500]
    filas = []
    art, credito_seccion = "", False
    for npag, txt in enumerate(textos, start=1):
        previa = ""
        for linea in txt.splitlines():
            pl = _plano_ocr(linea)
            # "ARTÍCULO 40:", "ARúCULO 11.:", "lnúCULO fO"; a veces el número va en el renglón anterior ("20:")
            ma = re.match(r"^\W*\w{0,5}[uú]?culo\s*([0-9fl][0-9o]{0,2})", plano(linea))
            if not ma and re.match(r"^\W*\w{0,5}[uú]?culo\b", plano(linea)):
                ma = re.match(r"^\s*(\d[0-9o]?)\s*[°º]?\s*:?\s*$", previa)
            previa = linea
            if ma:
                art = str(numero_articulo(ma.group(1), int(art or 0)))
                credito_seccion = False
                if art == "11":   # tecnológico presencial e híbrido: valor único en el texto
                    seg = " ".join(txt.splitlines())
                    mv = re.search(r"fijar el valor de \$\s*([\d.,\s]+?),oo", seg, flags=re.I)
                    v = dinero(mv.group(1).replace(" ", "."), minimo=1_000_000) if mv else []
                    if v:
                        for p in cruz.programas:
                            if _nivel(p) == "tecnologico" and "virtual" not in plano(p.modalidad):
                                filas.append(_fila(p, v[0], "Semestral", npag, "adaptador_uao_tecnologico_valor_unico",
                                                   mv.group(0)))
                continue
            if art in _ART_UAO_OMITIR or not art:
                continue
            if re.search(r"valor (?:de un |del? )?cr[eé]?d", pl) and "total" not in pl and "semestre" not in pl:
                credito_seccion = True
            vals = dinero(linea.replace("s", "5").replace("B.", "8.").replace("t.", "7."), minimo=100_000)
            vals = [v for v in vals if v < 120_000_000]
            if not vals:
                continue
            cuerpo = re.split(r"\s{2,}[$sgdq(4*]?\s*\d|\s\$\s", linea.strip(), maxsplit=1)[0]
            modal = "virtual" if re.search(r"virtu", pl) else "hibrida" if re.search(r"h[ií]brid", pl) else "presencial"
            nombre = re.sub(r"\((?:modalidad|presencial)[^)]*\)?|\b(?:presenci\w*|virtu\w*|h[ií]brid\w*|viltua)\b", " ",
                            cuerpo, flags=re.I).strip(" -|.")
            if len(nombre) < 4:
                continue
            pn = _plano_ocr(nombre)
            nivel = ("especializacion" if re.search(r"ializacion|^e[sd]?[pdo]?ec", pn) or art in {"14", "15", "16"}
                     else "maestria" if "aestr" in pn or art in {"17", "18", "19"}
                     else "tecnologico" if art == "13" or re.match(r"\W*\S{0,3}ecnolog", pn) else "universitario")
            if modal == "presencial" and doc_virtual and not re.search(r"presencial", pl):
                modal = "virtual"   # documento solo de programas virtuales
            if len(vals) >= 3 and vals[0] > vals[1] > vals[2] and vals[2] < 2_000_000 and vals[1] >= 1_000_000:
                valor, unidad = vals[1], "Semestral"            # total | semestre | crédito (cualquier artículo)
            elif credito_seccion or art == "8" or (len(vals) == 1 and vals[0] < 2_000_000):
                valor, unidad = vals[-1], "Credito"
            else:
                valor, unidad = vals[0], "Semestral"
            if unidad == "Semestral" and valor < 1_000_000:
                continue
            cands = [p for p in cruz.programas if _nivel(p) == nivel]
            if art in {"10", "13", "19"} or modal == "virtual":
                cands = [p for p in cands if "virtual" in plano(p.modalidad)] or cands
            else:
                cands = [p for p in cands if modal[:4] in plano(p.modalidad)] or cands
            if art == "7" and "nuevos" not in pl:
                continue
            elegidos = _cruce_difuso(cruz, nombre, cands)
            coh = "nuevos" if art in {"2", "7"} else ""   # el artículo 4 (nocturno) queda como respaldo
            for p in elegidos:
                filas.append(_fila(p, valor, unidad, npag, f"adaptador_uao_art{art}", linea.strip(), cohorte=coh))
    return filas + homonimos_uao(filas, cruz)


def homonimos_uao(filas: list[dict], cruz: Cruzador) -> list[dict]:
    """La resolución fija que un programa en modalidad híbrida (y la dual) vale lo mismo que el mismo programa
    presencial. En posgrado, la versión virtual sin tabla propia toma el valor del homónimo (criterio de la base).
    En pregrado virtual no: tiene tabla y precio propios."""
    con_precio = {f["ID_PRGRM"] for f in filas}
    por_id = {p.id_prgrm: p for p in cruz.programas}
    origen: dict[tuple[str, str], dict] = {}
    for f in filas:
        p = por_id.get(f["ID_PRGRM"])
        if p and "presencial" in plano(p.modalidad) and "virtual" not in plano(p.modalidad):
            origen.setdefault((plano(p.nombre), _nivel(p)), f)
    extra = []
    for p in cruz.programas:
        if p.id_prgrm in con_precio:
            continue
        m = plano(p.modalidad)
        f = origen.get((plano(p.nombre), _nivel(p)))
        if not f:
            continue
        aplica = re.search(r"hibrid|dual", m) or (_posgrado(p) and "virtual" in m)
        if aplica:
            extra.append({**f, "ID_PRGRM": p.id_prgrm, "CRUCE": f"{f['CRUCE']}_homonimo_{m.split()[0]}"})
    return extra


# ------------------------------------------------------------ 1114 Surcolombiana (USCO)

def usco(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
    """Certificación anual "Derechos pecuniarios: normas y valores" (Grupo de Liquidación):
    - pregrado: MATRÍCULA MÁXIMA PROYECTADA por programa (nombre, código SNIES, valor), por sede y jornada.
      La matrícula de cada estudiante sale del modelo de liquidación (Acuerdo 050 de 2015); la máxima es la
      tarifa plena. Un mismo código en varias sedes o jornadas queda como segmentos (se toma la mayor).
    - posgrado (Acuerdo de enero del año): valor en SMMLV de base propia, código SNIES y valor de matrícula.
    El texto de PyMuPDF pone cada celda en su línea: nombre…, [SMMLV], código, valor, "$"."""
    pags = paginas or []
    filas = []
    for npag, t in enumerate(pags, start=1):
        pl = plano(" ".join(t.split()))
        pregrado = "matricula maxima" in pl or "maxima proyectada" in pl or ("maxima" in pl and "proyectada" in pl)
        posgrado = "postgrado" in pl and "smmlv" in pl and "codigo" in pl and "valor matricula" in pl
        if not (pregrado or posgrado):
            continue
        sede, nombre, unidades, codigo = "Neiva", [], None, None
        for linea in t.splitlines():
            lin = linea.strip()
            pll = plano(lin)
            if not lin or set(lin) <= set("$ "):
                continue
            ms = re.match(r"^sede\s*:\s*(.+)$", lin, re.I)
            if ms:
                sede, nombre = ms.group(1).strip().title(), []
                continue
            if posgrado and re.fullmatch(r"\d{1,2},\d{1,2}", lin):
                unidades = float(lin.replace(",", "."))
                continue
            if re.fullmatch(r"\d{2,6}", lin):
                codigo = int(lin)
                continue
            v = dinero(lin, minimo=100_000, maximo=100_000_000) if re.fullmatch(r"[\d.\s$]+", lin) else []
            if v and codigo is not None:
                prog = cruz.por_snies.get(codigo)
                nom = " ".join(nombre)
                if prog:
                    jornada = "nocturna" if "nocturna" in plano(nom) else "diurna" if "diurna" in plano(nom) else ""
                    txt = f"{nom} | SNIES {codigo} | sede {sede}" + (f" | {unidades:g} SMMLV" if unidades else "")
                    f = _fila(prog, v[0], "Semestral", npag, "adaptador_usco_snies_" + ("posgrado" if posgrado else "pregrado"), txt)
                    if not posgrado:
                        f.update(TIPO_TARIFA="MAXIMA_LIQUIDACION", SEGMENTO=f"{sede} {jornada}".strip())
                    filas.append(f)
                nombre, unidades, codigo = [], None, None
                continue
            if re.search(r"[a-z]", pll) and not re.search(r"codig|snies|matricula|maxima|proyectada|smmlv|vigencia|"
                                                         r"programa|fuente|neiva,|acuerdo|^valor|^en$|^de |^del \d", pll):
                nombre.append(lin)
    # un solo segmento por programa no es tarifa diferenciada: se deja sin segmento
    por_prog: dict[int, set] = {}
    for f in filas:
        if f.get("SEGMENTO"):
            por_prog.setdefault(f["ID_PRGRM"], set()).add(f["SEGMENTO"])
    for f in filas:
        if f.get("SEGMENTO") and len(por_prog[f["ID_PRGRM"]]) == 1:
            f["SEGMENTO"] = ""
    return filas


# ------------------------------------------------- tablas por estrato (públicas)

_RE_ESTRATO = re.compile(r"\bestratos?\s+([1-6](?:\s*(?:,|y|a|al|-)\s*[1-6](?!\d))*)(?!\d)"
                         r"(\s*(?:o\s+mas|en\s+adelante|o\s+superior(?:es)?))?")
_RE_SMMLV = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:smmlv|s\.m\.m\.l\.v|salarios? minimos?)")


def _bajo(t: str) -> str:
    """Minúsculas sin tildes, conservando la puntuación (plano() borra las comas decimales)."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(t or "")) if not unicodedata.combining(c)).lower()


def segmentos_estrato(paginas: list[str], anio: int | None = None) -> list[tuple[str, float, str]]:
    """Tabla de matrícula por estrato: [(segmento, valor en pesos, texto)]. Lee renglones como
    "Estrato 1 y 2 ... $ 850.000" o "Estrato 4 ... 1,5 SMMLV"; los valores en salarios mínimos se
    convierten con el SMMLV del año (si aún no está decretado, el renglón se omite)."""
    from .tarifas import en_pesos

    anio = anio or _ext.ANIO
    out, vistos = [], set()
    for linea in _texto(paginas).splitlines():
        low = _bajo(linea)
        m = _RE_ESTRATO.search(low)
        if not m:
            continue
        seg = "Estrato " + re.sub(r"\s+", " ", m.group(1)).strip() + (" o más" if m.group(2) else "")
        resto = low[m.end():]
        ms = _RE_SMMLV.search(resto)
        if ms:
            v = en_pesos(float(ms.group(1).replace(",", ".")), anio)
        else:
            vs = dinero(resto)
            v = max(vs) if vs else None
        if v and seg not in vistos:
            vistos.add(seg)
            out.append((seg, float(v), linea.strip()))
    return out


def por_estrato(niveles: tuple[str, ...] = ("universitario", "tecnologico", "tecnico")):
    """Adaptador para un acto con UNA tabla de matrícula por estrato que rige para todos los programas de
    esos niveles (frecuente en públicas): cada programa recibe un renglón por estrato y el consolidado
    toma la tarifa plena (el estrato más alto)."""
    def adaptador(ruta: Path, cruz: Cruzador, paginas: list[str] | None = None, **_) -> list[dict]:
        segs = segmentos_estrato(paginas or [])
        if len(segs) < 2:
            return []
        filas = []
        for prog in cruz.programas:
            if _nivel(prog) not in niveles:
                continue
            for seg, v, txt in segs:
                f = _fila(prog, v, "Semestral", None, "adaptador_tabla_estrato", txt)
                f.update(TIPO_TARIFA="ESTRATO", SEGMENTO=seg)
                filas.append(f)
        return filas
    return adaptador


ADAPTADORES_INST = {
    "2811": escuelaing, "2813": eia, "4702": fessanjose, "4710": tecmd, "2704": cesa, "2712": konrad,
    "2720": juandecastellanos, "2744": cesmag, "2728": areandina, "5802": ecci, "2709": sanmartin,
    "1825": uam, "1812": medellin, "1710": upb, "1830": uao, "1114": usco,
}
EXCLUSIVOS = set(ADAPTADORES_INST)

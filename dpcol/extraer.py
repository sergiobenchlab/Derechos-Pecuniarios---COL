"""Extracción de precios de matrícula desde los actos/tablas validados.

Dos estrategias, en orden:
  1. Tablas (PDF con capa de texto, vía pdfplumber): cada fila se cruza con
     los programas de la institución por código SNIES (si la tabla lo trae) o
     por nombre. Se descartan columnas de matrícula extraordinaria,
     descuentos, año anterior, incrementos e inscripción.
  2. Líneas de texto (sirve para OCR): "Nombre del programa  $ 20.511.000".
     Se ignoran líneas de descuento/neto/total/inscripción.

Cada precio queda con archivo, página, método, tipo de cruce y el texto de la
fila, para auditoría. No reemplaza nada: produce un staging que luego pasa
por el normalizador.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

from .io import a_numero, parsear_numero

_RE_MONTO = re.compile(r"\$?\s*\d{1,3}(?:['’]\d{3})?(?:[.,]\d{3})+(?:,\d{1,2})?(?![\d.,]*\d)")
ANIO = 2026  # año objetivo de los precios; lo fija fijar_anio() (dpcol.extraccion.correr)


def _rx_excluir_col(anio: int) -> re.Pattern:
    return re.compile(r"extraordinari|descuento|anterior|incremento|variaci|%|inscripci|reserva|neto|"
                      rf"{anio - 2}|{anio - 1}|seguro|carne")


_EXCLUIR_COL = _rx_excluir_col(ANIO)


def fijar_anio(anio: int) -> None:
    """Cambia el año objetivo: columnas de años anteriores se excluyen y la del año se prioriza."""
    global ANIO, _EXCLUIR_COL
    ANIO = int(anio)
    _EXCLUIR_COL = _rx_excluir_col(ANIO)
_EXCLUIR_LINEA = re.compile(r"^\W*(\(-\)|descuento|neto|total|subtotal|inscripci|derechos? de grado|seguro|carne|certificad|"
                            r"duplicad|supletori|habilitaci|validaci|homologaci|curso|examen|multa|reingreso)")
_STOP = {"programa", "de", "del", "la", "las", "los", "el", "en", "y", "e", "a", "con", "para", "por", "profesional",
         "universitario", "modalidad", "presencial", "virtual", "distancia"}
_RUIDO_FIJO = {"pregrado", "posgrado", "postgrado", "ciclos", "ciclo", "propedeutico", "propedeuticos", "tradicional",
               "dual", "nocturna", "diurna", "jornada", "sede", "seccional", "bogota", "d", "c", "dc", "nivel",
               "formacion", "metodologia"}
_NIVELES = re.compile(r"^(especializacion|maestria|doctorado|tecnologia|tecnico profesional|tecnico|licenciatura)( en)? ")


def plano(t) -> str:
    t = unicodedata.normalize("NFKD", str(t or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", t)).strip()


def clave_nombre(t) -> str:
    return " ".join(w for w in plano(t).split() if w not in _STOP)


def montos(texto, escala: int = 1) -> list[float]:
    # el apóstrofo de millones ("8'450.000") se quita antes de interpretar separadores
    texto = _RE_ESPACIO_CIFRA.sub(r"\1\2", str(texto or ""))  # OCR: "$ 5 .351.100" -> "$ 5.351.100"
    vals = [parsear_numero(re.sub(r"['’]", ".", m.group(0))) for m in _RE_MONTO.finditer(texto)]
    if escala != 1:
        vals = [v * escala if v == v and 1_000 <= v < 1_000_000 else v for v in vals]
    return [v for v in vals if v == v and 50_000 <= v <= 400_000_000]


_RE_ESPACIO_CIFRA = re.compile(r"(\d)\s+([.,]\d{3}(?:[.,]\d{3})*(?!\d))")
_RE_PCT = re.compile(r"(\d{1,2}(?:[.,]\d{1,2})?)\s*%")
_RE_MILES = re.compile(r"miles de pesos|valores? en miles|cifras en miles|\(en miles\)|\$\s*miles")


def escala_documento(paginas: list[str]) -> int:
    """1000 si el documento expresa valores en miles de pesos (p. ej. La Salle, Externado)."""
    t = plano(" ".join(paginas[:3]))
    if _RE_MILES.search(t):
        return 1000
    # sin aviso explícito: casi todos los montos con un solo grupo de miles y ninguno en millones
    cortos = len(re.findall(r"(?<![\d.,])\d{1,2}[.,]\d{3}(?![\d.,]*\d)", " ".join(paginas)))
    largos = len(re.findall(r"\d{1,3}(?:[.,]\d{3}){2,}", " ".join(paginas)))
    return 1000 if cortos >= 30 and largos <= cortos * 0.05 else 1


@dataclass
class Programa:
    id_prgrm: int
    codigo_snies: int | None
    nombre: str
    municipio: str = ""
    modalidad: str = ""
    nivel: str = ""
    clave: str = field(init=False)

    def __post_init__(self):
        self.clave = clave_nombre(self.nombre)


class Cruzador:
    """Cruza filas/lineas con los programas de una institución."""

    def __init__(self, programas: list[Programa]):
        self.programas = programas
        self.por_snies = {p.codigo_snies: p for p in programas if p.codigo_snies}
        self.por_clave: dict[str, list[Programa]] = {}
        for p in programas:
            self.por_clave.setdefault(p.clave, []).append(p)
        # ruido: municipios de la institución + palabras de nivel/modalidad que algunas tablas anteponen
        self.ruido = {w for p in programas for w in plano(p.municipio).split() if len(w) > 2} | _RUIDO_FIJO
        self.por_limpia: dict[str, list[Programa]] = {}
        for p in programas:
            self.por_limpia.setdefault(self._limpia(p.clave), []).append(p)

    def _limpia(self, clave: str) -> str:
        return " ".join(w for w in clave.split() if w not in self.ruido)

    def por_codigo(self, celdas: list[str]) -> Programa | None:
        for c in celdas:
            s = re.sub(r"\D", "", str(c or ""))
            if 2 <= len(s) <= 6 and s == str(c or "").strip() and int(s) in self.por_snies:
                return self.por_snies[int(s)]
        return None

    def por_nombre(self, texto: str, contexto: str = "") -> tuple[list[Programa], str]:
        k = clave_nombre(texto)
        if not k or len(k) < 4:
            return [], ""
        cands = self.por_clave.get(k)
        tipo = "nombre_exacto"
        if not cands:
            # sin prefijo de nivel ("especializacion en X" vs "X")
            k2 = _NIVELES.sub("", k)
            cands = [p for p in self.programas if _NIVELES.sub("", p.clave) == k2 and len(k2) > 5]
            tipo = "nombre_sin_nivel"
        if not cands:
            # sin prefijos de nivel/modalidad ni ciudad: "PREGRADO CICLOS PRESENCIAL ... BARRANQUILLA"
            kl = self._limpia(k)
            if len(kl) >= 6:
                cands = self.por_limpia.get(kl)
                tipo = "nombre_limpio"
                if not cands and len(kl) >= 15:
                    # nombre truncado en la tabla: prefijo único de un programa
                    pref = [p for kk, ps in self.por_limpia.items() if kk.startswith(kl) for p in ps]
                    if pref and len({self._limpia(p.clave) for p in pref}) == 1:
                        cands, tipo = pref, "nombre_prefijo"
        if not cands:
            mejores = sorted(((SequenceMatcher(None, k, p.clave).ratio(), p) for p in self.programas),
                             key=lambda x: -x[0])
            if mejores and mejores[0][0] >= 0.94 and (len(mejores) == 1 or mejores[1][0] < mejores[0][0] - 0.03):
                cands = [mejores[0][1]]
                tipo = "nombre_aproximado"
        if cands and len(cands) > 1 and contexto:
            ctx = plano(contexto)
            filtrados = [p for p in cands if (p.municipio and plano(p.municipio) in ctx)]
            if filtrados:
                cands = filtrados
                tipo += "+municipio"
        if cands and len(cands) > 1:
            tipo += "_multiple"
        return cands or [], tipo


def _unidad(texto: str) -> str:
    t = plano(texto)
    if re.search(r"valor (del )?credito|por credito", t):
        return "Credito"
    if re.search(r"\banual\b|por ano|valor anual", t):
        return "Anual"
    return "Semestral"


def _columnas_validas(encabezados: list[str]) -> list[int]:
    validas = [i for i, h in enumerate(encabezados) if not _EXCLUIR_COL.search(plano(h))]
    con_anio = [i for i in validas if str(ANIO) in encabezados[i]]
    return con_anio or validas


def _procesar_tabla(tabla: list[list], npag: int, cruz: Cruzador, metodo: str) -> list[dict]:
    """Filas de una tabla (PDF o XLSX) -> precios cruzados con programas."""
    filas = []
    if not tabla:
        return filas
    ncol = max(len(r) for r in tabla)
    if ncol < 2:
        return filas
    enc = [""] * ncol
    cuerpo = []
    for r in tabla:
        r = [(str(c) if c is not None else "").replace("\n", " ").strip() for c in r] + [""] * (ncol - len(r))
        if not any(montos(c) for c in r):
            enc = [(enc[i] + " " + r[i]).strip()[-200:] for i in range(ncol)]
        else:
            cuerpo.append(r)
    # encabezados combinados: la celda vacía hereda el texto de la izquierda
    enc_ext = list(enc)
    for i in range(1, ncol):
        if not enc_ext[i] and enc_ext[i - 1]:
            enc_ext[i] = enc_ext[i - 1]
    validas = _columnas_validas(enc_ext)
    for r in cuerpo:
        if _EXCLUIR_LINEA.search(plano(" ".join(r[:2]))):
            continue
        cols_monto = [i for i, c in enumerate(r) if montos(c)]
        if not cols_monto:
            continue
        buenas = [i for i in cols_monto if i in validas] or cols_monto[:1]
        valor = montos(r[buenas[0]])[0]
        if len(cols_monto) == 1 and str(ANIO) not in enc_ext[buenas[0]]:
            # fila "valor año anterior | % incremento" sin columna del año: se calcula
            v2 = _valor_linea(" | ".join(r), [valor])
            if v2 != valor:
                valor = v2
        prog = cruz.por_codigo(r)
        if prog:
            cands, tipo = [prog], "codigo_snies"
        else:
            texto = " ".join(c for i, c in enumerate(r) if i not in cols_monto and not montos(c))
            nombre = max((c for i, c in enumerate(r) if i < cols_monto[0]), key=len, default="")
            cands, tipo = cruz.por_nombre(nombre, contexto=texto)
        if not cands:
            continue
        for p in cands:
            filas.append({"ID_PRGRM": p.id_prgrm, "PRC": valor, "PRD_PRC": _unidad(enc_ext[buenas[0]]),
                          "PAGINA": npag, "METODO": metodo, "CRUCE": tipo,
                          "ENCABEZADO": enc_ext[buenas[0]][:80], "TEXTO_FILA": " | ".join(r)[:300]})
    return filas


def extraer_tablas(pdf_path: Path, cruz: Cruzador) -> list[dict]:
    import pdfplumber

    filas = []
    with pdfplumber.open(pdf_path) as pdf:
        for npag, pg in enumerate(pdf.pages, start=1):
            for tabla in pg.extract_tables() or []:
                filas += _procesar_tabla(tabla, npag, cruz, "tabla")
    return filas


def _celda_xlsx(v) -> str:
    """Números de Excel >= 50.000 se presentan como monto para que montos() los reconozca."""
    if isinstance(v, (int, float)) and v == v and not isinstance(v, bool):
        if 50_000 <= v <= 400_000_000:
            return "$ " + f"{int(round(v)):,}".replace(",", ".")
        return str(int(v)) if float(v).is_integer() else str(v)
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def extraer_xlsx(ruta: Path, cruz: Cruzador) -> list[dict]:
    filas = []
    hojas = pd.read_excel(ruta, sheet_name=None, header=None, dtype=object)
    for nh, (nombre, df) in enumerate(hojas.items(), start=1):
        tabla = [[_celda_xlsx(v) for v in fila] for fila in df.itertuples(index=False)]
        filas += _procesar_tabla(tabla, nh, cruz, "xlsx")
    return filas


_RE_SECCION_CREDITO = re.compile(r"valor\s+(?:del?\s+)?credito|por credito")
_RE_SECCION_SEMESTRE = re.compile(r"valor\s+(?:del?\s+)?semestre|valor\s+matricula|matricula\s+semestral|valor\s+20\d\d")
_RE_DOLAR_OCR = re.compile(r"(?<![\d$.,])5(\d{1,3}(?:\.\d{3}){1,2})(?![\d.,]*\d)")


def _corregir_dolar_ocr(linea: str, doc_usa_dolar: bool) -> str:
    """OCR: '$15.858.000' leído como '515.858.000'. Solo si el documento usa '$'
    y la línea no tiene ningún '$'."""
    if doc_usa_dolar and "$" not in linea:
        return _RE_DOLAR_OCR.sub(lambda m: "$" + m.group(1), linea)
    return linea


def _limpiar_nombre(nombre: str) -> str:
    # quita números sueltos al final (créditos o semestres antes del valor), códigos internos al inicio
    # ("PO013 Psiquiatría", "PO0I! Ginecología": letras + dígitos, con ruido de OCR) y signos
    nombre = re.sub(r"^\W*[A-Z]{1,3}[0-9OIl!]{2,5}\W+(?=[A-ZÁÉÍÓÚÑ])", "", nombre.strip())
    return re.sub(r"(?:\s+\d{1,3}){1,2}\s*$", "", nombre.strip(" |:-$\t—")).strip()


_RE_FILA_SEMESTRE = re.compile(r"(?:semestres?\s*)?(?:[ivx]{1,5}|\d{1,2})(?:\s+(?:al?\s+)?(?:[ivx]{1,5}|\d{1,2}))?(?:\s*semestres?)?")
_RE_COHORTE_NUEVOS = re.compile(r"a partir del?\s*(?:ano\s*)?20\d\d|estudiantes? nuevos|nuevo ingreso|primer ingreso")
_RE_COHORTE_ANTIGUOS = re.compile(r"hasta el\s*(?:ano\s*)?20\d\d|durante el\s*(?:ano\s*)?20\d\d|antiguos")


def columnas_anio_previo_y_objetivo(texto: str) -> bool:
    """La página tiene encabezado con el año anterior y el objetivo, en ese orden ("2026 ($) 2027 ($)")."""
    # encabezado de columnas, no un párrafo: los dos años pegados ("2026 2027", "Año 2026 | Año 2027") o separados
    # solo por un rótulo de columna ("Valor promedio por programa 2026 ($)\nValor promedio por programa 2027 ($)")
    a, b = ANIO - 1, ANIO
    return bool(re.search(rf"\b{a}\b\W{{0,12}}(?:a[ñn]o\W{{0,3}})?\b{b}\b", texto or "", re.I)
                or re.search(rf"\b{a}\s*\(\$\)[^.;]{{0,90}}?\b{b}\s*\(\$\)", texto or ""))


def _valor_linea(linea: str, vals: list[float], columnas_anio: bool = False) -> float:
    """Elige el valor del año objetivo en una línea con varios montos.
    'valor 2025 | 5,51% | valor 2026' -> el monto después del último %; si no hay
    monto después, el mayor entre pares con razón 1,00-1,20 (valor incrementado).
    Sin %: si la página tiene columnas "año anterior | año objetivo", el segundo valor
    cuando es un incremento razonable del primero."""
    if "%" not in linea and columnas_anio and len(vals) >= 2 and 1.0 < vals[1] / vals[0] <= 1.25:
        return vals[1]
    if "%" in linea:
        cola = linea[linea.rfind("%") + 1:]
        despues = montos(cola)
        if despues and len(vals) >= 2:
            return despues[0]
        if len(vals) >= 2:
            a, b = vals[0], vals[1]
            if b > a and 1.0 < b / a <= 1.2:
                return b
        if len(vals) == 1 and not despues:
            # "PROGRAMA | $ 7.951.400 | 5,51%": valor del año anterior + incremento que fija el acto
            pct = incremento_linea(linea)
            if pct is not None:
                return round(vals[0] * (1 + pct), -2)
    return vals[0]


def incremento_linea(linea: str) -> float | None:
    """Porcentaje de incremento (0-20 %) que sigue al único monto de la línea."""
    ms = list(_RE_MONTO.finditer(_RE_ESPACIO_CIFRA.sub(r"\1\2", linea)))
    if not ms:
        return None
    m = _RE_PCT.search(_RE_ESPACIO_CIFRA.sub(r"\1\2", linea)[ms[-1].end():])
    if not m:
        return None
    v = parsear_numero(m.group(1).replace(",", "."))
    return v / 100 if v == v and 0 < v <= 20 else None


def extraer_lineas(paginas: list[str], cruz: Cruzador, metodo: str = "lineas") -> list[dict]:
    filas = []
    unidad_doc = _unidad(" ".join(paginas[:2]))
    usa_dolar = sum(p.count("$") for p in paginas) >= 3
    escala = escala_documento(paginas)
    for npag, txt in enumerate(paginas, start=1):
        lineas = [_RE_ESPACIO_CIFRA.sub(r"\1\2", _corregir_dolar_ocr(l, usa_dolar)) for l in txt.splitlines()]
        col_anio = columnas_anio_previo_y_objetivo(txt)
        previa = ""
        unidad = unidad_doc
        encabezado_prog: list[Programa] = []   # último programa visto como encabezado (sin montos)
        filas_encabezado = 0
        semestre_suelto = -10                  # índice de la última línea que es solo un semestre ("I", "II")
        for k, linea in enumerate(lineas):
            lp = plano(linea)
            vals = montos(linea, escala)
            if not vals:
                if _RE_SECCION_CREDITO.search(lp):
                    unidad = "Credito"
                elif _RE_SECCION_SEMESTRE.search(lp):
                    unidad = "Semestral"
                if encabezado_prog and lp and _RE_FILA_SEMESTRE.fullmatch(lp):
                    semestre_suelto = k
                elif len(lp) > 5:
                    c_enc, t_enc = cruz.por_nombre(_limpiar_nombre(linea))
                    if c_enc and "aproximado" not in t_enc:
                        encabezado_prog, filas_encabezado, semestre_suelto = c_enc, 0, -10
                previa = linea if len(linea.strip()) > 3 else previa
                continue
            if _EXCLUIR_LINEA.search(lp):
                continue
            ms = list(_RE_MONTO.finditer(linea))
            antes = linea[: ms[0].start()]
            fila_vertical = encabezado_prog and not plano(antes) and 0 < k - semestre_suelto <= 2
            if fila_vertical:
                semestre_suelto = -10   # solo el primer monto tras el semestre (2026-1)
            if encabezado_prog and (fila_vertical or (plano(antes) and _RE_FILA_SEMESTRE.fullmatch(plano(antes)))):
                # fila por semestre bajo el encabezado del programa (El Bosque: "I $ 23.995.000 5,40% $ 23.995.000")
                filas_encabezado += 1
                valor = _valor_linea(linea, vals, col_anio)
                for p in encabezado_prog:
                    filas.append({"ID_PRGRM": p.id_prgrm, "PRC": valor, "PRD_PRC": unidad, "PAGINA": npag,
                                  "METODO": metodo + ("_miles" if escala != 1 else ""), "CRUCE": "nombre_encabezado",
                                  "ENCABEZADO": "", "COHORTE": "nuevos" if filas_encabezado == 1 else "antiguos",
                                  "TEXTO_FILA": linea.strip()[:300]})
                continue
            # código SNIES dentro de la línea ("21267 | INGENIERIA CIVIL D 6,651,000")
            prog = cruz.por_codigo(re.findall(r"(?<![\d.,])\d{3,6}(?![\d.,])", antes))
            if prog:
                cands, tipo = [prog], "codigo_snies_linea"
            else:
                nombre = _limpiar_nombre(antes)
                nombre = re.sub(r"\b(admitidos?|a partir|hasta|durante)\b.*$", "", nombre, flags=re.I).strip() or nombre
                siguiente = lineas[k + 1] if k + 1 < len(lineas) else ""
                if len(clave_nombre(nombre)) < 4:
                    # el nombre quedó en la línea inmediatamente anterior; no se usa si las cifras
                    # vienen en columnas separadas (varias líneas seguidas con solo montos)
                    anterior = lineas[k - 1] if k > 0 else ""
                    solo_monto = lambda l: bool(montos(l, escala)) and len(clave_nombre(_RE_MONTO.sub("", l))) < 4
                    if anterior and not montos(anterior, escala) and not solo_monto(siguiente):
                        nombre = _limpiar_nombre(anterior)
                    else:
                        nombre = ""
                cands, tipo = cruz.por_nombre(nombre)
                if (not cands or tipo == "nombre_aproximado") and siguiente and not montos(siguiente, escala) and len(siguiente.strip()) < 60:
                    c2, t2 = cruz.por_nombre(nombre + " " + siguiente.strip())  # nombre partido en dos líneas
                    if c2 and (not cands or "exacto" in t2):
                        cands, tipo = c2, t2 + "+continuacion"
            if not cands:
                continue
            cohorte = "nuevos" if _RE_COHORTE_NUEVOS.search(lp) else "antiguos" if _RE_COHORTE_ANTIGUOS.search(lp) else ""
            valor = _valor_linea(linea, vals, col_anio)
            for p in cands:
                filas.append({"ID_PRGRM": p.id_prgrm, "PRC": valor, "PRD_PRC": unidad, "PAGINA": npag,
                              "METODO": metodo + ("_miles" if escala != 1 else ""), "CRUCE": tipo, "ENCABEZADO": "",
                              "COHORTE": cohorte, "TEXTO_FILA": linea.strip()[:300]})
            previa = ""
    return filas


def paginas_layout(pdf_path: Path) -> list[str]:
    """Texto por página respetando la posición horizontal: en tablas sin bordes,
    el nombre del programa y sus valores quedan en la misma línea."""
    import pdfplumber

    with pdfplumber.open(pdf_path) as pdf:
        return [pg.extract_text(layout=True) or "" for pg in pdf.pages]


_RE_TITULO_MQ = re.compile(r"medico[s]?\s*(?:y\s*)?quirurgic|especialidades medic")
_RE_TITULO_TODOS = re.compile(r"todos los programas|para todos los programas|por estudiante para todos")


def extraer_valor_unico(paginas: list[str], cruz: Cruzador) -> list[dict]:
    """Actos que fijan un solo valor de matrícula para un grupo de programas:
    p. ej. Rosario Acuerdo 325 (especialidades médico-quirúrgicas: 'Matrícula $21.855.000')
    o un valor por estudiante para todos los programas. Se asigna a los programas
    del grupo; los que reciban precio por otra vía tienen prioridad en consolidar()."""
    todo = "\n".join(paginas)
    titulo = plano(todo[:2500])
    if _RE_TITULO_MQ.search(titulo):
        grupo = [p for p in cruz.programas if re.search(r"medico", plano(p.nivel))]
        etiqueta = "valor_unico_mq"
    elif _RE_TITULO_TODOS.search(plano(todo)):
        grupo = list(cruz.programas)
        etiqueta = "valor_unico_todos"
    else:
        return []
    vals = set()
    pag_val, txt_val = None, ""
    for npag, txt in enumerate(paginas, start=1):
        for linea in txt.splitlines():
            lp = plano(linea)
            if re.search(r"\bmatricula\b|valor de la matricula", lp) and not _EXCLUIR_LINEA.search(lp) \
                    and not re.search(r"credito|exceso|incomplet|adicional|extraordinari", lp):
                v = [x for x in montos(linea) if x >= 500_000]
                if v:
                    vals.add(round(v[0], -3))
                    pag_val, txt_val = pag_val or npag, txt_val or linea.strip()
    if len(vals) != 1 or not grupo:
        return []
    valor = vals.pop()
    return [{"ID_PRGRM": p.id_prgrm, "PRC": valor, "PRD_PRC": "Semestral", "PAGINA": pag_val, "METODO": "valor_unico",
             "CRUCE": etiqueta, "ENCABEZADO": "", "TEXTO_FILA": txt_val[:300]} for p in grupo]


def programas_institucion(base: pd.DataFrame, codigo_padre: str) -> list[Programa]:
    b = base.copy()
    b.columns = [str(c).strip() for c in b.columns]
    b = b[a_numero(b["CÓDIGO_INSTITUCIÓN_PADRE"]).astype("Int64").astype(str) == str(codigo_padre)]
    out = []
    for _, r in b.iterrows():
        cs = parsear_numero(r.get("CÓDIGO_SNIES_DEL_PROGRAMA"))
        idp = parsear_numero(r.get("ID_PRGRM"))
        if idp != idp:
            continue
        out.append(Programa(int(idp), int(cs) if cs == cs else None, str(r.get("NOMBRE_DEL_PROGRAMA") or ""),
                            str(r.get("MUNICIPIO_OFERTA_PROGRAMA") or ""), str(r.get("MODALIDAD") or ""),
                            str(r.get("NIVEL_DE_FORMACIÓN") or "")))
    return out


def consolidar(filas: list[dict]) -> pd.DataFrame:
    """Una fila por programa. Prioriza cruce por código y método tabla; si un
    programa recibe precios distintos se marca CONFLICTO y se toma el más frecuente."""
    if not filas:
        return pd.DataFrame()
    df = pd.DataFrame(filas)
    prio = {"codigo_snies": 0, "codigo_snies_linea": 0, "nombre_encabezado": 1}
    df["_p"] = df["CRUCE"].map(lambda c: prio.get(c, 0 if c.startswith("adaptador") else
                                         3 if c.startswith("valor_unico") else
                                         1 if "exacto" in c and "multiple" not in c else 2))
    df["_m"] = (~df["METODO"].isin(["tabla", "xlsx"])).astype(int)
    coh = df["COHORTE"] if "COHORTE" in df else pd.Series("", index=df.index)
    df["_c"] = coh.fillna("").map({"nuevos": 0, "": 1, "antiguos": 2})
    seg = df["SEGMENTO"] if "SEGMENTO" in df else pd.Series("", index=df.index)
    df["SEGMENTO"] = seg.fillna("").astype(str)
    tipo = df["TIPO_TARIFA"] if "TIPO_TARIFA" in df else pd.Series("", index=df.index)
    df["TIPO_TARIFA"] = tipo.fillna("").astype(str)
    out = []
    for idp, g in df.groupby("ID_PRGRM"):
        g = g.sort_values(["_p", "_c", "_m", "PAGINA"])
        mejor = g[g["_p"] == g["_p"].min()]
        mejor = mejor[mejor["_c"] == mejor["_c"].min()]
        segmentos = [s for s in dict.fromkeys(mejor["SEGMENTO"]) if s]
        if len(segmentos) > 1:
            # tarifa diferenciada (estrato, categoría, ingresos...): el precio estándar es la tarifa plena,
            # la más alta (la que paga quien no recibe descuento ni subsidio); se guardan mínimo y segmentos
            por_seg = {}
            for s in segmentos:
                gs = mejor[mejor["SEGMENTO"] == s]
                v = gs["PRC"].round(-2).value_counts()
                por_seg[s] = float(gs[gs["PRC"].round(-2) == v.index[0]]["PRC"].iloc[0])
            s_max = max(por_seg, key=por_seg.get)
            fila = mejor[mejor["SEGMENTO"] == s_max].iloc[0].to_dict()
            fila["PRC"] = por_seg[s_max]
            fila["PRC_MIN"], fila["PRC_MAX"] = min(por_seg.values()), por_seg[s_max]
            fila["N_SEGMENTOS"] = len(por_seg)
            fila["SEGMENTOS"] = " | ".join(f"{s}: {v:,.0f}" for s, v in por_seg.items())
            fila["CRITERIO_PRC"] = "TARIFA_PLENA_MAXIMA"
            fila["TIPO_TARIFA"] = fila["TIPO_TARIFA"] or "DIFERENCIADA"
            fila["CONFLICTO"] = any(mejor[mejor["SEGMENTO"] == s]["PRC"].round(-2).nunique() > 1 for s in segmentos)
            fila["VALORES_ALTERNOS"] = ""
        else:
            vals = mejor["PRC"].round(-2).value_counts()
            fila = mejor.iloc[0].to_dict()
            fila["PRC"] = float(mejor[mejor["PRC"].round(-2) == vals.index[0]]["PRC"].iloc[0])
            fila["PRC_MIN"] = fila["PRC_MAX"] = fila["PRC"]
            fila["N_SEGMENTOS"] = 1
            fila["SEGMENTOS"] = fila["SEGMENTO"]
            fila["CRITERIO_PRC"] = "UNICO"
            fila["TIPO_TARIFA"] = fila["TIPO_TARIFA"] or "UNICA"
            fila["CONFLICTO"] = len(vals) > 1
            fila["VALORES_ALTERNOS"] = "; ".join(f"{v:,.0f}" for v in vals.index[1:4])
        fila["N_COINCIDENCIAS"] = len(g)
        out.append(fila)
    return pd.DataFrame(out).drop(columns=["_p", "_m", "_c"])


def detalle_tarifas(filas: list[dict]) -> pd.DataFrame:
    """Todas las tarifas leídas (una fila por programa × segmento × cohorte), para el panorama granular."""
    if not filas:
        return pd.DataFrame()
    df = pd.DataFrame(filas)
    for c in ("SEGMENTO", "TIPO_TARIFA", "COHORTE", "ARCHIVO"):
        df[c] = df[c].fillna("").astype(str) if c in df else ""
    cols = ["ID_PRGRM", "TIPO_TARIFA", "SEGMENTO", "COHORTE", "PRC", "PRD_PRC", "ARCHIVO", "PAGINA", "CRUCE", "TEXTO_FILA"]
    d = df[[c for c in cols if c in df]].copy()
    d["_r"] = d["PRC"].round(-2)
    return d.drop_duplicates(["ID_PRGRM", "SEGMENTO", "COHORTE", "_r", "PRD_PRC"]).drop(columns="_r")


def a_staging(consolidado: pd.DataFrame, base: pd.DataFrame, id_prd: int) -> pd.DataFrame:
    """Convierte la extracción consolidada en filas de staging (formato largo T08)
    listas para dpcol.normalizar, con trazabilidad del documento."""
    if consolidado.empty:
        return consolidado
    b = base.copy()
    b.columns = [str(c).strip() for c in b.columns]
    ies = pd.DataFrame({"ID_PRGRM": a_numero(b["ID_PRGRM"]), "ID_IES": a_numero(b["ID_IES"])}).dropna().drop_duplicates("ID_PRGRM")
    ies["ID_PRGRM"] = ies["ID_PRGRM"].astype("int64")
    c = consolidado.copy()
    c["ID_PRGRM"] = c["ID_PRGRM"].astype("int64")
    c = c.merge(ies, on="ID_PRGRM", how="left")
    return pd.DataFrame({
        "ID_IES": c["ID_IES"], "ID_PRGRM": c["ID_PRGRM"], "ID_PRD": id_prd, "PRC": c["PRC"],
        "FUENTE": "DERECHOS PECUNIARIOS", "PRD_PRC": c["PRD_PRC"],
        "ARCHIVO_FUENTE": c.get("ARCHIVO"), "PAGINA_FUENTE": c["PAGINA"], "METODO_EXTRACCION": c["METODO"],
        "CRUCE": c["CRUCE"], "CONFLICTO": c["CONFLICTO"], "VALORES_ALTERNOS": c["VALORES_ALTERNOS"],
        "TEXTO_FUENTE": c["TEXTO_FILA"],
        "TIPO_TARIFA": c.get("TIPO_TARIFA"), "CRITERIO_PRC": c.get("CRITERIO_PRC"), "PRC_MIN": c.get("PRC_MIN"),
        "PRC_MAX": c.get("PRC_MAX"), "N_SEGMENTOS": c.get("N_SEGMENTOS"), "SEGMENTOS": c.get("SEGMENTOS"),
        "COHORTE": c.get("COHORTE"),
    })

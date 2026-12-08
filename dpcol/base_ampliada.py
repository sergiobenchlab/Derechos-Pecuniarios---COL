"""Base ampliada: la base Benchlab más los programas activos del SNIES que no están en ella.

Sirve para que el panorama y la extracción cubran:
  - las instituciones agregadas al descargador que no están en la base (p. ej. universidades públicas);
  - los programas nuevos (registrados después de armar la base) de las instituciones que sí están.

Los programas agregados no tienen identificador Benchlab: reciben uno provisional
(ID_PROVISIONAL_MIN + código SNIES; ID_IES = ID_IES_PROVISIONAL_MIN + código de la institución) y
ORIGEN_PROGRAMA = SNIES_HECAA. Nunca se escriben en el T08 (ver io.escribir_t08); sirven para el
panorama y para revisión hasta que el aplicativo les asigne su ID.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .io import ID_IES_PROVISIONAL_MIN, ID_PROVISIONAL_MIN, a_numero

ORIGEN_BASE = "BASE_BENCHLAB"
ORIGEN_SNIES = "SNIES_HECAA"

# columnas de la base ancha que se llenan desde HECAA (mismos nombres en ambas fuentes)
_COLS_HECAA = [
    "NOMBRE_INSTITUCIÓN", "CÓDIGO_SNIES_DEL_PROGRAMA", "NOMBRE_DEL_PROGRAMA", "NIVEL_DE_FORMACIÓN", "MODALIDAD",
    "CINE_F_2013_AC_CAMPO_AMPLIO", "CINE_F_2013_AC_CAMPO_ESPECÍFIC", "CINE_F_2013_AC_CAMPO_DETALLADO",
    "DEPARTAMENTO_OFERTA_PROGRAMA", "MUNICIPIO_OFERTA_PROGRAMA", "NÚMERO_CRÉDITOS", "NÚMERO_PERIODOS_DE_DURACIÓN",
    "PERIODICIDAD", "PERIODICIDAD_ADMISIONES",
]
# columnas descriptivas extra para el panorama granular
_COLS_DESCRIPTIVAS = ["SECTOR", "CARÁCTER_ACADÉMICO", "ÁREA_DE_CONOCIMIENTO", "NÚCLEO_BÁSICO_DEL_CONOCIMIENTO",
                      "NIVEL_ACADÉMICO", "RECONOCIMIENTO_DEL_MINISTERIO"]


def leer_hecaa_crudo(ruta: str | Path) -> pd.DataFrame:
    x = pd.ExcelFile(ruta)
    hoja = "Programas" if "Programas" in x.sheet_names else x.sheet_names[0]
    df = x.parse(hoja, dtype=object)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _codigo_asignado(cod_inst, cod_padre, codigos: set[str]) -> str | None:
    """Código del descargador al que pertenece el programa: la propia institución (seccional con
    dominio propio) si está en la lista, si no la institución padre."""
    ci, cp = str(cod_inst or "").split(".")[0], str(cod_padre or "").split(".")[0]
    if ci in codigos:
        return ci
    if cp in codigos:
        return cp
    return None


def ampliar_base(base: pd.DataFrame, hecaa: pd.DataFrame, codigos: set[str], solo_activos: bool = True) -> pd.DataFrame:
    """base: base ancha Benchlab; hecaa: Programas.xlsx crudo; codigos: CODIGO_INSTITUCION del descargador."""
    b = base.copy()
    b.columns = [str(c).strip() for c in b.columns]
    b["ORIGEN_PROGRAMA"] = ORIGEN_BASE
    en_base = set(a_numero(b["CÓDIGO_SNIES_DEL_PROGRAMA"]).dropna().astype("int64"))

    h = hecaa.copy()
    h["_snies"] = a_numero(h["CÓDIGO_SNIES_DEL_PROGRAMA"])
    h = h[h["_snies"].notna()].drop_duplicates("_snies")
    h["_snies"] = h["_snies"].astype("int64")
    if solo_activos:
        h = h[h["ESTADO_PROGRAMA"].astype(str).str.lower().str.startswith("activ")]
    h["_cod"] = [_codigo_asignado(i, p, codigos) for i, p in zip(h["CÓDIGO_INSTITUCIÓN"], h["CÓDIGO_INSTITUCIÓN_PADRE"])]
    h = h[h["_cod"].notna() & ~h["_snies"].isin(en_base)]

    # descriptivas para todos: las filas de la base también las reciben desde HECAA por código SNIES
    desc = hecaa.copy()
    desc["_snies"] = a_numero(desc["CÓDIGO_SNIES_DEL_PROGRAMA"])
    desc = desc[desc["_snies"].notna()].drop_duplicates("_snies")
    desc = desc.set_index(desc["_snies"].astype("int64"))
    sn_b = a_numero(b["CÓDIGO_SNIES_DEL_PROGRAMA"])
    for c in _COLS_DESCRIPTIVAS:
        if c in desc and c not in b:
            b[c] = sn_b.map(lambda s, c=c: desc[c].get(int(s)) if pd.notna(s) else None)

    nuevos = pd.DataFrame({c: h[c].values for c in _COLS_HECAA + _COLS_DESCRIPTIVAS if c in h})
    cod = h["_cod"].astype(int).values
    nuevos["CÓDIGO_INSTITUCIÓN_PADRE"] = cod
    nuevos["CÓDIGO_INSTITUCIÓN"] = h["CÓDIGO_INSTITUCIÓN"].values
    nuevos["ID_PRGRM"] = ID_PROVISIONAL_MIN + h["_snies"].values
    # ID_IES: el de la base si la institución ya está, si no uno provisional
    ies_base = (pd.DataFrame({"c": a_numero(b["CÓDIGO_INSTITUCIÓN_PADRE"]), "i": a_numero(b["ID_IES"])})
                .dropna().drop_duplicates("c").set_index("c")["i"])
    nuevos["ID_IES"] = [int(ies_base.get(c, ID_IES_PROVISIONAL_MIN + c)) for c in cod]
    nuevos["ESTADO"] = h["ESTADO_PROGRAMA"].values
    nuevos["ORIGEN_PROGRAMA"] = ORIGEN_SNIES
    out = pd.concat([b, nuevos], ignore_index=True)
    return out


def correr(base_path: Path, hecaa_path: Path, paginas_csv: Path, salida: Path, log=print) -> pd.DataFrame:
    from .desde_ancho import leer_base
    from .io import escribir_csv

    pag = pd.read_csv(paginas_csv, sep=";", dtype=str).fillna("")
    out = ampliar_base(leer_base(base_path), leer_hecaa_crudo(hecaa_path), set(pag.CODIGO_INSTITUCION))
    escribir_csv(out, salida)
    nuevos = out[out.ORIGEN_PROGRAMA == ORIGEN_SNIES]
    sin_base = nuevos[a_numero(nuevos.ID_IES) >= ID_IES_PROVISIONAL_MIN]
    log(f"base ampliada: {len(out)} programas ({len(nuevos)} agregados desde SNIES: "
        f"{len(nuevos) - len(sin_base)} de instituciones de la base, {len(sin_base)} de "
        f"{sin_base['CÓDIGO_INSTITUCIÓN_PADRE'].nunique()} instituciones nuevas)")
    return out

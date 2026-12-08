"""Agregados del tablero de precios: estado del precio del año y régimen tarifario de las públicas.

Lee el panorama granular (03_SALIDAS/<año>/panorama_granular_<año>.csv) y escribe en 03_SALIDAS/<año>/tablero/:
- estados.csv: programas e instituciones por estado del precio, por sector y nivel (con filas "Todos").
- regimen_publicas.csv: una fila por institución oficial revisada, nivel y régimen, con el acto de referencia,
  la proyección, los puntos y el valor del punto. Los posgrados por puntos (Universidad Nacional) van por sede,
  porque cada sede fija su propio valor del punto; las oficiales sin clasificar se agrupan al final.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ORDEN = ["CON_ACTO", "CON_ACTO_REVISAR", "PROYECTADO_INDICE", "PENDIENTE_INDICE", "TARIFA_INDIVIDUAL",
         "PENDIENTE_ACTO_PUBLICA", "SIN_ACTO"]
OTRAS = "Otras públicas (sin clasificar)"
SEDES_UNAL = {"1101": "Bogotá", "1102": "Medellín", "1103": "Manizales", "1104": "Palmira", "9933": "La Paz"}
NUMERICAS = ("ACTO_REF_SEM", "PRECIO_PROYECTADO_SEM", "PRECIO_REF_SEM", "PUNTOS_SEM", "VALOR_PUNTO_REF", "VALOR_PUNTO")


def _preparar(o: pd.DataFrame) -> pd.DataFrame:
    o = o.copy()
    for c in NUMERICAS:
        if c not in o.columns:
            o[c] = pd.NA
        o[c] = pd.to_numeric(o[c].astype(str).str.replace(",", ".", regex=False), errors="coerce")
    for c in ("INDICE", "NOTA_REGIMEN"):
        if c not in o.columns:
            o[c] = pd.NA
        o[c] = o[c].replace("", pd.NA)
    return o


def estados(o: pd.DataFrame) -> pd.DataFrame:
    filas = []
    for s in ("Todos", "Privado", "Oficial"):
        for n in ("Todos", "Pregrado", "Posgrado"):
            g = o[((o.SECTOR == s) | (s == "Todos")) & ((o.NIVEL_ACADEMICO == n) | (n == "Todos"))]
            for k, e in enumerate(ORDEN):
                h = g[g.ESTADO_PRECIO == e]
                filas.append({"CLAVE": f"{s}|{n}|{e}", "SECTOR": s, "NIVEL_ACADEMICO": n, "ESTADO_PRECIO": e,
                              "ORDEN": k, "PROGRAMAS": len(h), "INSTITUCIONES": h.CODIGO_INSTITUCION.nunique(),
                              "TOTAL_GRUPO": len(g)})
    return pd.DataFrame(filas)


def _primero(s: pd.Series):
    s = s.dropna()
    return s.iloc[0] if len(s) else ""


def regimen_publicas(o: pd.DataFrame) -> pd.DataFrame:
    of = o[o.SECTOR == "Oficial"].copy()
    of["GRUPO"] = of.INSTITUCION.where(of.REGIMEN_TARIFA != "PUBLICA_SIN_CLASIFICAR", OTRAS)
    pts = of.REGIMEN_TARIFA.eq("PUNTOS_DIA_SMMLV")
    sede = of.loc[pts, "CODIGO_INSTITUCION"].astype(str).map(SEDES_UNAL).fillna("")
    of.loc[pts, "GRUPO"] = of.loc[pts, "INSTITUCION"] + (" · SEDE " + sede.str.upper()).where(sede != "", "")
    reg = []
    for (inst, niv, r), g in of.groupby(["GRUPO", "NIVEL_ACADEMICO", "REGIMEN_TARIFA"]):
        reg.append({"CLAVE": f"{inst}|{niv}|{r}", "INSTITUCION": inst, "NIVEL_ACADEMICO": niv, "REGIMEN_TARIFA": r,
                    "INDICE": _primero(g.INDICE), "INSTITUCIONES": g.CODIGO_INSTITUCION.nunique(),
                    "PROGRAMAS": len(g), "CON_ACTO_REF": int(g.ACTO_REF_SEM.notna().sum()),
                    "ACTO_REF_MEDIANA": g.ACTO_REF_SEM.median(),
                    "PROYECTADO_MEDIANA": g.PRECIO_PROYECTADO_SEM.median(),
                    "CON_PUNTOS": int(g.PUNTOS_SEM.notna().sum()), "PUNTOS_MEDIANA": g.PUNTOS_SEM.median(),
                    "VALOR_PUNTO_REF": g.VALOR_PUNTO_REF.median(), "VALOR_PUNTO": g.VALOR_PUNTO.median(),
                    "ESTADO_PRINCIPAL": g.ESTADO_PRECIO.mode().iloc[0], "NOTA": _primero(g.NOTA_REGIMEN)})
    r = pd.DataFrame(reg)
    if r.empty:
        return r
    r["_o"] = (r.INSTITUCION == OTRAS).astype(int)
    return r.sort_values(["_o", "INSTITUCION", "NIVEL_ACADEMICO"]).drop(columns="_o").reset_index(drop=True)


def correr(precios: Path, anio: int, panorama: Path | None = None, log=print) -> Path:
    s = precios / "03_SALIDAS" / str(anio)
    o = pd.read_csv(panorama or s / f"panorama_granular_{anio}.csv", sep=";", dtype=str, encoding="utf-8-sig",
                    low_memory=False)
    o = _preparar(o)
    out = s / "tablero"
    out.mkdir(parents=True, exist_ok=True)
    estados(o).to_csv(out / "estados.csv", sep=";", index=False, encoding="utf-8")
    r = regimen_publicas(o)
    r.to_csv(out / "regimen_publicas.csv", sep=";", index=False, encoding="utf-8", float_format="%.0f")
    log(f"tablero {anio}: estados.csv y regimen_publicas.csv ({len(r)} filas) en {out}")
    return out

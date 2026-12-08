"""Régimen tarifario de cada institución: cómo fija sus precios y cuándo los publica.

Las privadas expiden cada año (septiembre a diciembre) un acto con el valor de cada programa para el año
siguiente: régimen ANUAL_ACTO, el que el descargador busca. Muchas públicas funcionan distinto:

  ANUAL_ACTO              acto anual con valor por programa, publicado antes de empezar el año
  INDEXADO_ACTO_ANUAL     acto de enero–marzo del mismo año que reajusta los valores anteriores por un índice
  UNIDADES_SMMLV          valor por programa en salarios mínimos (fijo); el precio cambia con el salario
  PUNTOS_DIA_SMMLV        valor por programa en puntos; un punto = un día de salario mínimo (U. Nacional)
  LIQUIDACION_CON_MAXIMA  matrícula individual por condición socioeconómica; se publica la máxima (tarifa
                          plena) por programa
  LIQUIDACION_INDIVIDUAL  matrícula individual (fórmula por puntaje, estrato o ingresos) sin precio por
                          programa: no hay un valor comparable con el precio de lista de una privada
  PUBLICA_SIN_CLASIFICAR  institución oficial aún no revisada (supuesto: publica en enero–marzo)

INDICE (SMMLV o IPC) dice cómo pasa el precio de un año al siguiente (tarifas.factor_indice). Con él, el
panorama proyecta el precio del año a partir del acto vigente del año anterior mientras se publica el
nuevo; la proyección se muestra aparte del precio del acto y no va al T08.

fuentes/regimen_tarifas.csv tiene una fila por institución y nivel académico (Pregrado, Posgrado o Todos).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

RUTA = Path(__file__).resolve().parent.parent / "fuentes" / "regimen_tarifas.csv"
SIN_PRECIO_PROGRAMA = {"LIQUIDACION_INDIVIDUAL"}
INDEXADOS = {"INDEXADO_ACTO_ANUAL", "UNIDADES_SMMLV", "PUNTOS_DIA_SMMLV", "LIQUIDACION_CON_MAXIMA"}


def leer(ruta: Path | None = None) -> pd.DataFrame:
    ruta = ruta or RUTA
    if not Path(ruta).exists():
        return pd.DataFrame(columns=["CODIGO_INSTITUCION", "NIVEL_ACADEMICO", "REGIMEN", "INDICE", "PUBLICACION",
                                     "FUENTE", "NOTA"])
    return pd.read_csv(ruta, sep=";", dtype=str).fillna("")


def codigos_no_anuales(reg: pd.DataFrame | None = None) -> set[str]:
    """Instituciones cuyo acto vigente del año anterior sirve de referencia (régimen distinto de ANUAL_ACTO)."""
    reg = leer() if reg is None else reg
    return set(reg.loc[reg.REGIMEN != "ANUAL_ACTO", "CODIGO_INSTITUCION"])


def asignar(df: pd.DataFrame, reg: pd.DataFrame | None = None, cod: str = "CODIGO_INSTITUCION",
            nivel: str = "NIVEL_ACADEMICO", sector: str = "SECTOR") -> pd.DataFrame:
    """REGIMEN_TARIFA, INDICE y NOTA_REGIMEN por fila: primero institución + nivel, luego institución con
    nivel Todos; sin fila, las oficiales quedan PUBLICA_SIN_CLASIFICAR y las privadas ANUAL_ACTO."""
    reg = leer() if reg is None else reg
    k = reg.set_index(["CODIGO_INSTITUCION", "NIVEL_ACADEMICO"])
    c = df[cod].astype(str).str.split(".").str[0]
    n = df[nivel].astype(str) if nivel in df else pd.Series("", index=df.index)
    s = df[sector].astype(str) if sector in df else pd.Series("", index=df.index)
    out = {"REGIMEN_TARIFA": [], "INDICE": [], "NOTA_REGIMEN": []}
    for ci, ni, si in zip(c, n, s):
        fila = None
        for clave in ((ci, ni), (ci, "Todos")):
            if clave in k.index:
                fila = k.loc[clave]
                break
        if fila is None:
            oficial = si.lower().startswith("oficial")
            out["REGIMEN_TARIFA"].append("PUBLICA_SIN_CLASIFICAR" if oficial else "ANUAL_ACTO")
            out["INDICE"].append("")
            out["NOTA_REGIMEN"].append("Oficial aún no revisada: suele publicar sus valores en enero–marzo." if oficial else "")
        else:
            out["REGIMEN_TARIFA"].append(fila.REGIMEN)
            out["INDICE"].append(fila.INDICE)
            out["NOTA_REGIMEN"].append(fila.NOTA)
    return df.assign(**out)

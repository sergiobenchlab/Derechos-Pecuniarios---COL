"""Matrícula de posgrado de la Universidad Nacional: puntos por programa × valor del punto de la sede.

Cada posgrado cuesta un número fijo de puntos por periodo: derechos académicos + derechos de matrícula
(administrativos) + bienestar. Los puntos salen del catálogo oficial de posgrados
(fuentes/unal_puntos_posgrado.csv, posgrados.unal.edu.co/catalogo). Las especialidades médicas cobran por año
(60 + 20 puntos de matrícula y bienestar): su equivalente semestral es la mitad.

El valor del punto lo fija cada sede:
- Bogotá: un día de SMMLV del año (2026: 1.750.905 / 30 = $58.364; página de costos de la Maestría en
  Trabajo Social: "En caso de que el SMMLV 2026 cambie, el valor del punto cambiará").
- Medellín: un día de SMMLV del año anterior más el IPC de dos años atrás (2026: 1.423.500 / 30 × 1,052 =
  $49.917; página de costos de la Maestría en Estética).
- Las demás sedes: sin fuente verificada; quedan sin precio en pesos.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .tarifas import ipc, smmlv

RUTA = Path(__file__).resolve().parent.parent / "fuentes" / "unal_puntos_posgrado.csv"

# sede -> (regla, fuente)
REGLAS = {
    "Bogotá": ("SMMLV_DIA", "Página de costos de la Maestría en Trabajo Social (2026: $58.364 por punto)"),
    "Medellín": ("SMMLV_ANT_IPC", "Página de costos de la Maestría en Estética (2026: $49.917 por punto)"),
}


def valor_punto(sede: str, anio: int) -> float | None:
    """Valor en pesos de un punto en la sede y el año, o None si la regla o sus índices no se conocen."""
    regla = REGLAS.get(str(sede), ("", ""))[0]
    if regla == "SMMLV_DIA":
        s = smmlv(anio)
        return round(s / 30) if s else None
    if regla == "SMMLV_ANT_IPC":
        s, i = smmlv(anio - 1), ipc(anio - 2)
        return round(s / 30 * (1 + i)) if s and i is not None else None
    return None


def leer(ruta: Path | None = None) -> pd.DataFrame:
    t = pd.read_csv(ruta or RUTA, sep=";", dtype=str).fillna("")
    t["CODIGO_SNIES"] = t["CODIGO_SNIES"].str.split(".").str[0].str.strip()
    t["PUNTOS_TOTAL"] = pd.to_numeric(t["PUNTOS_TOTAL"], errors="coerce")
    t["PUNTOS_SEM"] = t["PUNTOS_TOTAL"] / t["PERIODO"].eq("Anual").map({True: 2, False: 1})
    return t


def precios(anio: int, tabla: pd.DataFrame | None = None) -> pd.DataFrame:
    """Por código SNIES: puntos semestrales, valor del punto del año anterior y del año, y los precios
    semestrales que resultan (referencia del año anterior y precio del año)."""
    t = leer() if tabla is None else tabla.copy()
    vp_ref = t["SEDE"].map(lambda s: valor_punto(s, anio - 1))
    vp = t["SEDE"].map(lambda s: valor_punto(s, anio))
    out = pd.DataFrame({
        "CODIGO_SNIES": t["CODIGO_SNIES"], "SEDE_PUNTOS": t["SEDE"], "PUNTOS_SEM": t["PUNTOS_SEM"],
        "VALOR_PUNTO_REF": pd.to_numeric(vp_ref, errors="coerce"), "VALOR_PUNTO": pd.to_numeric(vp, errors="coerce"),
    })
    out["PUNTOS_REF_SEM"] = (out["PUNTOS_SEM"] * out["VALOR_PUNTO_REF"]).round()
    out["PUNTOS_ANIO_SEM"] = (out["PUNTOS_SEM"] * out["VALOR_PUNTO"]).round()
    return out.drop_duplicates("CODIGO_SNIES")

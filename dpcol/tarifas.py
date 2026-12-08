"""Tarifas que no son un valor fijo por programa.

Tipos de tarifa (columna TIPO_TARIFA de la extracción):
  UNICA                     un valor por programa (el caso normal de las IES privadas)
  CATEGORIA_SOCIOECONOMICA  categorías A/B/C… (p. ej. UPB, estudiantes continuos)
  ESTRATO                   valor según el estrato de la vivienda del estudiante
  INGRESOS                  valor según los ingresos familiares (rangos en SMMLV o en pesos)
  PUNTAJE                   fórmula por puntaje socioeconómico (p. ej. PBM de la Universidad Nacional)
  MAXIMA_LIQUIDACION        matrícula individual por modelo de liquidación; la IES publica la máxima por
                            programa, que es la tarifa plena (p. ej. Surcolombiana)
  DIFERENCIADA              varios segmentos sin tipo identificado

Precio estándar del programa (PRC, el que va al T08): la TARIFA PLENA, la más alta, que es la que paga
quien no recibe descuento ni subsidio y la comparable con el precio de lista de una privada. Se guardan
también PRC_MIN, N_SEGMENTOS y SEGMENTOS, y el detalle completo en tarifas_detalle_<año>.csv.

Valores en salarios mínimos: se convierten a pesos con el SMMLV del año (config/smmlv.csv). Si el
salario del año aún no está decretado, el valor queda sin convertir (en_pesos devuelve None).

Índices de ajuste (régimen de las IES públicas, ver dpcol/regimen.py): muchas públicas fijan sus valores en
enero–marzo, después del decreto del SMMLV y del IPC de diciembre, ajustando el valor del año anterior por
uno de los dos. factor_indice(indice, anio) da el factor que lleva un precio del año anio-1 al año anio:
  SMMLV  smmlv(anio) / smmlv(anio-1)         (valores en salarios mínimos o en puntos = días de salario)
  IPC    1 + IPC anual de diciembre de anio-1 (config/ipc.csv)
None mientras el índice no se conozca.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

TIPOS_TARIFA = ("UNICA", "CATEGORIA_SOCIOECONOMICA", "ESTRATO", "INGRESOS", "PUNTAJE", "MAXIMA_LIQUIDACION",
                "DIFERENCIADA")
_SMMLV_CSV = Path(__file__).resolve().parent.parent / "config" / "smmlv.csv"
_IPC_CSV = Path(__file__).resolve().parent.parent / "config" / "ipc.csv"


@lru_cache(maxsize=None)
def _tabla_smmlv(ruta: str = str(_SMMLV_CSV)) -> dict[int, float]:
    t = pd.read_csv(ruta, sep=";", dtype=str).fillna("")
    return {int(a): float(v) for a, v in zip(t.ANIO, t.SMMLV) if v.strip()}


def smmlv(anio: int) -> float | None:
    """Salario mínimo mensual del año, o None si aún no está decretado."""
    return _tabla_smmlv().get(int(anio))


def en_pesos(n_smmlv: float, anio: int) -> float | None:
    s = smmlv(anio)
    return round(n_smmlv * s) if s else None


@lru_cache(maxsize=None)
def _tabla_ipc(ruta: str = str(_IPC_CSV)) -> dict[int, float]:
    t = pd.read_csv(ruta, sep=";", dtype=str).fillna("")
    return {int(a): float(v) for a, v in zip(t.ANIO, t.IPC_ANUAL) if v.strip()}


def ipc(anio: int) -> float | None:
    """Variación anual del IPC a diciembre del año (0.051 = 5,1 %), o None si aún no se publica."""
    return _tabla_ipc().get(int(anio))


def factor_indice(indice: str, anio: int) -> float | None:
    """Factor que lleva un precio de anio-1 a anio según el índice del régimen (SMMLV o IPC)."""
    indice = str(indice or "").upper()
    if indice == "SMMLV":
        a, b = smmlv(anio), smmlv(anio - 1)
        return a / b if a and b else None
    if indice == "IPC":
        v = ipc(anio - 1)
        return 1 + v if v is not None else None
    return None

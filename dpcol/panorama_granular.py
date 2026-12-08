"""Panorama granular por programa: una fila por programa activo del universo (base ampliada) con sus
atributos (sector, nivel, modalidad, lugar, área) y sus precios de referencia y del año objetivo.

Precio de referencia del año anterior (PRECIO_REF_SEM, todo en equivalente semestral):
  1. derechos pecuniarios de la base (DP_SEM), si existe;
  2. si no, el acto vigente del año anterior de las públicas (03_SALIDAS/<año>/referencia/, ver
     descargador.extraer_referencias);
  3. si no, el costo que la IES reportó a SNIES (COSTO_SNIES_SEM).
Precio del año objetivo (PRECIO_SEM): el extraído del acto del año (tarifa plena si es diferenciada).
INCREMENTO = PRECIO_SEM / PRECIO_REF_SEM - 1, solo si ambos existen.

Régimen tarifario (dpcol.regimen): REGIMEN_TARIFA e INDICE. Para las instituciones que fijan sus valores
dentro del año por un índice, PRECIO_PROYECTADO_SEM = referencia de acto × factor del índice
(tarifas.factor_indice), solo cuando la referencia viene de un acto (base o acto anterior) y el índice
del año ya se conoce. La proyección nunca reemplaza a PRECIO_SEM ni va al T08.
Posgrado de la Nacional (régimen PUNTOS_DIA_SMMLV, dpcol.puntos_unal): referencia = puntos del programa ×
valor del punto del año anterior (FUENTE_REF "PUNTOS <año>") y proyección = puntos × valor del punto del año,
según la regla de cada sede; PUNTOS_SEM, VALOR_PUNTO_REF y VALOR_PUNTO quedan en la salida.

ESTADO_PRECIO:
  CON_ACTO            precio del acto del año, institución con calidad de extracción OK
  CON_ACTO_REVISAR    precio del acto del año, calidad por revisar
  PROYECTADO_INDICE   sin acto del año todavía; precio proyectado con el índice del régimen
  PENDIENTE_INDICE    régimen indexado, pero el índice del año aún no se conoce (SMMLV, IPC)
  PENDIENTE_ACTO_PUBLICA  oficial que publica en enero–marzo, sin referencia de acto para proyectar
  TARIFA_INDIVIDUAL   matrícula individual (p. ej. PBM de la Nacional): no hay precio por programa
  SIN_ACTO            aún sin acto del año (se muestra la referencia)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .io import a_numero

_ATRIBUTOS = {
    "SECTOR": "SECTOR", "CARÁCTER_ACADÉMICO": "CARACTER", "NIVEL_ACADÉMICO": "NIVEL_ACADEMICO",
    "DEPARTAMENTO_OFERTA_PROGRAMA": "DEPARTAMENTO", "MUNICIPIO_OFERTA_PROGRAMA": "MUNICIPIO",
    "CINE_F_2013_AC_CAMPO_AMPLIO": "CAMPO_AMPLIO", "NÚCLEO_BÁSICO_DEL_CONOCIMIENTO": "NBC",
    "ORIGEN_PROGRAMA": "ORIGEN_PROGRAMA", "CÓDIGO_INSTITUCIÓN_PADRE": "CODIGO_INSTITUCION",
}


def _num(s):
    if pd.api.types.is_numeric_dtype(s):
        return s
    return a_numero(s.astype(str).str.replace(",", ".", regex=False))


def _aplicar_puntos(out: pd.DataFrame, puntos: pd.DataFrame | None, anio: int) -> pd.Series | None:
    """Programas con régimen de puntos (posgrado de la Nacional): precio de referencia del año anterior =
    puntos × valor del punto de ese año, si no hay derechos pecuniarios ni acto leído; devuelve el precio del
    año (puntos × valor del punto del año), NaN donde el valor del punto aún no se conoce."""
    if puntos is None or not len(puntos):
        return None
    pt = puntos.drop_duplicates("CODIGO_SNIES").set_index("CODIGO_SNIES")
    snies = out["CODIGO_SNIES"].astype(str).str.split(".").str[0].str.strip()
    aplica = out["REGIMEN_TARIFA"].eq("PUNTOS_DIA_SMMLV") & snies.isin(pt.index)
    for c in ("PUNTOS_SEM", "VALOR_PUNTO_REF", "VALOR_PUNTO"):
        out[c] = pd.to_numeric(snies.map(pt[c]), errors="coerce").where(aplica)
    ref_p = pd.to_numeric(snies.map(pt["PUNTOS_REF_SEM"]), errors="coerce").where(aplica)
    nuevo = out["ACTO_REF_SEM"].isna() & ref_p.notna()
    out.loc[nuevo, "ACTO_REF_SEM"] = ref_p[nuevo]
    out.loc[nuevo & out["DP_REF_SEM"].isna(), "FUENTE_REF"] = f"PUNTOS {anio - 1}"
    out["PRECIO_REF_SEM"] = out["DP_REF_SEM"].fillna(out["ACTO_REF_SEM"]).fillna(out["SNIES_REF_SEM"])
    out["INCREMENTO"] = (out["PRECIO_SEM"] / out["PRECIO_REF_SEM"] - 1).where(out["PRECIO_REF_SEM"] > 0)
    out.loc[aplica, "FACTOR_INDICE"] = (out["VALOR_PUNTO"] / out["VALOR_PUNTO_REF"])[aplica]
    return pd.to_numeric(snies.map(pt["PUNTOS_ANIO_SEM"]), errors="coerce").where(aplica)


def construir(base: pd.DataFrame, panorama_prev: pd.DataFrame, comparacion: pd.DataFrame | None,
              resumen: pd.DataFrame | None, anio: int, referencia: pd.DataFrame | None = None,
              regimen_tab: pd.DataFrame | None = None, puntos: pd.DataFrame | None = None) -> pd.DataFrame:
    from . import regimen
    from .tarifas import factor_indice

    b = base.copy()
    b.columns = [str(c).strip() for c in b.columns]
    at = pd.DataFrame({"ID_PRGRM": a_numero(b["ID_PRGRM"])})
    for c, n in _ATRIBUTOS.items():
        at[n] = b[c].values if c in b else None
    at = at.dropna(subset=["ID_PRGRM"]).drop_duplicates("ID_PRGRM")
    at["ID_PRGRM"] = at["ID_PRGRM"].astype("int64")

    p = panorama_prev.copy()
    p["ID_PRGRM"] = a_numero(p["ID_PRGRM"]).astype("Int64")
    p = p[p["ESTADO_PROGRAMA_SNIES"].astype(str).str.lower().str.startswith("activ")]
    out = pd.DataFrame({
        "ID_PRGRM": p["ID_PRGRM"].astype("int64"), "CODIGO_SNIES": p["CODIGO_SNIES"],
        "INSTITUCION": p["INSTITUCION_SNIES"], "PROGRAMA": p["PROGRAMA_SNIES"], "NIVEL": p["NIVEL_SNIES"],
        "MODALIDAD": p["MODALIDAD_SNIES"], "PERIODICIDAD": p["PERIODICIDAD_SNIES"],
        "DP_REF_SEM": _num(p["DP_SEM"]), "SNIES_REF_SEM": _num(p["COSTO_SNIES_SEM"]),
    })
    out = out.merge(at, on="ID_PRGRM", how="left")
    out["ACTO_REF_SEM"] = np.nan
    if referencia is not None and len(referencia):
        rf = referencia.copy()
        rf["ID_PRGRM"] = a_numero(rf["ID_PRGRM"])
        rf = rf[rf["SEM_EXTRAIDO"].notna() & (rf["SEM_EXTRAIDO"].astype(str) != "")].dropna(subset=["ID_PRGRM"])
        rf = rf.assign(ID_PRGRM=rf["ID_PRGRM"].astype("int64"), ACTO_REF=_num(rf["SEM_EXTRAIDO"]))
        out["ACTO_REF_SEM"] = out["ID_PRGRM"].map(rf.drop_duplicates("ID_PRGRM").set_index("ID_PRGRM")["ACTO_REF"])
    out["PRECIO_REF_SEM"] = out["DP_REF_SEM"].fillna(out["ACTO_REF_SEM"]).fillna(out["SNIES_REF_SEM"])
    out["FUENTE_REF"] = np.where(out["DP_REF_SEM"].notna(), "DERECHOS PECUNIARIOS",
                                 np.where(out["ACTO_REF_SEM"].notna(), f"ACTO {anio - 1}",
                                          np.where(out["SNIES_REF_SEM"].notna(), "SNIES", "")))

    cols_ext = {"SEM_EXTRAIDO": "PRECIO_SEM", "PRC_EXTRAIDO": "PRC", "UNIDAD_EXTRAIDA": "UNIDAD",
                "TIPO_TARIFA": "TIPO_TARIFA", "PRC_MIN": "PRC_MIN", "PRC_MAX": "PRC_MAX",
                "N_SEGMENTOS": "N_SEGMENTOS", "SEGMENTOS": "SEGMENTOS", "ARCHIVO_FUENTE": "ARCHIVO",
                "PAGINA_FUENTE": "PAGINA", "ESTADO_EXTRAIDO": "ESTADO_NORMALIZACION"}
    if comparacion is not None and len(comparacion):
        c = comparacion.copy()
        c["ID_PRGRM"] = a_numero(c["ID_PRGRM"])
        c = c[c["SEM_EXTRAIDO"].notna() & (c["SEM_EXTRAIDO"].astype(str) != "")].dropna(subset=["ID_PRGRM"])
        c["ID_PRGRM"] = c["ID_PRGRM"].astype("int64")
        c = c[["ID_PRGRM"] + [k for k in cols_ext if k in c]].rename(columns=cols_ext)
        for k in ("PRECIO_SEM", "PRC", "PRC_MIN", "PRC_MAX"):
            if k in c:
                c[k] = _num(c[k])
        out = out.merge(c.drop_duplicates("ID_PRGRM"), on="ID_PRGRM", how="left")
    else:
        for k in cols_ext.values():
            out[k] = np.nan
    out["INCREMENTO"] = (out["PRECIO_SEM"] / out["PRECIO_REF_SEM"] - 1).where(out["PRECIO_REF_SEM"] > 0)

    cal = {}
    if resumen is not None and len(resumen):
        cal = dict(zip(resumen["CODIGO_INSTITUCION"].astype(str), resumen["CALIDAD_EXTRACCION"]))
    cod = out["CODIGO_INSTITUCION"].astype(str).str.split(".").str[0]
    out["CALIDAD_INSTITUCION"] = cod.map(cal).fillna("SIN_EXTRACCION")
    out = regimen.asignar(out, regimen_tab)
    factores = {i: factor_indice(i, anio) for i in set(out["INDICE"]) if i}
    out["FACTOR_INDICE"] = pd.to_numeric(out["INDICE"].map(factores), errors="coerce")
    proy_puntos = _aplicar_puntos(out, puntos, anio)
    ref_acto = out["DP_REF_SEM"].fillna(out["ACTO_REF_SEM"])
    indexado = out["REGIMEN_TARIFA"].isin(regimen.INDEXADOS)
    out["PRECIO_PROYECTADO_SEM"] = (ref_acto * out["FACTOR_INDICE"]).where(indexado & out["PRECIO_SEM"].isna()).round()
    if proy_puntos is not None:  # puntos × valor del punto del año: no se encadena con el precio de referencia
        out["PRECIO_PROYECTADO_SEM"] = proy_puntos.where(out["PRECIO_SEM"].isna()).fillna(out["PRECIO_PROYECTADO_SEM"])
    sin = out["PRECIO_SEM"].isna()
    out["ESTADO_PRECIO"] = np.select(
        [~sin & (out["CALIDAD_INSTITUCION"] == "OK"), ~sin,
         out["REGIMEN_TARIFA"].isin(regimen.SIN_PRECIO_PROGRAMA),
         out["PRECIO_PROYECTADO_SEM"].notna(),
         indexado & ref_acto.notna() & out["FACTOR_INDICE"].isna(),
         indexado | (out["REGIMEN_TARIFA"] == "PUBLICA_SIN_CLASIFICAR")],
        ["CON_ACTO", "CON_ACTO_REVISAR", "TARIFA_INDIVIDUAL", "PROYECTADO_INDICE", "PENDIENTE_INDICE",
         "PENDIENTE_ACTO_PUBLICA"], default="SIN_ACTO")
    out["ANIO"] = anio
    orden = ["ANIO", "CODIGO_INSTITUCION", "INSTITUCION", "SECTOR", "CARACTER", "ID_PRGRM", "CODIGO_SNIES", "PROGRAMA",
             "NIVEL_ACADEMICO", "NIVEL", "MODALIDAD", "PERIODICIDAD", "DEPARTAMENTO", "MUNICIPIO", "CAMPO_AMPLIO", "NBC",
             "ORIGEN_PROGRAMA", "PRECIO_REF_SEM", "FUENTE_REF", "DP_REF_SEM", "ACTO_REF_SEM", "SNIES_REF_SEM",
             "PRECIO_SEM", "PRC", "UNIDAD", "INCREMENTO", "TIPO_TARIFA", "PRC_MIN", "PRC_MAX", "N_SEGMENTOS",
             "SEGMENTOS", "REGIMEN_TARIFA", "INDICE", "PUNTOS_SEM", "VALOR_PUNTO_REF", "VALOR_PUNTO", "FACTOR_INDICE",
             "PRECIO_PROYECTADO_SEM", "ESTADO_PRECIO",
             "CALIDAD_INSTITUCION", "NOTA_REGIMEN", "ARCHIVO", "PAGINA", "ESTADO_NORMALIZACION"]
    return out[[c for c in orden if c in out]].sort_values(["INSTITUCION", "PROGRAMA"]).reset_index(drop=True)


def correr(precios: Path, anio: int, base_path: Path, log=print) -> pd.DataFrame:
    from . import puntos_unal
    from .desde_ancho import leer_base
    from .io import escribir_csv

    s = precios / "03_SALIDAS"
    leer = lambda f: pd.read_csv(f, sep=";", encoding="utf-8-sig", dtype=str, low_memory=False) if f.exists() else None  # noqa: E731
    out = construir(leer_base(base_path), leer(s / str(anio - 1) / f"panorama_snies_programas_{anio - 1}.csv"),
                    leer(s / str(anio) / "extraccion" / f"comparacion_programas_{anio}.csv"),
                    leer(s / str(anio) / "extraccion" / f"resumen_extraccion_instituciones_{anio}.csv"), anio,
                    referencia=leer(s / str(anio) / "referencia" / f"comparacion_programas_{anio - 1}.csv"),
                    puntos=puntos_unal.precios(anio) if puntos_unal.RUTA.exists() else None)
    escribir_csv(out, s / str(anio) / f"panorama_granular_{anio}.csv")
    log(f"panorama granular {anio}: {len(out)} programas activos de {out.CODIGO_INSTITUCION.nunique()} instituciones; "
        + ", ".join(f"{k}: {v}" for k, v in out.ESTADO_PRECIO.value_counts().items()))
    return out

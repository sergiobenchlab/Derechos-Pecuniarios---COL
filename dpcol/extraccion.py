"""Corrida de extracción de precios para todas las instituciones de un año.

Para cada institución toma los documentos válidos del año (según la
validación de documentos), extrae precios (tablas, texto, texto con
disposición, XLSX/CSV y valores únicos), normaliza a equivalente semestral
con SNIES como referencia y compara con la base anterior y con SNIES.

Salidas en <salida>/:
  staging_extraccion_<año>.csv             precios extraídos con trazabilidad
  extraido_normalizado_<año>.csv           tras dpcol.normalizar
  comparacion_programas_<año>.csv          por programa: extraído vs base vs SNIES
  resumen_extraccion_instituciones_<año>.csv  cobertura, coincidencias y CALIDAD_EXTRACCION
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd

from .adaptadores import ADAPTADORES
from .adaptadores_inst import ADAPTADORES_INST, EXCLUSIVOS
from .desde_ancho import leer_base
from .extraer import (Cruzador, _procesar_tabla, a_staging, columnas_anio_previo_y_objetivo, consolidar, detalle_tarifas, extraer_lineas,
                      extraer_tablas, fijar_anio, montos,
                      extraer_valor_unico, extraer_xlsx, paginas_layout, programas_institucion)
from .io import a_numero, escribir_csv, leer_csv
from .maestro import cargar_maestro, cargar_periodos
from .normalizar import normalizar

ESTADOS_USABLES = ["OK", "FECHA_TEMPRANA", "SOLO_INCREMENTO", "POCOS_VALORES", "SIN_CIERRE", "SIN_FECHA",
                   "SIN_ACTO_IDENTIFICADO", "INCOMPLETO_PAGINAS", "VALORES_TEMPORALES", "NO_PDF", "FECHA_TARDIA"]
UMBRAL_CALIDAD = 0.5


def _num(v, defecto=0.0) -> float:
    x = a_numero(pd.Series([v])).iat[0]
    return defecto if x != x else x


def documentos_sin_precios(ruta: Path | None = None) -> set[str]:
    """Archivos que respaldan el acto pero no se usan para leer precios (fuentes/documentos_sin_precios.csv)."""
    ruta = ruta or Path(__file__).resolve().parent.parent / "fuentes" / "documentos_sin_precios.csv"
    if not ruta.exists():
        return set()
    return set(pd.read_csv(ruta, sep=";", dtype=str).ARCHIVO.dropna())


def _paginas_cache(doc, cache: Path) -> list[str]:
    if not isinstance(doc.SHA256, str) or not (cache / f"{doc.SHA256}.txt").exists():
        return []
    return (cache / f"{doc.SHA256}.txt").read_text(encoding="utf-8").split("\n\f<<PAGINA>>\n")


def ajustar_columna_anio(fila: dict) -> dict:
    """Fila de tabla en un documento con columnas "año anterior | año objetivo" cuyo encabezado quedó en otra
    tabla: si trae dos montos y el segundo es un incremento razonable del primero, el precio es el segundo."""
    vals = montos(fila.get("TEXTO_FILA", ""))
    if len(vals) >= 2 and fila.get("PRC") == vals[0] and 1.0 < vals[1] / vals[0] <= 1.15:
        return {**fila, "PRC": vals[1]}
    return fila


def extraer_documento(doc, documentos: Path, cache: Path, cruz: Cruzador) -> list[dict]:
    f = documentos / doc.RUTA
    ext = f.suffix.lower()
    if ext in (".xlsx", ".xls"):
        return extraer_xlsx(f, cruz)
    if ext == ".csv":
        try:
            return _procesar_tabla(leer_csv(f).values.tolist(), 1, cruz, "csv")
        except Exception:
            return []
    if ext != ".pdf" or not isinstance(doc.SHA256, str):
        return []
    pags = (cache / f"{doc.SHA256}.txt").read_text(encoding="utf-8").split("\n\f<<PAGINA>>\n")
    con_texto = _num(doc.PAGINAS_OCR) < max(_num(doc.PAGINAS, 1), 1) * 0.5  # mayoría de páginas con capa de texto
    ft = extraer_tablas(f, cruz) if con_texto else []
    if any(columnas_anio_previo_y_objetivo(p) for p in pags):
        ft = [ajustar_columna_anio(r) for r in ft]
    ids = {r["ID_PRGRM"] for r in ft}
    fl = [r for r in extraer_lineas(pags, cruz) if r["ID_PRGRM"] not in ids]
    fy = []
    if con_texto:
        ids |= {r["ID_PRGRM"] for r in fl}
        fy = [r for r in extraer_lineas(paginas_layout(f), cruz, metodo="layout") if r["ID_PRGRM"] not in ids]
    return ft + fl + fy + extraer_valor_unico(pags, cruz)


def correr(precios: Path, anio: int, id_prd: int, base_path: Path, t08_path: Path, panorama_path: Path,
           salida: Path, log=print, solo: list[str] | None = None, id_prd_snies: int | None = None,
           val_dir: Path | None = None) -> pd.DataFrame:
    """id_prd_snies: periodo cuyo costo SNIES sirve de referencia de unidad (p. ej. 2026 al extraer 2027,
    cuando aún no hay costos SNIES del año); se re-etiqueta al periodo objetivo."""
    fijar_anio(anio)
    documentos = precios / "01_DOCUMENTOS"
    cache = precios / "03_SALIDAS" / "_texto_documentos"
    salida.mkdir(parents=True, exist_ok=True)
    base = leer_base(base_path)
    maestro, _ = cargar_maestro(base_path)
    periodos = cargar_periodos()
    val_dir = val_dir or precios / "03_SALIDAS" / str(anio)
    d = pd.read_csv(val_dir / f"validacion_documentos_{anio}.csv", sep=";", encoding="utf-8-sig", dtype=str)
    vi = pd.read_csv(val_dir / f"validacion_instituciones_{anio}.csv", sep=";", encoding="utf-8-sig", dtype=str)
    t08 = leer_csv(t08_path)
    sn = t08[(t08.FUENTE == "SNIES") & (t08.ID_PRD == str(id_prd_snies or id_prd))].copy()
    sn["ID_PRD"] = str(id_prd)
    pan = pd.read_csv(panorama_path, sep=";", encoding="utf-8-sig", decimal=",", low_memory=False)

    todas, detalle = [], []
    sin_precios = documentos_sin_precios()
    if solo:
        vi = vi[vi.CODIGO_INSTITUCION.isin([str(x) for x in solo])]
    for k, v in enumerate(vi.itertuples(), start=1):
        t0 = time.time()
        cod = v.CODIGO_INSTITUCION
        tipo_fuente = v.TIPO_FUENTE if v.ESTADO_INSTITUCION == "COMPLETO" and isinstance(v.TIPO_FUENTE, str) \
            else "tabla_oficial_sin_acto"
        cruz = Cruzador(programas_institucion(base, cod))
        filas = []
        docs = d[(d.CODIGO_INSTITUCION == cod) & (d.CARPETA_ANIO == str(anio)) & d.ESTADO_DOC.isin(ESTADOS_USABLES)]
        adaptador = ADAPTADORES.get(str(cod))
        adaptador_inst = ADAPTADORES_INST.get(str(cod))
        genericas, de_adaptador_inst = [], []
        for x in docs.itertuples():
            if x.ARCHIVO in sin_precios:
                continue  # acto que solo respalda (los precios se leen de las tablas oficiales)
            try:
                fx = extraer_documento(x, documentos, cache, cruz)
                if adaptador and str(x.ARCHIVO).lower().endswith(".pdf"):
                    fx = adaptador(documentos / x.RUTA, cruz) + fx
                fa = adaptador_inst(documentos / x.RUTA, cruz, paginas=_paginas_cache(x, cache)) if adaptador_inst else []
            except Exception as e:  # un documento ilegible no detiene la corrida
                log(f"   error en {x.ARCHIVO}: {e}")
                fx, fa = [], []
            for r in fx + fa:
                r["ARCHIVO"] = x.ARCHIVO
            genericas += fx
            de_adaptador_inst += fa
        # un adaptador exclusivo reemplaza al genérico solo si encontró precios en los documentos de la
        # institución (p. ej. el de la UPB lee el formato 2027; en 2026 el genérico sigue funcionando)
        filas = de_adaptador_inst if (str(cod) in EXCLUSIVOS and de_adaptador_inst) else de_adaptador_inst + genericas
        c = consolidar(filas)
        dt = detalle_tarifas(filas)
        if not dt.empty:
            dt.insert(0, "CODIGO_INSTITUCION", cod)
            detalle.append(dt)
        if not c.empty:
            st = a_staging(c, base, id_prd)
            st["TIPO_FUENTE"] = tipo_fuente
            st["CODIGO_INSTITUCION"] = cod
            todas.append(st)
        log(f"[{k}/{len(vi)}] {cod} {str(v.INSTITUCION)[:40]}: {len(c)} programas, {time.time() - t0:.0f}s")

    st = pd.concat(todas, ignore_index=True)
    escribir_csv(st, salida / f"staging_extraccion_{anio}.csv")
    if detalle:   # todas las tarifas leídas (segmentos, cohortes): base del panorama granular
        escribir_csv(pd.concat(detalle, ignore_index=True), salida / f"tarifas_detalle_{anio}.csv")
    ids = set(st.ID_PRGRM.astype(str))
    nz = normalizar(pd.concat([st, sn[sn.ID_PRGRM.isin(ids)]], ignore_index=True), maestro, periodos)
    dp = nz[nz.FUENTE == "DERECHOS PECUNIARIOS"].copy()
    escribir_csv(dp, salida / f"extraido_normalizado_{anio}.csv")
    dp["ID_PRGRM"] = dp.ID_PRGRM.astype("int64")
    cols = {"PRC": "PRC_EXTRAIDO", "PRD_PRC": "UNIDAD_EXTRAIDA", "PRC_HMGNZD": "SEM_EXTRAIDO", "ESTADO": "ESTADO_EXTRAIDO"}
    m = pan.merge(dp[["ID_PRGRM", "PRC", "PRD_PRC", "PRC_HMGNZD", "ESTADO", "CRUCE", "CONFLICTO", "ARCHIVO_FUENTE",
                      "PAGINA_FUENTE", "TIPO_FUENTE", "TEXTO_FUENTE"]
                     + [c for c in ("TIPO_TARIFA", "CRITERIO_PRC", "PRC_MIN", "PRC_MAX", "N_SEGMENTOS", "SEGMENTOS")
                        if c in dp]].rename(columns=cols), on="ID_PRGRM", how="left")
    m["R_EXT_BASE"] = m.SEM_EXTRAIDO / m.DP_SEM
    m["R_EXT_SNIES"] = m.SEM_EXTRAIDO / m.COSTO_SNIES_SEM
    m["SNIES_ANUAL"] = marcar_snies_anual(m)
    escribir_csv(m, salida / f"comparacion_programas_{anio}.csv")
    r = resumen(m)
    escribir_csv(r, salida / f"resumen_extraccion_instituciones_{anio}.csv")
    return r


def marcar_snies_anual(m: pd.DataFrame, tol: float = 0.02) -> pd.Series:
    """Precio extraído por crédito cuyo equivalente semestral es la mitad del costo SNIES.

    Caso Sergio Arboleda: crédito × créditos del programa = costo SNIES en especializaciones
    de dos semestres, y = 2 × costo SNIES en maestrías de cuatro: la IES reporta a SNIES el
    valor de un año académico aunque declare periodicidad semestral. El valor semestral
    extraído es el correcto para PRC_HMGNZD; la base anterior (copiada de SNIES) queda duplicada.
    """
    unidad = m.get("UNIDAD_EXTRAIDA", pd.Series("", index=m.index)).astype(str)
    return (unidad == "Credito") & (m.R_EXT_SNIES.sub(0.5).abs() <= tol)


def resumen(m: pd.DataFrame) -> pd.DataFrame:
    if "SNIES_ANUAL" not in m:
        m = m.assign(SNIES_ANUAL=marcar_snies_anual(m))
    act = m[m.ESTADO_PROGRAMA_SNIES.astype(str).str.startswith("Activ")]
    filas = []
    for cod, g in act.groupby("CODIGO_PADRE"):
        e = g[g.SEM_EXTRAIDO.notna()]
        anual = e.SNIES_ANUAL.astype(bool)
        consist = ((e.R_EXT_SNIES.sub(1).abs() <= 0.10) | (e.R_EXT_BASE.sub(1).abs() <= 0.10) | anual).mean() if len(e) else None
        filas.append({
            "CODIGO_INSTITUCION": cod,
            "INSTITUCION": g.INSTITUCION_SNIES.dropna().mode().iat[0] if g.INSTITUCION_SNIES.notna().any() else "",
            "TIPO_FUENTE": e.TIPO_FUENTE.dropna().iat[0] if len(e) and e.TIPO_FUENTE.notna().any() else "",
            "ACTIVOS_SNIES": len(g), "EXTRAIDOS": len(e),
            "COBERTURA_EXTRACCION": round(len(e) / len(g), 3) if len(g) else None,
            "COBERTURA_BASE_ANTERIOR": round(g.DP_SEM.notna().mean(), 3),
            "NUEVOS_VS_BASE": int(e.DP_SEM.isna().sum()),
            "REEMPLAZA_PROYECCION": int((e.DP_DECIMALES == True).sum()),  # noqa: E712
            "IGUAL_BASE_1PCT": int((e.R_EXT_BASE.sub(1).abs() <= 0.01).sum()),
            "DIFIERE_BASE_5PCT": int((e.R_EXT_BASE.sub(1).abs() > 0.05).sum()),
            "IGUAL_SNIES_1PCT": int((e.R_EXT_SNIES.sub(1).abs() <= 0.01).sum()),
            "FUERA_SNIES_25PCT": int((e.R_EXT_SNIES.sub(1).abs() > 0.25).sum()),
            "CONFLICTOS": int(e.CONFLICTO.astype(str).str.lower().eq("true").sum()),
            "REVISAR_NORMALIZACION": int(e.ESTADO_EXTRAIDO.astype(str).str.startswith(("REVISAR", "ERROR")).sum()),
            "SNIES_ANUAL": int(anual.sum()) if len(e) else 0,
            "PCT_CONSISTENTE": round(float(consist), 3) if consist is not None else None,
        })
    r = pd.DataFrame(filas).sort_values("ACTIVOS_SNIES", ascending=False)
    # control de calidad: menos de la mitad consistente con SNIES o la base (±10 %) -> no se usa automáticamente
    r["CALIDAD_EXTRACCION"] = ["SIN_EXTRACCION" if x == 0 else "REVISAR_EXTRACCION" if (c or 0) < UMBRAL_CALIDAD else "OK"
                               for x, c in zip(r.EXTRAIDOS, r.PCT_CONSISTENTE)]
    return r.reset_index(drop=True)

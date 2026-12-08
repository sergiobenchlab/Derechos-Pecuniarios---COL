"""Línea de comandos.

    python -m dpcol normalizar --entrada T08_PRECIOS.csv --maestro "Precios 2026(Base con histórico).csv" --salida data/salidas/2026
    python -m dpcol normalizar --entrada PRECIOS_2026_AUDITORIA.xlsx --formato ancho --maestro PRECIOS_2026_AUDITORIA.xlsx --salida data/salidas/2026
    python -m dpcol catalogo --base PRECIOS_2026_AUDITORIA.xlsx --anio 2027
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .catalogo import catalogo_inicial, fusionar, guardar
from .desde_ancho import ancho_a_largo, leer_base
from .io import escribir_csv, escribir_t08, leer_csv
from .maestro import cargar_maestro, cargar_periodos
from .normalizar import Parametros, normalizar
from .organizar import maestro_instituciones, organizar, resumen_por_institucion
from .validar import a_revisar, cobertura_por_ies, resumen_estados, variacion_anual
from .validar_documentos import programas_activos_por_institucion, validar_carpeta


def _cmd_normalizar(a: argparse.Namespace) -> int:
    periodos = cargar_periodos(a.periodos)
    maestro, dups = cargar_maestro(a.maestro)
    if a.formato == "ancho":
        staging = ancho_a_largo(leer_base(a.entrada), periodos)
    else:
        staging = leer_csv(a.entrada)
    params = Parametros(homogeneizar_snies=a.homogeneizar_snies)
    d = normalizar(staging, maestro, periodos, params)
    d = variacion_anual(d)
    if a.anios:
        d = d[d["ANIO"].isin(a.anios)]

    out = Path(a.salida)
    out.mkdir(parents=True, exist_ok=True)
    escribir_t08(d, out / "T08_PRECIOS.csv")
    escribir_csv(d, out / "auditoria_completa.csv")
    escribir_csv(a_revisar(d), out / "a_revisar.csv")
    escribir_csv(resumen_estados(d), out / "resumen_estados.csv")
    escribir_csv(cobertura_por_ies(d), out / "cobertura_por_ies.csv")
    if len(dups):
        escribir_csv(dups, out / "maestro_programas_duplicados.csv")

    print(f"Filas: {len(staging):,} leídas -> {len(d):,} escritas en {out}")
    print(resumen_estados(d).to_string(index=False))
    sin_maestro = (~d["EN_MAESTRO"]).sum()
    if sin_maestro:
        print(f"ADVERTENCIA: {sin_maestro:,} filas con ID_PRGRM que no está en el maestro")
    if len(dups):
        print(f"ADVERTENCIA: {dups['ID_PRGRM'].nunique()} ID_PRGRM duplicados en el maestro (ver maestro_programas_duplicados.csv)")
    return 0


def _cmd_catalogo(a: argparse.Namespace) -> int:
    base = leer_base(a.base)
    cat = catalogo_inicial(base, a.anio, a.anio_ref)
    destino = Path(a.salida)
    cat = fusionar(destino, cat)
    guardar(cat, destino)
    print(f"Catálogo con {len(cat)} filas en {destino}")
    return 0


def _cmd_organizar(a: argparse.Namespace) -> int:
    fuentes = []
    for f in a.fuente:
        ruta, _, anio = f.partition("::")
        fuentes.append((Path(ruta), int(anio) if anio else None))
    maestro = maestro_instituciones([r for r, _ in fuentes])
    destino = Path(a.destino)
    inv = organizar(fuentes, destino, maestro, ejecutar=not a.simular)
    inv_path = Path(a.inventario) if a.inventario else destino.parent / "inventario_documentos.csv"
    escribir_csv(inv, inv_path)
    escribir_csv(resumen_por_institucion(inv), inv_path.with_name("resumen_documentos_por_institucion.csv"))
    print(f"{'SIMULACIÓN: ' if a.simular else ''}{len(inv):,} archivos revisados; inventario en {inv_path}")
    print(inv["ESTADO"].value_counts().to_string())
    return 0


def _cmd_validar_documentos(a: argparse.Namespace) -> int:
    programas = programas_activos_por_institucion(leer_base(a.base)) if a.base else None
    docs, res = validar_carpeta(
        Path(a.documentos), a.anio, programas_por_inst=programas,
        cache=Path(a.cache) if a.cache else None, ocr=not a.sin_ocr,
        solo=set(a.solo) if a.solo else None,
    )
    out = Path(a.salida)
    escribir_csv(docs, out / f"validacion_documentos_{a.anio}.csv")
    escribir_csv(res, out / f"validacion_instituciones_{a.anio}.csv")
    print(f"{len(docs)} documentos de {len(res)} instituciones")
    print(docs["ESTADO_DOC"].value_counts().to_string())
    print(res["ESTADO_INSTITUCION"].value_counts().to_string())
    return 0


def _cmd_panorama_snies(a: argparse.Namespace) -> int:
    from .panorama import cargar_y_calcular

    prog, inst, nac = cargar_y_calcular(a.snies, a.base, a.auditoria, a.validacion, a.anio)
    out = Path(a.salida)
    escribir_csv(prog, out / f"panorama_snies_programas_{a.anio}.csv")
    escribir_csv(inst, out / f"panorama_snies_instituciones_{a.anio}.csv")
    escribir_csv(nac, out / f"panorama_snies_resumen_{a.anio}.csv")
    print(nac.to_string(index=False))
    print(prog["CLASE"].value_counts().to_string())
    return 0


def _cmd_extraer(a: argparse.Namespace) -> int:
    from .extraccion import correr

    precios = Path(a.precios)
    r = correr(precios, a.anio, a.id_prd, Path(a.base), Path(a.t08), Path(a.panorama), Path(a.salida),
               log=lambda m: print(m, flush=True))
    print(r.groupby("CALIDAD_EXTRACCION")[["ACTIVOS_SNIES", "EXTRAIDOS"]].sum().to_string())
    return 0


def _cmd_descargar(a: argparse.Namespace) -> int:
    from .descargador import ciclo

    from .descargador import actualizar_extraccion

    log = lambda m: print(m, flush=True)  # noqa: E731
    res = ciclo(Path(a.precios), a.anio, Path(a.paginas), Path(a.base) if a.base else None,
                solo=a.solo, navegador=not a.sin_navegador, log=log)
    print(res["ESTADO"].value_counts().to_string())
    if a.extraer and a.base:
        actualizar_extraccion(Path(a.precios), a.anio, Path(a.base), log=log)
    return 0


def _cmd_base_ampliada(a: argparse.Namespace) -> int:
    from .base_ampliada import correr

    correr(Path(a.base), Path(a.snies), Path(a.paginas), Path(a.salida))
    return 0


def _cmd_panorama_granular(a: argparse.Namespace) -> int:
    from .panorama_granular import correr

    correr(Path(a.precios), a.anio, Path(a.base))
    return 0


def _cmd_tablero(a: argparse.Namespace) -> int:
    from .tablero import correr

    correr(Path(a.precios), a.anio, Path(a.panorama) if a.panorama else None)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dpcol", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("normalizar", help="Normaliza precios a T08 con PRC_HMGNZD semestral y genera auditoría")
    n.add_argument("--entrada", required=True, help="CSV en formato T08/staging largo, o base ancha (con --formato ancho)")
    n.add_argument("--formato", choices=["largo", "ancho"], default="largo")
    n.add_argument("--maestro", required=True, help="Base de programas (CSV o XLSX) con créditos, períodos y periodicidad")
    n.add_argument("--periodos", default=None, help="CSV ID_PRD/ANIO/FCH_INC_PRD (por defecto config/periodos.csv)")
    n.add_argument("--salida", required=True, help="Carpeta de salida")
    n.add_argument("--anios", type=int, nargs="*", help="Filtrar años en la salida (p. ej. 2026)")
    n.add_argument("--homogeneizar-snies", action="store_true", help="Llenar también PRC_HMGNZD en filas SNIES")
    n.set_defaults(func=_cmd_normalizar)

    c = sub.add_parser("catalogo", help="Crea/actualiza el catálogo de fuentes por IES para un año")
    c.add_argument("--base", required=True, help="Base ancha de trabajo (p. ej. PRECIOS_2026_AUDITORIA.xlsx)")
    c.add_argument("--anio", type=int, required=True, help="Año a recolectar (p. ej. 2027)")
    c.add_argument("--anio-ref", type=int, default=None, help="Año del que se toman las fuentes previas (por defecto anio-1)")
    c.add_argument("--salida", default="fuentes/catalogo_fuentes.csv")
    c.set_defaults(func=_cmd_catalogo)

    o = sub.add_parser("organizar", help="Copia documentos fuente a <CÓDIGO>-<IES>/<AÑO>/ y genera inventario")
    o.add_argument("--fuente", action="append", required=True,
                   help="Carpeta origen, opcionalmente con año por defecto: 'ruta::2024'. Repetible; el orden es la prioridad ante duplicados")
    o.add_argument("--destino", required=True)
    o.add_argument("--inventario", default=None)
    o.add_argument("--simular", action="store_true", help="No copia; solo genera el inventario")
    o.set_defaults(func=_cmd_organizar)

    v = sub.add_parser("validar-documentos", help="Verifica que los actos de un año sean los correctos y estén completos")
    v.add_argument("--documentos", required=True, help="Carpeta 01_DOCUMENTOS")
    v.add_argument("--anio", type=int, required=True, help="Año de precios a validar (p. ej. 2026)")
    v.add_argument("--base", default=None, help="Base ancha para medir cobertura de programas activos")
    v.add_argument("--salida", required=True)
    v.add_argument("--cache", default=None, help="Carpeta para guardar el texto extraído/OCR y no repetirlo")
    v.add_argument("--sin-ocr", action="store_true")
    v.add_argument("--solo", nargs="*", help="Códigos de institución a validar")
    v.set_defaults(func=_cmd_validar_documentos)

    ps = sub.add_parser("panorama-snies", help="Compara costos SNIES (HECAA) con precios DP por programa e institución")
    ps.add_argument("--snies", required=True, help="Programas.xlsx descargado de la consulta pública HECAA")
    ps.add_argument("--base", required=True, help="Base ancha (mapa ID_PRGRM <-> código SNIES)")
    ps.add_argument("--auditoria", required=True, help="auditoria_completa.csv de dpcol normalizar")
    ps.add_argument("--validacion", default=None, help="validacion_instituciones_<año>.csv")
    ps.add_argument("--anio", type=int, required=True)
    ps.add_argument("--salida", required=True)
    ps.set_defaults(func=_cmd_panorama_snies)

    ex = sub.add_parser("extraer", help="Extrae precios de los documentos validados de un año (todas las IES)")
    ex.add_argument("--precios", required=True, help="Carpeta PRECIOS (con 01_DOCUMENTOS y 03_SALIDAS)")
    ex.add_argument("--anio", type=int, required=True)
    ex.add_argument("--id-prd", type=int, required=True, help="ID_PRD del año (2026 = 61)")
    ex.add_argument("--base", required=True, help="Base ancha (maestro de programas)")
    ex.add_argument("--t08", required=True, help="T08 con filas SNIES del año (referencia)")
    ex.add_argument("--panorama", required=True, help="panorama_snies_programas_<año>.csv")
    ex.add_argument("--salida", required=True)
    ex.set_defaults(func=_cmd_extraer)

    dz = sub.add_parser("descargar", help="Busca y descarga de la web los actos del año, valida y promueve")
    dz.add_argument("--precios", required=True, help="Carpeta PRECIOS (01_DOCUMENTOS, 03_SALIDAS)")
    dz.add_argument("--anio", type=int, required=True, help="Año de los precios (p. ej. 2027)")
    dz.add_argument("--paginas", default="fuentes/paginas_ies.csv", help="Sitios por institución")
    dz.add_argument("--base", help="Base ancha (para contar programas activos en la validación)")
    dz.add_argument("--solo", nargs="*", help="Códigos de institución")
    dz.add_argument("--sin-navegador", action="store_true", help="No usar el navegador para páginas con JavaScript")
    dz.add_argument("--extraer", action="store_true", help="Después de descargar: validar, extraer y resumir (fase 4)")
    dz.set_defaults(func=_cmd_descargar)

    ba = sub.add_parser("base-ampliada", help="Base + programas activos SNIES de las IES del descargador que faltan")
    ba.add_argument("--base", required=True, help="Base ancha Benchlab (CSV o XLSX)")
    ba.add_argument("--snies", required=True, help="Programas.xlsx de la consulta pública HECAA")
    ba.add_argument("--paginas", default="fuentes/paginas_ies.csv")
    ba.add_argument("--salida", required=True, help="CSV de salida (p. ej. 02_BASES/BASE_AMPLIADA_2027.csv)")
    ba.set_defaults(func=_cmd_base_ampliada)

    pg = sub.add_parser("panorama-granular", help="Una fila por programa activo: atributos, referencia y precio del año")
    pg.add_argument("--precios", required=True)
    pg.add_argument("--anio", type=int, required=True)
    pg.add_argument("--base", required=True, help="Base ampliada")
    pg.set_defaults(func=_cmd_panorama_granular)

    tb = sub.add_parser("tablero", help="Agregados del tablero (estado del precio y régimen de las públicas)")
    tb.add_argument("--precios", required=True)
    tb.add_argument("--anio", type=int, required=True)
    tb.add_argument("--panorama", help="CSV del panorama granular (por defecto 03_SALIDAS/<año>/panorama_granular_<año>.csv)")
    tb.set_defaults(func=_cmd_tablero)

    a = ap.parse_args(argv)
    return a.func(a)

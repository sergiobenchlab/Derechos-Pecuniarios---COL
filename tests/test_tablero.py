import pandas as pd

from dpcol import tablero


def _panorama():
    filas = [
        # código, institución, sector, nivel, régimen, estado, acto ref, proyectado, puntos, vp ref, vp
        ("1101", "UNIVERSIDAD NACIONAL DE COLOMBIA", "Oficial", "Posgrado", "PUNTOS_DIA_SMMLV", "PENDIENTE_INDICE",
         "11380980", "", "195", "58364", ""),
        ("1102", "UNIVERSIDAD NACIONAL DE COLOMBIA", "Oficial", "Posgrado", "PUNTOS_DIA_SMMLV", "PROYECTADO_INDICE",
         "10981740", "13494800", "220", "49917", "61340"),
        ("1101", "UNIVERSIDAD NACIONAL DE COLOMBIA", "Oficial", "Pregrado", "LIQUIDACION_INDIVIDUAL",
         "TARIFA_INDIVIDUAL", "", "", "", "", ""),
        ("9999", "OTRA PUBLICA", "Oficial", "Pregrado", "PUBLICA_SIN_CLASIFICAR", "PENDIENTE_ACTO_PUBLICA",
         "", "", "", "", ""),
        ("2000", "PRIVADA", "Privado", "Pregrado", "", "CON_ACTO", "", "", "", "", ""),
    ]
    cols = ["CODIGO_INSTITUCION", "INSTITUCION", "SECTOR", "NIVEL_ACADEMICO", "REGIMEN_TARIFA", "ESTADO_PRECIO",
            "ACTO_REF_SEM", "PRECIO_PROYECTADO_SEM", "PUNTOS_SEM", "VALOR_PUNTO_REF", "VALOR_PUNTO"]
    o = pd.DataFrame(filas, columns=cols)
    o["INDICE"] = ""
    o["NOTA_REGIMEN"] = ""
    return tablero._preparar(o)


def test_estados_por_sector_y_nivel():
    e = tablero.estados(_panorama()).set_index("CLAVE")
    assert len(e) == 3 * 3 * len(tablero.ORDEN)
    assert e.loc["Todos|Todos|CON_ACTO", "PROGRAMAS"] == 1
    assert e.loc["Oficial|Posgrado|PROYECTADO_INDICE", "PROGRAMAS"] == 1
    assert e.loc["Oficial|Todos|PENDIENTE_INDICE", "TOTAL_GRUPO"] == 4


def test_regimen_publicas_separa_sedes_de_la_nacional_por_puntos():
    r = tablero.regimen_publicas(_panorama()).set_index("INSTITUCION")
    assert "UNIVERSIDAD NACIONAL DE COLOMBIA · SEDE MEDELLÍN" in r.index
    med = r.loc["UNIVERSIDAD NACIONAL DE COLOMBIA · SEDE MEDELLÍN"]
    assert (med.PUNTOS_MEDIANA, med.VALOR_PUNTO_REF, med.VALOR_PUNTO) == (220, 49917, 61340)
    assert r.loc["UNIVERSIDAD NACIONAL DE COLOMBIA", "REGIMEN_TARIFA"] == "LIQUIDACION_INDIVIDUAL"
    assert r.index[-1] == tablero.OTRAS
    assert "PRIVADA" not in r.index

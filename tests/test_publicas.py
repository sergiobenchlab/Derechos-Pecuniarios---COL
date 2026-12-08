"""Universidades públicas: régimen tarifario, índices, actos de referencia, USCO y tablas por estrato."""
import pandas as pd

from dpcol import regimen, tarifas
from dpcol.adaptadores_inst import por_estrato, segmentos_estrato, usco
from dpcol.descargador import _aceptar_fecha_base, promover, puntaje
from dpcol.extraer import Cruzador, Programa, consolidar


def test_factor_indice_smmlv_e_ipc():
    assert round(tarifas.factor_indice("SMMLV", 2026), 4) == round(1_750_905 / 1_423_500, 4)
    assert tarifas.factor_indice("IPC", 2026) == 1.051          # IPC de diciembre de 2025
    assert tarifas.factor_indice("IPC", 2027) is None           # IPC 2026: se publica en enero de 2027
    assert tarifas.factor_indice("SMMLV", 2027) is None and tarifas.factor_indice("", 2027) is None


def test_regimen_por_institucion_nivel_y_sector():
    d = pd.DataFrame({"CODIGO_INSTITUCION": ["1101", "1101.0", "1114", "1206", "1110", "1701"],
                      "NIVEL_ACADEMICO": ["Pregrado", "Posgrado", "Posgrado", "Pregrado", "Pregrado", "Pregrado"],
                      "SECTOR": ["Oficial"] * 5 + ["Privado"]})
    r = regimen.asignar(d).REGIMEN_TARIFA.tolist()
    assert r == ["LIQUIDACION_INDIVIDUAL", "PUNTOS_DIA_SMMLV", "UNIDADES_SMMLV", "INDEXADO_ACTO_ANUAL",
                 "PUBLICA_SIN_CLASIFICAR", "ANUAL_ACTO"]


def test_puntaje_reconoce_erratas_y_terminos_de_publicas():
    assert puntaje("https://x.edu.co/Resolucion-valores-pecunarios-2026.pdf", "", 2027) >= 5
    assert puntaje("https://x.edu.co/liquidacion-matricula-smmlv-2027.pdf", "Acuerdo", 2027) >= 5


def test_promover_acto_vigente_del_anio_anterior_solo_para_publicas(tmp_path):
    cand, docs = tmp_path / "cand", tmp_path / "docs"
    for cod in ("1114", "1701"):
        f = cand / f"{cod}-X" / "2027" / f"{cod}_2027_web_valores.pdf"
        f.parent.mkdir(parents=True)
        f.write_bytes(cod.encode())
    v = pd.DataFrame({"CODIGO_INSTITUCION": ["1114", "1701"], "ESTADO_DOC": ["VIGENCIA_DISTINTA"] * 2,
                      "VIGENCIA_DETECTADA": ["2026", "2026"], "OBSERVACIONES": ["VIGENCIA_DISTINTA"] * 2,
                      "RUTA": ["1114-X/2027/1114_2027_web_valores.pdf", "1701-X/2027/1701_2027_web_valores.pdf"],
                      "ACTO": ["", ""]})
    out = promover(v, cand, docs, 2027, referencia={"1114"}, log=lambda *_: None)
    assert out.ESTADO_PROMOCION.tolist() == ["PROMOVIDO_REFERENCIA"]
    assert (docs / "1114-X" / "2026" / "1114_2027_web_valores.pdf").exists()


_PAG_PREGRADO = """USCO  -  PROGRAMAS SEDE NEIVA
CODIGO
SNIES
 MATRICULA
MAXIMA-
PROYECTADA
2026
ADMINISTRACION DE EMPRESAS (DIURNA)
19765
4.017.398
$
ADMINISTRACION DE EMPRESAS (NOCTURNA)
19765
4.006.676
$
MEDICINA
338
5.484.268
$
Fuente: SILSA"""

_PAG_POSGRADO = """ ACUERDO 003
DEL 15 DE ENERO
PROGRAMA
VALOR EN
SMMLV
CODIGO
SNIES
 VALOR
MATRICULA
POSTGRADO
VIGENCIA 2026
DOCTORADO EN AGROINDUSTRIA Y DESARROLLO AGRICOLA
SOSTENIBLE
9,00
103656
13.464.887
$
ESPECIALIZACION EN ESTADISTICA
4,00
106736
5.984.394
$"""


def _cruz(*progs):
    return Cruzador([Programa(i, s, n, nivel=nv) for i, s, n, nv in progs])


def test_usco_maxima_por_programa_y_posgrado_en_smmlv():
    cruz = _cruz((1, 19765, "ADMINISTRACION DE EMPRESAS", "Universitario"), (2, 338, "MEDICINA", "Universitario"),
                 (3, 103656, "DOCTORADO EN AGROINDUSTRIA", "Doctorado"), (4, 106736, "ESPECIALIZACION EN ESTADISTICA",
                                                                       "Especialización universitaria"))
    filas = usco("x.pdf", cruz, paginas=["portada", _PAG_PREGRADO, _PAG_POSGRADO])
    c = consolidar(filas).set_index("ID_PRGRM")
    assert c.loc[1, "PRC"] == 4_017_398 and c.loc[1, "N_SEGMENTOS"] == 2          # diurna y nocturna: la mayor
    assert c.loc[1, "TIPO_TARIFA"] == "MAXIMA_LIQUIDACION"
    assert c.loc[2, "PRC"] == 5_484_268 and c.loc[2, "N_SEGMENTOS"] == 1
    assert c.loc[3, "PRC"] == 13_464_887 and "9 SMMLV" in c.loc[3, "TEXTO_FILA"]
    assert c.loc[4, "PRC"] == 5_984_394


def test_tabla_por_estrato_en_pesos_y_smmlv():
    pags = ["Artículo 2. Valor de la matrícula de pregrado por semestre:\n"
            "Estrato 1 y 2  $ 450.000\nEstrato 3  $ 900.000\nEstrato 4  1,5 SMMLV\nEstrato 5 o más  3 SMMLV"]
    segs = dict((s, v) for s, v, _ in segmentos_estrato(pags, 2026))
    assert segs["Estrato 1 y 2"] == 450_000 and segs["Estrato 4"] == round(1.5 * 1_750_905)
    assert segs["Estrato 5 o más"] == round(3 * 1_750_905)
    assert segmentos_estrato(pags, 2027)[-1][0] == "Estrato 3"   # SMMLV 2027 sin decretar: se omiten
    cruz = _cruz((1, 10, "DERECHO", "Universitario"), (2, 11, "MAESTRIA EN DERECHO", "Maestría"))
    c = consolidar(por_estrato()("x.pdf", cruz, paginas=pags))
    assert c.ID_PRGRM.tolist() == [1] and c.PRC.iat[0] == round(3 * 1_750_905)
    assert c.TIPO_TARIFA.iat[0] == "ESTRATO" and c.N_SEGMENTOS.iat[0] == 4


def test_panorama_proyecta_con_indice_y_marca_estados():
    from dpcol.panorama_granular import construir
    reg = pd.DataFrame({"CODIGO_INSTITUCION": ["50", "60"], "NIVEL_ACADEMICO": ["Todos", "Todos"],
                        "REGIMEN": ["INDEXADO_ACTO_ANUAL", "LIQUIDACION_INDIVIDUAL"], "INDICE": ["IPC", ""],
                        "PUBLICACION": ["", ""], "FUENTE": ["", ""], "NOTA": ["", ""]})
    base = pd.DataFrame({"ID_PRGRM": [1, 2, 3, 4], "CÓDIGO_INSTITUCIÓN_PADRE": [50, 50, 60, 70],
                         "SECTOR": ["Oficial"] * 4, "NIVEL_ACADÉMICO": ["Pregrado"] * 4})
    pan = pd.DataFrame({"ID_PRGRM": ["1", "2", "3", "4"], "CODIGO_SNIES": ["1", "2", "3", "4"],
                        "INSTITUCION_SNIES": ["A", "A", "B", "C"], "PROGRAMA_SNIES": ["X", "Y", "Z", "W"],
                        "NIVEL_SNIES": ["Universitario"] * 4, "MODALIDAD_SNIES": ["Presencial"] * 4,
                        "PERIODICIDAD_SNIES": ["Semestral"] * 4, "ESTADO_PROGRAMA_SNIES": ["Activo"] * 4,
                        "DP_SEM": ["", "", "", ""], "COSTO_SNIES_SEM": ["", "900000,0", "500000,0", "700000,0"]})
    ref = pd.DataFrame({"ID_PRGRM": ["1"], "SEM_EXTRAIDO": ["1000000,0"]})
    o = construir(base, pan, None, None, 2026, referencia=ref, regimen_tab=reg).set_index("ID_PRGRM")
    assert o.loc[1, "FUENTE_REF"] == "ACTO 2025" and o.loc[1, "PRECIO_PROYECTADO_SEM"] == 1_051_000
    assert o.loc[1, "ESTADO_PRECIO"] == "PROYECTADO_INDICE"
    assert o.loc[2, "ESTADO_PRECIO"] == "PENDIENTE_ACTO_PUBLICA"   # solo referencia SNIES: no se proyecta
    assert o.loc[3, "ESTADO_PRECIO"] == "TARIFA_INDIVIDUAL"
    assert o.loc[4, "ESTADO_PRECIO"] == "PENDIENTE_ACTO_PUBLICA"   # oficial sin clasificar
    o27 = construir(base, pan, None, None, 2027, referencia=ref, regimen_tab=reg).set_index("ID_PRGRM")
    assert o27.loc[1, "ESTADO_PRECIO"] == "PENDIENTE_INDICE"         # IPC 2026 aún sin publicar


def test_referencia_acepta_acto_con_fecha_del_acuerdo_base():
    docs = pd.DataFrame({
        "CODIGO_INSTITUCION": ["1114", "1206"], "INSTITUCION": ["USCO", "UDENAR"], "CARPETA_ANIO": [2026, 2026],
        "ESTADO_DOC": ["FECHA_FUERA_DE_RANGO", "FECHA_FUERA_DE_RANGO"], "OBSERVACIONES": ["FECHA_FUERA_DE_RANGO", ""],
        "VIGENCIA_DETECTADA": ["2026", "2024"], "VALORES_DINERO": [80, 80], "ACTO": ["ACUERDO 0010 de 2024"] * 2,
        "FECHA_EXPEDICION": ["2024-03-01"] * 2, "RUTA": ["a.pdf", "b.pdf"], "PROGRAMAS_ACTIVOS": [100, 50]})
    d, v = _aceptar_fecha_base(docs, pd.DataFrame(), 2026)
    assert d.ESTADO_DOC.tolist() == ["FECHA_TEMPRANA", "FECHA_FUERA_DE_RANGO"]  # solo si la vigencia es la del año
    assert "FECHA_ACTO_BASE" in d.OBSERVACIONES[0]
    assert v.set_index("CODIGO_INSTITUCION").loc["1114", "ESTADO_INSTITUCION"] == "COMPLETO"


def test_valor_del_punto_unal_por_sede():
    from dpcol.puntos_unal import valor_punto
    assert valor_punto("Bogotá", 2026) == 58_364          # SMMLV 2026 / 30 (publicado por la sede)
    assert valor_punto("Medellín", 2026) == 49_917        # SMMLV 2025 / 30 × (1 + IPC 2024) (publicado por la sede)
    assert valor_punto("Medellín", 2027) == round(1_750_905 / 30 * 1.051)
    assert valor_punto("Bogotá", 2027) is None            # SMMLV 2027 sin decretar
    assert valor_punto("Manizales", 2026) is None         # sin fuente verificada


def test_panorama_posgrado_unal_por_puntos():
    from dpcol.panorama_granular import construir
    from dpcol.puntos_unal import precios
    reg = pd.DataFrame({"CODIGO_INSTITUCION": ["1101", "1102", "1103"], "NIVEL_ACADEMICO": ["Posgrado"] * 3,
                        "REGIMEN": ["PUNTOS_DIA_SMMLV"] * 3, "INDICE": ["SMMLV", "SMMLV_ANT_IPC", ""],
                        "PUBLICACION": [""] * 3, "FUENTE": [""] * 3, "NOTA": [""] * 3})
    base = pd.DataFrame({"ID_PRGRM": [1, 2, 3, 4], "CÓDIGO_INSTITUCIÓN_PADRE": [1101, 1102, 1103, 1101],
                         "SECTOR": ["Oficial"] * 4, "NIVEL_ACADÉMICO": ["Posgrado"] * 4})
    pan = pd.DataFrame({"ID_PRGRM": ["1", "2", "3", "4"], "CODIGO_SNIES": ["53271", "200", "300", "400"],
                        "INSTITUCION_SNIES": ["UN"] * 4, "PROGRAMA_SNIES": ["TS", "M", "Z", "Esp. médica"],
                        "NIVEL_SNIES": ["Maestría"] * 4, "MODALIDAD_SNIES": ["Presencial"] * 4,
                        "PERIODICIDAD_SNIES": ["Semestral"] * 4, "ESTADO_PROGRAMA_SNIES": ["Activo"] * 4,
                        "DP_SEM": [""] * 4, "COSTO_SNIES_SEM": ["9500000,0"] * 4})
    tabla = pd.DataFrame({"CODIGO_SNIES": ["53271", "200", "300", "400"], "SEDE": ["Bogotá", "Medellín", "Manizales", "Bogotá"],
                          "PUNTOS_TOTAL": ["190", "190", "190", "380"], "PERIODO": ["Semestral"] * 3 + ["Anual"]})
    from dpcol.puntos_unal import leer
    import io
    t = leer(io.StringIO(tabla.to_csv(sep=";", index=False)))
    o = construir(base, pan, None, None, 2026, regimen_tab=reg, puntos=precios(2026, t)).set_index("ID_PRGRM")
    assert o.loc[1, "FUENTE_REF"] == "PUNTOS 2025" and o.loc[1, "ACTO_REF_SEM"] == 190 * round(1_423_500 / 30)
    assert o.loc[1, "PRECIO_PROYECTADO_SEM"] == 190 * 58_364 and o.loc[1, "ESTADO_PRECIO"] == "PROYECTADO_INDICE"
    assert o.loc[4, "PUNTOS_SEM"] == 190                          # especialidad médica: puntos anuales / 2
    o27 = construir(base, pan, None, None, 2027, regimen_tab=reg, puntos=precios(2027, t)).set_index("ID_PRGRM")
    assert o27.loc[1, "ACTO_REF_SEM"] == 190 * 58_364 and o27.loc[1, "ESTADO_PRECIO"] == "PENDIENTE_INDICE"
    assert o27.loc[2, "ACTO_REF_SEM"] == 190 * 49_917 and o27.loc[2, "ESTADO_PRECIO"] == "PROYECTADO_INDICE"
    assert o27.loc[3, "FUENTE_REF"] == "SNIES" and o27.loc[3, "ESTADO_PRECIO"] == "PENDIENTE_ACTO_PUBLICA"

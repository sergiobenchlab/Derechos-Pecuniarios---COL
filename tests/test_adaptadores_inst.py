from dpcol import adaptadores_inst as ai
from dpcol.extraer import Cruzador, Programa


def _cruz(*progs):
    return Cruzador([Programa(i, cod, n, mun, mod, niv) for i, (cod, n, mun, mod, niv) in enumerate(progs, start=1)])


def _por_id(filas):
    return {f["ID_PRGRM"]: (f["PRC"], f["PRD_PRC"]) for f in filas}


def test_dinero_tolerante_a_ocr():
    assert ai.dinero("$ 10.144,100") == [10144100.0]
    assert ai.dinero("$ 16 580 000") == [16580000.0]
    assert ai.dinero("($4’370.822)") == [4370822.0]
    assert ai.dinero("en $1,231,000, lo que") == [1231000.0]
    assert ai.dinero("5,51%") == []


def test_escuelaing_posgrado_credito_con_excepcion():
    cruz = _cruz((1, "ESPECIALIZACION EN ESTRUCTURAS", "", "Presencial", "Especialización universitaria"),
                 (2, "ESPECIALIZACION EN ECONOMIA PARA INGENIEROS", "", "Presencial", "Especialización universitaria"),
                 (3, "INGENIERIA CIVIL", "", "Presencial", "Universitario"))
    txt = ("Derechos de Matrícula 2026 para los Programas de Posgrado ... aprobó el valor del crédito académico ... "
           "Fijar el valor del crédito académico de los programas de posgrado ... para el año\n2026 en $1,100,000, "
           "lo que representa un aumento del 5 %, a excepción de la Especialización\nen Economía para Ingenieros, "
           "cuyo valor es de $900,000, con un aumento del 4,96 %.")
    r = _por_id(ai.escuelaing("x.pdf", cruz, paginas=[txt]))
    assert r == {1: (1100000.0, "Credito"), 2: (900000.0, "Credito")}


def test_escuelaing_pregrado_matricula_maxima():
    cruz = _cruz((1, "INGENIERIA CIVIL", "", "", "Universitario"), (2, "ECONOMIA", "", "", "Universitario"),
                 (3, "MATEMATICAS", "", "", "Universitario"))
    txt = ("Derechos de Matrícula 2026 para los Programas de Pregrado ... La matrícula máxima será de $15.000.000 para "
           "los programas de\ningeniería*, $11.000.000 para los programas de economía y administración de empresas y\n"
           "$8.000.000 para el programa de matemáticas.")
    r = _por_id(ai.escuelaing("x.pdf", cruz, paginas=[txt]))
    assert r == {1: (15000000.0, "Semestral"), 2: (11000000.0, "Semestral"), 3: (8000000.0, "Semestral")}


def test_eia_nombre_y_valor_en_lineas_separadas():
    cruz = _cruz((1, "ESPECIALIZACION EN FINANZAS CORPORATIVAS", "", "", "Especialización universitaria"),
                 (2, "INGENIERIA CIVIL", "", "", "Universitario"))
    txt = ("MATRÍCULAS DE PROGRAMAS DE POSTGRADO\nEspecialización en Finanzas Corporativas \n$ 16 000 000 \n7,3% \n"
           "MATRÍCULAS DE PROGRAMAS DE PREGRADO\nIngeniería Civil \n$ 14 000 000 \n7,3% \n"
           "OTROS DERECHOS PECUNIARIOS DE PREGRADO\nDerechos de grado \n$ 1 212 000 \n")
    assert _por_id(ai.eia("x.pdf", cruz, paginas=[txt])) == {1: (16000000.0, "Semestral"), 2: (14000000.0, "Semestral")}


def test_valor_unico_fessanjose_y_tecmd():
    cruz = _cruz((1, "A", "", "", "Tecnológico"), (2, "B", "", "", "Universitario"))
    t1 = ("Artículo Primero: Establecer el valor de la matricula por estudiante para todos los\nProgramas Académicos, "
          "para el año 2026 de: CUATRO MILLONES ($4’000.000).")
    assert set(_por_id(ai.fessanjose("x.pdf", cruz, paginas=[t1])).values()) == {(4000000.0, "Semestral")}
    t2 = "Derechos de matrícula de programa semestral nuevos con \nregistro calificado del año 2023 y 2024. \n$  2,500,000 \n5,47%"
    assert set(_por_id(ai.tecmd("x.pdf", cruz, paginas=[t2])).values()) == {(2500000.0, "Semestral")}


def test_konrad_toma_valor_2026_de_estudiantes_nuevos():
    cruz = _cruz((1, "PSICOLOGIA", "", "", "Universitario"))
    txt = ("a) Programa de Psicología: \nPSICOLOGÍA \nValor matrícula por \nsemestre en 2025 \nValor matrícula aprobada \n"
           "por semestre para 2026 \nEstudiantes Nuevos \n 7.000.000 \n7.400.000 \nEstudiantes Antiguos que pagaron: \n"
           " 6.900.000 \n7.300.000 \n")
    assert _por_id(ai.konrad("x.pdf", cruz, paginas=[txt])) == {1: (7400000.0, "Semestral")}


def test_juan_de_castellanos_valor_antes_del_nombre():
    cruz = _cruz((1, "MEDICINA VETERINARIA", "", "", "Universitario"), (2, "DERECHO", "", "", "Universitario"))
    txt = ("matrícula ordinaria semestral en ocho millones ciento catorce mil pesos m/cte.\n($8.100.000) para los "
           "estudiantes del programa de MEDICINA VETERINARIA. El\nvalor ... ($6.000.000) para los estudiantes del "
           "programa de DERECHO. El valor de la")
    assert _por_id(ai.juandecastellanos("x.pdf", cruz, paginas=[txt])) == {1: (8100000.0, "Semestral"),
                                                                         2: (6000000.0, "Semestral")}


def test_cesmag_calcula_2026_si_la_columna_es_ilegible():
    cruz = _cruz((1, "ADMINISTRACION DE EMPRESAS", "", "", "Universitario"),
                 (2, "INGENIERIA DE SISTEMAS", "", "", "Universitario"))
    txt = ("ARTÍCULO 1. DERECHOS DE MATRÍCULA\n"
           "ADMINISTRACIÓN DE EMPRESAS | 200.000] 200.000 | 551%] 150%| 124%| 675%| 213.000 | 213.000|\n"
           "INGENIERÍA DE SISTEMAS | 240.000] 240000] 551%| 1,50%] 1,16%| 6,67% :\n"
           "ARTÍCULO 2. VALOR A COBRAR POR OTROS DERECHOS PECUNIARIOS\n")
    r = _por_id(ai.lineas_cesmag({3: txt}, cruz))
    assert r[1] == (213000.0, "Credito")                     # explícito
    assert r[2] == (round(240000 * 1.0667, -3), "Credito")   # 2025 × (1 + incremento)


def test_sanmartin_sede_y_distancia_por_ciudad():
    cruz = _cruz((1, "MEDICINA", "BOGOTA D.C.", "Presencial", "Universitario"),
                 (2, "MEDICINA", "CALI", "Presencial", "Universitario"),
                 (3, "CONTADURIA PUBLICA", "CALI", "A distancia", "Universitario"))
    txt = ("ARTÍCULO 1: Fijar ... Sede Bogotá\nSEDE BOGOTA\nMedicina $ 19.000.000\n"
           "ARTÍCULO 4: Fijar ... Sede de Cali\nSEDE CALI :\nMedicina $ 14.000.000\n"
           "ARTÍCULO 7: opciones de grado\nSEDE BOGOTA - Curso\nDerecho S 865.600\n"
           "ARTÍCULO 14: distancia\nCONTADURÍA PÚBLICA\nCentros de Atención Tutorial-CAT\nCali S 2.600.000\n")
    r = _por_id(ai.sanmartin("x.pdf", cruz, paginas=[txt]))
    assert r == {1: (19000000.0, "Semestral"), 2: (14000000.0, "Semestral"), 3: (2600000.0, "Semestral")}


def test_numero_articulo_ocr_en_orden():
    leidos, ant = [], 0
    for tok in ["10", "20", "40", "50", "66", "7", "9", "fo", "11", "12", "13", "140", "17", "19", "200", "21"]:
        ant = ai.numero_articulo(tok, ant)
        leidos.append(ant)
    assert leidos == [1, 2, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 17, 19, 20, 21]


def test_upb_bloques_con_codigo_snies(monkeypatch):
    from dpcol import extraer
    cruz = _cruz((9385, "ARQUITECTURA", "MONTERIA", "Presencial", "Universitario"))
    txt = ("ALUMNOS CONTINUOS Y REINTEGROS\n ARQUITECTURA (SNIES 9385)\n CATEGORÍA MATRÍCULA PROMEDIO VALOR CRÉDITO\n"
           "   A   9.009.216   563.076\n   B   8.341.216   521.326\nALUMNOS NUEVOS Y TRANSFERENCIAS\n"
           " ARQUITECTURA (SNIES 9385)\n TASA ÚNICA   7.865.888   491.618\n")
    monkeypatch.setattr(extraer, "paginas_layout", lambda r: [txt])
    f = ai.upb("x.pdf", cruz)
    assert [(x["PRC"], x["COHORTE"], x.get("SEGMENTO", "")) for x in f] == [
        (9009216.0, "antiguos", "Categoría A"), (8341216.0, "antiguos", "Categoría B"), (7865888.0, "nuevos", "")]
    # el estándar del programa sigue siendo la tasa de estudiantes nuevos; las categorías quedan como detalle
    c = extraer.consolidar([dict(x, ARCHIVO="x.pdf") for x in f])
    assert c.PRC.iat[0] == 7865888.0 and c.TIPO_TARIFA.iat[0] == "UNICA"


def test_consolidar_tarifa_diferenciada_toma_la_plena_y_guarda_segmentos():
    from dpcol import extraer
    filas = [{"ID_PRGRM": 1, "PRC": v, "PRD_PRC": "Semestral", "PAGINA": 1, "METODO": "adaptador", "CRUCE": "adaptador_x",
              "COHORTE": "nuevos", "SEGMENTO": s, "TIPO_TARIFA": "ESTRATO", "TEXTO_FILA": ""}
             for s, v in [("Estrato 1", 1_000_000), ("Estrato 3", 2_500_000), ("Estrato 6", 6_000_000)]]
    c = extraer.consolidar(filas).iloc[0]
    assert (c.PRC, c.PRC_MIN, c.PRC_MAX, c.N_SEGMENTOS) == (6_000_000, 1_000_000, 6_000_000, 3)
    assert c.CRITERIO_PRC == "TARIFA_PLENA_MAXIMA" and c.TIPO_TARIFA == "ESTRATO" and not c.CONFLICTO
    assert c.SEGMENTOS.startswith("Estrato 1: 1,000,000")


def test_homonimos_uao_hibrida_y_posgrado_virtual():
    cruz = _cruz((1, "ARQUITECTURA", "", "Presencial", "Universitario"),
                 (2, "ARQUITECTURA", "", "Dual", "Universitario"),
                 (3, "CINE", "", "Presencial", "Universitario"),
                 (4, "CINE", "", "Virtual", "Universitario"),
                 (5, "ESPECIALIZACION EN FINANZAS", "", "Presencial", "Especialización universitaria"),
                 (6, "ESPECIALIZACION EN FINANZAS", "", "Virtual", "Especialización universitaria"))
    filas = [ai._fila(cruz.programas[0], 9_000_000, "Semestral", 1, "adaptador_uao_art2", "x"),
             ai._fila(cruz.programas[2], 10_000_000, "Semestral", 1, "adaptador_uao_art2", "x"),
             ai._fila(cruz.programas[4], 8_000_000, "Semestral", 1, "adaptador_uao_art14", "x")]
    extra = {f["ID_PRGRM"]: f["PRC"] for f in ai.homonimos_uao(filas, cruz)}
    assert extra == {2: 9_000_000, 6: 8_000_000}     # dual y posgrado virtual sí; pregrado virtual no


def test_prefijo_de_nivel_con_ruido_ocr():
    for n in ["esdecializacion en finanzas", "esoecializacion en finanzas", "especializacion en finanzas",
              "sne ializacion en finanzas"]:
        assert ai._RE_PREFIJO_NIVEL.sub("", n) == "finanzas", n
    assert ai._RE_PREFIJO_NIVEL.sub("", "tecnologia en gestion administrativa") == "gestion administrativa"


def test_sanmartin_posgrado_por_posicion_semestral_y_anual():
    cruz = _cruz((1, "ESPECIALIZACION EN MEDICINA DE FAUNA SILVESTRE", "Santiago de Cali", "Presencial-Virtual",
                  "Especialización universitaria"),
                 (2, "ESPECIALIZACION EN PRODUCCION ANIMAL", "Santiago de Cali", "Presencial-Virtual",
                  "Especialización universitaria"),
                 (3, "ESPECIALIZACION EN MEDICINA INTERNA", "Bogotá, D.C.", "Presencial", "Especialización universitaria"),
                 (4, "MEDICINA", "Bogotá, D.C.", "Presencial", "Universitario"))
    # psm 4 daña el comienzo de la fila de Fauna; psm 6 la lee bien pero pierde el valor de Producción
    psm4 = [("ARTÍCULO 23: Fijar ... matrícula semestral", 1650, 1700),
            ("o en Medicina de Fauna Silvestre , sedes Bogotá, Cali, Puerto $ A ORÓD", 1964, 2042),
            ("Especialización en producción animal- Puerto Colombia y Cali $ 8.674.900", 2070, 2123),
            ("ARTÍCULO 24: Fijar ... matrícula anual", 2319, 2391),
            ("Especialización en Medicina Interna, Sede Bogotá S 47.823.700", 2551, 2603)]
    psm6 = [("ARTÍCULO 23: Fijar ... matrícula semestral", 1650, 1700),
            ("Especialización en cirugía de Tejidos Blandos, Sede Bogotá S 12.233.900", 1899, 1956),
            ("Especialización en Medicina de Fauna Silvestre , Sedes Bogotá, Cali, Puerto $ 10.009.600", 1964, 2042),
            ("Colombia o", 2005, 2052)]
    valores = [(12233900.0, 1940), (10009600.0, 2028), (8674900.0, 2108), (47823700.0, 2588)]
    filas = []
    for texto, art, valor in ai.filas_tabla_por_posicion({4: psm4, 6: psm6}, valores):
        filas += ai._cruce_posgrado_sm(texto, valor, ai._ART_POSGRADO_SM[art], cruz, 16, art)
    assert _por_id(filas) == {1: (10009600.0, "Semestral"), 2: (8674900.0, "Semestral"), 3: (47823700.0, "Anual")}

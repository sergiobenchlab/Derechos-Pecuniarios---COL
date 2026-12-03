from dpcol.extraer import Cruzador, Programa, consolidar, escala_documento, extraer_lineas, extraer_valor_unico, montos


def _cruz():
    return Cruzador([
        Programa(1, 2051, "ADMINISTRACION DE EMPRESAS", "Soacha"),
        Programa(2, 9001, "ADMINISTRACION DE EMPRESAS", "Bogotá, D.C."),
        Programa(3, 100, "ANTROPOLOGIA"),
        Programa(4, 101, "ESPECIALIZACION EN GERENCIA DE PROYECTOS"),
        Programa(5, 102, "ARTES LIBERALES EN CIENCIAS SOCIALES"),
    ])


def test_montos():
    assert montos("Neto $ 14.714.000| $14.714.000") == [14714000.0, 14714000.0]
    assert montos("Créditos 140 año 2026") == []
    assert montos("$8'450.000") == [8450000.0]


def test_lineas_rosario_ignora_descuento_y_neto():
    pag = ("Antropología $ 14.340.000| $ 14.340.000\n(-) Descuento $ 1.775.000 $ 1.775.000\n"
           "Neto $ 12.565.000| $12.565.000\nArtes Liberales en Ciencias Sociales $ 14.482.000| $ 14.482.000\n"
           "Gerencia de Proyectos $ 9.100.000\n")
    f = extraer_lineas([pag], _cruz())
    got = {(r["ID_PRGRM"], r["PRC"], r["CRUCE"]) for r in f}
    assert got == {(3, 14340000.0, "nombre_exacto"), (5, 14482000.0, "nombre_exacto"), (4, 9100000.0, "nombre_sin_nivel")}


def test_cruce_por_codigo_y_municipio():
    c = _cruz()
    assert c.por_codigo(["2051", "Administración de Empresas", "Presencial", "Soacha"]).id_prgrm == 1
    cands, tipo = c.por_nombre("Administración de Empresas", contexto="Presencial Bogotá, D.C.")
    assert [p.id_prgrm for p in cands] == [2] and "municipio" in tipo
    cands, tipo = c.por_nombre("Administración de Empresas")
    assert len(cands) == 2 and tipo.endswith("_multiple")


def test_consolidar_prioriza_codigo_y_marca_conflicto():
    filas = [
        {"ID_PRGRM": 1, "PRC": 5274600.0, "PRD_PRC": "Semestral", "PAGINA": 2, "METODO": "tabla", "CRUCE": "codigo_snies", "ENCABEZADO": "", "TEXTO_FILA": ""},
        {"ID_PRGRM": 1, "PRC": 6329500.0, "PRD_PRC": "Semestral", "PAGINA": 9, "METODO": "lineas", "CRUCE": "nombre_exacto_multiple", "ENCABEZADO": "", "TEXTO_FILA": ""},
        {"ID_PRGRM": 3, "PRC": 14340000.0, "PRD_PRC": "Semestral", "PAGINA": 1, "METODO": "lineas", "CRUCE": "nombre_exacto", "ENCABEZADO": "", "TEXTO_FILA": ""},
        {"ID_PRGRM": 3, "PRC": 14000000.0, "PRD_PRC": "Semestral", "PAGINA": 3, "METODO": "lineas", "CRUCE": "nombre_exacto", "ENCABEZADO": "", "TEXTO_FILA": ""},
    ]
    c = consolidar(filas).set_index("ID_PRGRM")
    assert c.loc[1, "PRC"] == 5274600.0 and not c.loc[1, "CONFLICTO"]
    assert c.loc[3, "CONFLICTO"]


def test_rosario_posgrado_credito_nombre_partido_y_ocr():
    c = Cruzador([
        Programa(10, 1, "ESPECIALIZACION EN GERENCIA DE MARKETING PARA ENTORNOS DIGITALES"),
        Programa(11, 2, "MAESTRIA EN FILOSOFIA"),
        Programa(12, 3, "DOCTORADO EN FILOSOFIA"),
        Programa(13, 4, "ESPECIALIZACION EN DERECHO AMBIENTAL"),
        Programa(14, 5, "ESPECIALIZACION EN DERECHO LABORAL"),
    ])
    pag = ("ESCUELA DE ADMINISTRACIÓN\nNúmero — valor Crédito 2026-1 y 2026-2\nCréditos\n"
           "Especialización en Gerencia de Marketing para Entornos 25 $ 1.578.000\nDigitales\n"
           "Maestría en Filosofía 36 $975.000\n"
           "Múmero Valor semestre 2026-1\nDoctorado en Filosofía 8 515.858.000\n"
           "Especialización en Derecho 25 $ 930.000\n")
    got = {r["ID_PRGRM"]: (r["PRC"], r["PRD_PRC"]) for r in extraer_lineas([pag], c)}
    assert got[10] == (1578000.0, "Credito")
    assert got[11] == (975000.0, "Credito")
    assert got[12] == (15858000.0, "Semestral")
    assert 13 not in got and 14 not in got  # "Derecho" a secas no se asigna por aproximación


def test_valor_unico_mq_rosario():
    c = Cruzador([Programa(20, 1, "ESPECIALIZACION EN ANESTESIOLOGIA", nivel="Especialización médico quirúrgica"),
                  Programa(21, 2, "ESPECIALIZACION EN PEDIATRIA", nivel="Especialización médico quirúrgica"),
                  Programa(22, 3, "ESPECIALIZACION EN FINANZAS", nivel="Especialización universitaria")])
    pags = ["Universidad del Rosario ACUERDO 325 (19 de noviembre de 2025) Por el cual se fijan los valores de matrícula "
            "para los estudiantes de las especialidades médicas y quirúrgicas para el año 2026",
            "Acuerdo 325 - precios especializaciones MQ 2026, página 2\nMatrícula $21.855.000\nCrédito Core $2.318.000"]
    f = extraer_valor_unico(pags, c)
    assert {r["ID_PRGRM"] for r in f} == {20, 21} and all(r["PRC"] == 21855000 for r in f)
    # si otro documento trae precio por nombre exacto, ese gana
    filas = f + [{"ID_PRGRM": 20, "PRC": 25_000_000.0, "PRD_PRC": "Semestral", "PAGINA": 1, "METODO": "lineas",
                  "CRUCE": "nombre_exacto", "ENCABEZADO": "", "TEXTO_FILA": ""}]
    assert consolidar(filas).set_index("ID_PRGRM").loc[20, "PRC"] == 25_000_000.0


def test_xlsx_con_codigo_y_extraordinaria(tmp_path):
    import pandas as pd
    from dpcol.extraer import extraer_xlsx
    ruta = tmp_path / "t.xlsx"
    pd.DataFrame([["SNIES", "Programa", "Valor matrícula ordinaria 2026", "Valor extraordinaria"],
                  [2051, "Administración de Empresas", 5274600, 6329500],
                  [100, "Antropología", 14340000, 15000000]]).to_excel(ruta, header=False, index=False)
    got = {r["ID_PRGRM"]: (r["PRC"], r["CRUCE"]) for r in extraer_xlsx(ruta, _cruz())}
    assert got == {1: (5274600.0, "codigo_snies"), 3: (14340000.0, "codigo_snies")}


def test_lineas_codigo_porcentaje_cohorte_y_miles():
    c = Cruzador([Programa(30, 14384, "CONTADURIA PUBLICA"), Programa(31, 2990, "ARQUITECTURA"),
                  Programa(32, 21267, "INGENIERIA CIVIL"), Programa(33, 55061, "BIOLOGIA")])
    uan = "Contaduría Pública Presencial | Bogotá 14384 | 5.278.000 | 5.568.000 | 290.000 5,49%"
    jav = ("ARQUITECTURA Admitidos hasta el año 2023 $ 17.000.000 5,95% $ 18.000.000\n"
           "ARQUITECTURA Admitidos a partir del año 2026 $ 18.984.000 6,51% $20.220.000")
    sinu = "4 21267 | INGENIERIA CIVIL D 6,651,000"
    f = consolidar(extraer_lineas([uan + "\n" + jav + "\n" + sinu], c)).set_index("ID_PRGRM")
    assert f.loc[30, "PRC"] == 5568000 and f.loc[30, "CRUCE"] == "codigo_snies_linea"
    assert f.loc[31, "PRC"] == 20220000 and not f.loc[31, "CONFLICTO"]
    assert f.loc[32, "PRC"] == 6651000
    salle = ["Valores en miles de pesos\n" + "\n".join(f"Programa {i} 3.145" for i in range(5)) + "\nBiología\n8.315"]
    assert escala_documento(salle) == 1000
    g = {r["ID_PRGRM"]: r["PRC"] for r in extraer_lineas(["Valores en miles de pesos\nBiología 8.315"], c)}
    assert g == {33: 8315000}


def test_encabezado_con_filas_por_semestre_el_bosque():
    c = Cruzador([Programa(40, 1, "ESPECIALIZACION EN CARDIOLOGIA"), Programa(41, 2, "ESPECIALIZACION EN PEDIATRIA")])
    pag = ("Especialización en Cardiología\n"
           "I      $ 23.995.000    5,40%    $ 25.290.000\n"
           "II     $ 22.766.000    0,00%    $ 23.995.000\n"
           "Especialización en Pediatría\n"
           "I-IV   $ 22.775.000    5,40%    $ 24.005.000\n")
    f = consolidar(extraer_lineas([pag], c)).set_index("ID_PRGRM")
    assert f.loc[40, "PRC"] == 25290000 and f.loc[40, "CRUCE"] == "nombre_encabezado"
    assert f.loc[41, "PRC"] == 24005000


def test_prefijos_ciudad_y_nombre_truncado_americana():
    c = Cruzador([Programa(50, 1, "TECNOLOGIA EN GESTION FINANCIERA", "Barranquilla"),
                  Programa(51, 2, "ADMINISTRACION DE EMPRESAS", "Barranquilla"),
                  Programa(52, 3, "PROFESIONAL EN ADMINISTRACION DE NEGOCIOS INTERNACIONALES", "Barranquilla")])
    pag = ("PREGRADO A DISTANCIA TECNOLOGÍA EN GESTIÓN FINANCIERA BARRANQUILLA $ 2.798.985 5,51% $ 2.953.210\n"
           "PREGRADO CICLOS PRESENCIAL ADMINISTRACIÓN DE EMPRESAS BARRANQUILLA $ 5.622.696 5,51% $ 5.932.506\n"
           "PREGRADO CICLOS PRESENCIAL PROFESIONAL EN ADMINISTRACIÓN DE NEGOCIOS BARRANQUILLA $ 5.622.696 5,51% $ 5.932.506\n")
    f = {r["ID_PRGRM"]: (r["PRC"], r["CRUCE"]) for r in extraer_lineas([pag], c)}
    assert f[50] == (2953210.0, "nombre_limpio")
    assert f[51] == (5932506.0, "nombre_limpio")
    assert f[52] == (5932506.0, "nombre_prefijo")


def test_linea_solo_monto_no_se_asigna_al_encabezado():
    c = Cruzador([Programa(60, 1, "MUSICA"), Programa(61, 2, "PSICOLOGIA")])
    # columnas separadas: primero los nombres, luego los montos (no se pueden emparejar con seguridad)
    pag = "Música\nPsicología\n$        25.460.000\n$        26.860.000\n"
    assert extraer_lineas([pag], c) == []
    # nombre arriba y valor abajo, alternados: sí se emparejan
    pag2 = "Música\n$ 26.860.000\nPsicología\n$ 26.860.000\n"
    assert {r["ID_PRGRM"] for r in extraer_lineas([pag2], c)} == {60, 61}


def test_formato_vertical_fucs():
    c = Cruzador([Programa(70, 1, "ESPECIALIZACION EN MEDICINA CRITICA Y CUIDADO INTENSIVO"), Programa(71, 2, "MEDICINA")])
    pag = ("Facultad de Medicina\n• Especialización en Medicina Crítica y Cuidado Intensivo\nsemestre\n2026-1\n2026-2\n"
           "i\n$ 27.376.000\n$ 27.376.000\nii\n$ 27.376.000\n$ 27.376.000\n")
    f = consolidar(extraer_lineas([pag], c)).set_index("ID_PRGRM")
    assert f.loc[70, "PRC"] == 27376000 and 71 not in f.index


def test_valor_anterior_mas_incremento_y_espacio_ocr():
    c = Cruzador([Programa(80, 1, "COMUNICACION SOCIAL"), Programa(81, 2, "DERECHO")])
    pag = "COMUNICACIÓN SOCIAL | $ 7.951.400 | 5,51%\nDERECHO | $ 5 .351.100 | 5,5%\n"
    f = {r["ID_PRGRM"]: r["PRC"] for r in extraer_lineas([pag], c)}
    assert f[80] == 8389500 and f[81] == 5645400
    assert montos("$ 5 .351.100") == [5351100.0]


def test_resumen_control_de_calidad():
    import pandas as pd
    from dpcol.extraccion import resumen
    m = pd.DataFrame({
        "CODIGO_PADRE": [1, 1, 2, 2, 3], "INSTITUCION_SNIES": ["A", "A", "B", "B", "C"],
        "ESTADO_PROGRAMA_SNIES": ["Activo"] * 5, "SEM_EXTRAIDO": [10.0, 10.0, 10.0, 10.0, None],
        "DP_SEM": [10.0, 10.0, 20.0, 20.0, 5.0], "COSTO_SNIES_SEM": [10.0, 10.0, 30.0, 30.0, 5.0],
        "DP_DECIMALES": [False] * 5, "CONFLICTO": ["False"] * 5, "ESTADO_EXTRAIDO": ["OK"] * 5,
        "TIPO_FUENTE": ["acto"] * 5,
    })
    m["R_EXT_BASE"] = m.SEM_EXTRAIDO / m.DP_SEM
    m["R_EXT_SNIES"] = m.SEM_EXTRAIDO / m.COSTO_SNIES_SEM
    r = resumen(m).set_index("CODIGO_INSTITUCION")["CALIDAD_EXTRACCION"].to_dict()
    assert r == {1: "OK", 2: "REVISAR_EXTRACCION", 3: "SIN_EXTRACCION"}


def test_snies_anual_cuenta_como_consistente():
    import pandas as pd
    from dpcol.extraccion import resumen
    # Sergio Arboleda: crédito 865.233 × 12 créditos/semestre = 10,38 M; SNIES reporta 20,77 M (año)
    m = pd.DataFrame({
        "CODIGO_PADRE": [1728, 1728], "INSTITUCION_SNIES": ["SA", "SA"], "ESTADO_PROGRAMA_SNIES": ["Activo"] * 2,
        "SEM_EXTRAIDO": [10382796.0, 10382800.0], "DP_SEM": [20765583.0, 20765583.0],
        "COSTO_SNIES_SEM": [20765600.0, 20765600.0], "UNIDAD_EXTRAIDA": ["Credito", "Semestral"],
        "DP_DECIMALES": [False] * 2, "CONFLICTO": ["False"] * 2, "ESTADO_EXTRAIDO": ["OK"] * 2, "TIPO_FUENTE": ["acto"] * 2,
    })
    m["R_EXT_BASE"] = m.SEM_EXTRAIDO / m.DP_SEM
    m["R_EXT_SNIES"] = m.SEM_EXTRAIDO / m.COSTO_SNIES_SEM
    r = resumen(m).iloc[0]
    assert r.SNIES_ANUAL == 1          # solo el de unidad crédito
    assert r.PCT_CONSISTENTE == 0.5


def test_fijar_anio_cambia_columnas_excluidas_y_prioritarias():
    from dpcol import extraer
    try:
        extraer.fijar_anio(2027)
        assert extraer._EXCLUIR_COL.search("valor 2026") and not extraer._EXCLUIR_COL.search("valor 2027")
        assert extraer._columnas_validas(["programa", "valor 2026", "valor 2027"]) == [2]
    finally:
        extraer.fijar_anio(2026)
    assert extraer._EXCLUIR_COL.search("valor 2025")


def test_columnas_anio_previo_y_objetivo_toma_el_segundo_valor():
    from dpcol import extraer
    try:
        extraer.fijar_anio(2027)
        assert extraer.columnas_anio_previo_y_objetivo("Programa  2026 ($)  2027 ($)")
        assert extraer._valor_linea("GERONTOLOGIA 4.731.100 5.029.200", [4731100.0, 5029200.0], True) == 5029200.0
        assert extraer._valor_linea("GERONTOLOGIA 4.731.100 5.029.200", [4731100.0, 5029200.0], False) == 4731100.0
    finally:
        extraer.fijar_anio(2026)


def test_valor_unico_ignora_renglon_de_credito():
    from dpcol.extraer import Cruzador, Programa, extraer_valor_unico
    cruz = Cruzador([Programa(1, None, "ECONOMIA", "", "", "Universitario")])
    pags = ["Valores para todos los programas.\n(1) crédito académico para matrícula incompleta es de $253.000"]
    assert extraer_valor_unico(pags, cruz) == []


def test_limpiar_nombre_quita_codigo_interno():
    from dpcol.extraer import _limpiar_nombre
    assert _limpiar_nombre("PO013 Psiquiatría") == "Psiquiatría"
    assert _limpiar_nombre("PO0I! Ginecología y Obstetricia") == "Ginecología y Obstetricia"
    assert _limpiar_nombre("PO028 — |Pediatría") == "Pediatría"
    assert _limpiar_nombre("ADMINISTRACION DE EMPRESAS 2") == "ADMINISTRACION DE EMPRESAS"


def test_documentos_sin_precios(tmp_path):
    from dpcol.extraccion import documentos_sin_precios
    f = tmp_path / "d.csv"
    f.write_text("ARCHIVO;CODIGO_INSTITUCION;MOTIVO\n1_2026_acta.pdf;1;solo respaldo\n")
    assert documentos_sin_precios(f) == {"1_2026_acta.pdf"}
    assert documentos_sin_precios(tmp_path / "no_existe.csv") == set()
    assert "1712_2026_acta_010_consejo_directivo.pdf" in documentos_sin_precios()


def test_columnas_anio_en_renglones_cercanos():
    from dpcol import extraer
    try:
        extraer.fijar_anio(2027)
        assert extraer.columnas_anio_previo_y_objetivo("Programa\nValor promedio por programa 2026 ($)\nValor promedio por programa 2027 ($)")
        assert not extraer.columnas_anio_previo_y_objetivo("Acuerdo de 2026.\n" + "texto " * 40 + "\nvigencia 2027")
        # párrafo que menciona los dos años: no es encabezado de columnas
        assert not extraer.columnas_anio_previo_y_objetivo("valores vigentes en 2026 se incrementan para el año 2027")
        assert extraer.columnas_anio_previo_y_objetivo("Concepto | Año 2026 | Año 2027 | % real")
    finally:
        extraer.fijar_anio(2026)


def test_ajustar_columna_anio_en_filas_de_tabla():
    from dpcol.extraccion import ajustar_columna_anio
    f = {"PRC": 8548900.0, "TEXTO_FILA": "| En Educación * | 8.548.900 | 9.087.500"}
    assert ajustar_columna_anio(f)["PRC"] == 9087500.0
    g = {"PRC": 8548900.0, "TEXTO_FILA": "| En Educación | 8.548.900 | 25.000.000"}   # no es un incremento
    assert ajustar_columna_anio(g)["PRC"] == 8548900.0

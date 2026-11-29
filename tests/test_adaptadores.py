from dpcol.adaptadores import lineas_cun, lineas_ucc
from dpcol.extraer import Cruzador, Programa, consolidar


def test_ucc_credito_nuevos_y_cero_sin_cohorte():
    c = Cruzador([Programa(1, 10, "CONTADURIA PUBLICA", "Bogotá"), Programa(2, 11, "DERECHO", "Bogotá"),
                  Programa(3, 12, "ADMINISTRACION DE EMPRESAS AGROINDUSTRIALES", "Bogotá")])
    pag = ("| ¡Contaduría Pública 251581 251.581 251.581 251.581 246.157 246.157 |\n"
           "| ¡Derecho 315210 | 315.210 315.210 315.210 315.210 315210 |\n"
           "| ¡Administración de Empresas Agroindustriales | 0 | 112.062 112.062 112.062 108.164 |\n")
    f = {r["ID_PRGRM"]: (r["PRC"], r["PRD_PRC"]) for r in lineas_ucc([pag], c)}
    assert f == {1: (251581.0, "Credito"), 2: (315210.0, "Credito")}


def test_cun_ciclos_propedeuticos():
    c = Cruzador([
        Programa(10, 1, "ADMINISTRACIÓN DE EMPRESAS", nivel="Universitario"),
        Programa(11, 2, "TECNOLOGIA EN ADMINISTRACION DE EMPRESAS", nivel="Tecnológico"),
        Programa(12, 3, "TECNICO PROFESIONAL EN ADMINISTRACION DE EMPRESAS", nivel="Formación técnica profesional"),
        Programa(13, 4, "ADMINISTRACION TURISTICA Y HOTELERA", nivel="Universitario"),
    ])
    pag = ("SEDE  PROGRAMA  CICLO  NUEVOS ANTIGUOS\n"
           "TÉCNICO 2.776.004 2.776.004\n"
           "Administracion de Empresas TECNOLÓGICO 3.512.267 3.512.267\n"
           "PROFESIONAL 4.039.441 4.039.441\n"
           "TÉCNICO   0   2.776.004\n"
           "Administracion Turistica y Hotelera TECNOLÓGICO 0 3.759.171\n"
           "PROFESIONAL 4.200.000 4.200.000\n")
    f = consolidar(lineas_cun([pag], c)).set_index("ID_PRGRM")["PRC"].to_dict()
    assert f == {10: 4039441.0, 11: 3512267.0, 12: 2776004.0, 13: 4200000.0}

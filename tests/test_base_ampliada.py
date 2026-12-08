import pandas as pd

from dpcol import base_ampliada as ba
from dpcol.io import ID_IES_PROVISIONAL_MIN, ID_PROVISIONAL_MIN, escribir_t08


def _hecaa(filas):
    cols = ["CÓDIGO_INSTITUCIÓN_PADRE", "CÓDIGO_INSTITUCIÓN", "NOMBRE_INSTITUCIÓN", "CÓDIGO_SNIES_DEL_PROGRAMA",
            "NOMBRE_DEL_PROGRAMA", "ESTADO_PROGRAMA", "NIVEL_DE_FORMACIÓN", "MODALIDAD", "MUNICIPIO_OFERTA_PROGRAMA",
            "NÚMERO_CRÉDITOS", "NÚMERO_PERIODOS_DE_DURACIÓN", "PERIODICIDAD", "SECTOR"]
    return pd.DataFrame(filas, columns=cols)


def test_agrega_programas_nuevos_y_de_instituciones_fuera_de_la_base():
    base = pd.DataFrame({"ID_IES": [8], "ID_PRGRM": [807], "CÓDIGO_INSTITUCIÓN_PADRE": [1701],
                         "CÓDIGO_SNIES_DEL_PROGRAMA": [10], "NOMBRE_DEL_PROGRAMA": ["DERECHO"]})
    hecaa = _hecaa([
        [1701, 1701, "JAVERIANA", 10, "DERECHO", "Activo", "Universitario", "Presencial", "Bogotá", 160, 10, "Semestral", "Privado"],
        [1701, 1701, "JAVERIANA", 11, "ECONOMIA", "Activo", "Universitario", "Presencial", "Bogotá", 160, 10, "Semestral", "Privado"],
        [1701, 1701, "JAVERIANA", 12, "VIEJO", "Inactivo", "Universitario", "Presencial", "Bogotá", 160, 10, "Semestral", "Privado"],
        [1101, 1101, "NACIONAL", 19, "ADMINISTRACION", "Activo", "Universitario", "Presencial", "Bogotá", 164, 10, "Semestral", "Oficial"],
        [1120, 1123, "UNICESAR AGUACHICA", 50, "DERECHO", "Activo", "Universitario", "Presencial", "Aguachica", 160, 10, "Semestral", "Oficial"],
        [9999, 9999, "OTRA", 60, "X", "Activo", "Universitario", "Presencial", "Cali", 160, 10, "Semestral", "Privado"],
    ])
    out = ba.ampliar_base(base, hecaa, {"1701", "1101", "1123"})
    nuevos = out[out.ORIGEN_PROGRAMA == ba.ORIGEN_SNIES].set_index("CÓDIGO_SNIES_DEL_PROGRAMA")
    assert sorted(nuevos.index) == [11, 19, 50]                      # ni el inactivo, ni el ya existente, ni otra IES
    assert nuevos.loc[11, "ID_IES"] == 8                               # institución de la base conserva su ID_IES
    assert nuevos.loc[19, "ID_IES"] == ID_IES_PROVISIONAL_MIN + 1101
    assert nuevos.loc[50, "CÓDIGO_INSTITUCIÓN_PADRE"] == 1123          # seccional con dominio propio
    assert nuevos.loc[19, "ID_PRGRM"] == ID_PROVISIONAL_MIN + 19
    assert out.loc[out.ID_PRGRM == 807, "SECTOR"].iat[0] == "Privado"  # descriptivas también en filas de la base


def test_t08_no_escribe_ids_provisionales(tmp_path):
    df = pd.DataFrame({"ID_IES": [8, 901101], "ID_PRGRM": [807, ID_PROVISIONAL_MIN + 19], "ID_PRD": [63, 63],
                       "FCH_INC_PRD": [46388, 46388], "PRC": [1e6, 2e6], "FUENTE": ["DERECHOS PECUNIARIOS"] * 2,
                       "PRC_HMGNZD": [1e6, 2e6], "PRD_PRC": ["Semestral"] * 2})
    escribir_t08(df, tmp_path / "t.csv")
    assert len(pd.read_csv(tmp_path / "t.csv", sep=";")) == 1


def test_smmlv_convierte_y_deja_pendiente_el_anio_sin_decreto():
    from dpcol import tarifas
    assert tarifas.en_pesos(2, 2025) == 2_847_000
    assert tarifas.smmlv(2027) is None and tarifas.en_pesos(3, 2027) is None

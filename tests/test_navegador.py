import pytest

from dpcol import descargador as dz
from dpcol import navegador as nv


def test_es_documento_liferay():
    assert dz.es_documento("https://www.ies.edu.co/documents/1/2/Aprobaci%C3%B3n+derechos+pecuniarios+2026.pdf/c0b1-22")
    assert not dz.es_documento("https://www.ies.edu.co/documents/pdfs-y-mas")


def test_es_desafio():
    assert nv.es_desafio("https://x.edu.co/7f7c/4d98/?ssa=1c33&ssc=https%3A%2F%2Fx")
    assert nv.es_desafio("https://x.edu.co/", "Just a moment...", "Checking your browser")
    assert not nv.es_desafio("https://x.edu.co/valores", "Valores de matrícula", "Tarifas pregrado ... " * 50)


def test_incorporar_manuales(tmp_path):
    (tmp_path / "_manual").mkdir()
    (tmp_path / "_manual" / "1713_Aprobación derechos 2027.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "_manual" / "sin_codigo.pdf").write_bytes(b"%PDF-1.4")
    n = nv.incorporar_manuales(tmp_path, tmp_path / "cand", 2027, {"1713": "1713-UNIVERSIDAD DEL NORTE"}, log=lambda m: None)
    assert n == 1
    assert [p.name for p in (tmp_path / "cand" / "1713-UNIVERSIDAD DEL NORTE" / "2027").iterdir()] == \
        ["1713_2027_manual_aprobacion_derechos_2027.pdf"]
    assert nv.incorporar_manuales(tmp_path, tmp_path / "cand", 2027, {"1713": "1713-UNIVERSIDAD DEL NORTE"},
                                  log=lambda m: None) == 0  # no duplica


def test_cola_manual(tmp_path):
    import pandas as pd
    res = pd.DataFrame({"CODIGO_INSTITUCION": ["1", "2", "3"], "INSTITUCION": ["A", "B", "C"],
                        "DOMINIO": ["a.edu.co", "b.edu.co", "c.edu.co"],
                        "ESTADO": ["ACCESO_PROTEGIDO", "DOCUMENTO_DEL_ANIO", "SIN_DOCUMENTOS_RELEVANTES"]})
    inst = pd.DataFrame({"CODIGO_INSTITUCION": ["1", "2", "3"], "URL_PAGINA": ["https://a.edu.co/tarifas", "", ""],
                         "NOTA_MANUAL": ["", "", "Enlace 'Acto administrativo' en valores de matrícula"]})
    c = dz.cola_manual(res, inst, tmp_path, 2027)
    assert list(c.CODIGO_INSTITUCION) == ["1", "3"]
    assert c.PAGINA_A_REVISAR.tolist() == ["https://a.edu.co/tarifas", "https://www.c.edu.co/"]


def test_navegador_lee_enlaces_armados_con_javascript(tmp_path):
    pytest.importorskip("playwright")
    html = tmp_path / "p.html"
    html.write_text("<html><body><div id=c></div><script>setTimeout(function(){var a=document.createElement('a');"
                    "a.href='https://ies.edu.co/docs/acuerdo-pecuniarios-2027.pdf';a.textContent='Acuerdo 2027';"
                    "document.getElementById('c').appendChild(a);},200)</script></body></html>")
    try:
        nav = nv.Navegador(dz.AGENTE, espera_ms=800)
    except Exception as e:
        pytest.skip(f"sin navegador: {e}")
    try:
        enl, estado = nav.renderizar_enlaces(html.as_uri())
    finally:
        nav.cerrar()
    assert estado == "OK"
    assert ("https://ies.edu.co/docs/acuerdo-pecuniarios-2027.pdf", "Acuerdo 2027") in enl


def test_recorrido_aislado_y_tiempo_limite(tmp_path):
    pytest.importorskip("playwright")
    html = tmp_path / "p.html"
    html.write_text("<a href='https://ies.edu.co/f/derechos-pecuniarios-2027.pdf'>Acuerdo 2027</a>")
    enl, estado, vistas = nv.recorrer_con_navegador([html.as_uri()], "ies.edu.co", dz.AGENTE, max_paginas=1)
    if estado.startswith("ERROR") or estado == "TIEMPO_AGOTADO" and not vistas:
        pytest.skip(f"sin navegador: {estado}")
    assert estado == "OK"
    assert any(h.endswith("derechos-pecuniarios-2027.pdf") for h, t, p in enl)
    _, estado, _ = nv.recorrer_con_navegador([html.as_uri()], "ies.edu.co", dz.AGENTE, limite_s=0.5)
    assert estado == "TIEMPO_AGOTADO"


INCAPSULA_200 = ('<html>\n<head>\n<META NAME="robots" CONTENT="noindex,nofollow">\n'
                 '<script src="/_Incapsula_Resource?SWJIYLWA=5074a744e2e3d891814e9a2dace20bd4">\n</script>\n'
                 '<body>\n</body></html>')


def test_desafio_incapsula_con_codigo_200():
    # página mínima que devuelve un sitio protegido por Incapsula: sin texto visible ni enlaces
    assert nv.es_desafio_html(INCAPSULA_200)
    assert nv.es_desafio("https://www.ies.edu.co/tarifas", "", "", INCAPSULA_200)
    assert not nv.es_desafio_html("<html><body><a href='/tarifas.pdf'>Tarifas 2027</a></body></html>")


def test_cliente_marca_dominio_protegido_con_codigo_200(monkeypatch):
    class R:
        status_code, url, headers, text = 200, "https://www.ies.edu.co/tarifas", {"Content-Type": "text/html"}, INCAPSULA_200
    cli = dz.Cliente(espera=0)
    monkeypatch.setattr(cli, "_permitido", lambda u: True)
    monkeypatch.setattr(cli.s, "get", lambda *a, **k: R())
    cli.get("https://www.ies.edu.co/tarifas")
    assert "ies.edu.co" in cli.protegidos


def test_cliente_no_marca_pagina_normal(monkeypatch):
    class R:
        status_code, url, headers = 200, "https://www.ies.edu.co/tarifas", {"Content-Type": "text/html"}
        text = "<html><body>" + "<p>Tarifas de matrícula 2027</p>" * 50 + "</body></html>"
    cli = dz.Cliente(espera=0)
    monkeypatch.setattr(cli, "_permitido", lambda u: True)
    monkeypatch.setattr(cli.s, "get", lambda *a, **k: R())
    cli.get("https://www.ies.edu.co/tarifas")
    assert not cli.protegidos

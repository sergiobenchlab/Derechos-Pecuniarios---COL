from dpcol import descargador as dz


def test_enlaces_absolutos_sin_redes_ni_imagenes():
    html = ('<a href="/sites/default/files/2026-11/Acuerdo 12 derechos pecuniarios 2027.pdf">Acuerdo 12</a>'
            '<a href="https://facebook.com/x">fb</a><a href="logo.png">x</a>'
            '<a href="pagina.html#top" title="Tarifas">ver</a>')
    e = dz.enlaces(html, "https://www.ies.edu.co/admisiones/")
    assert e == [("https://www.ies.edu.co/sites/default/files/2026-11/Acuerdo 12 derechos pecuniarios 2027.pdf",
                  "Acuerdo 12"),
                 ("https://www.ies.edu.co/admisiones/pagina.html", "Tarifas ver")]


def test_puntaje_prefiere_acto_del_anio():
    acto = dz.puntaje("https://x.edu.co/f/Acuerdo-CD-041-2026-Tarifas-UCO-2027.pdf", "", 2027)
    anterior = dz.puntaje("https://x.edu.co/f/derechos-pecuniarios-2026.pdf", "Derechos pecuniarios 2026", 2027)
    calendario = dz.puntaje("https://x.edu.co/f/calendario-academico-2027.pdf", "Calendario 2027", 2027)
    assert acto >= dz.UMBRAL
    assert anterior < acto and calendario < dz.UMBRAL


def test_es_documento_y_nombre_archivo():
    assert dz.es_documento("https://x.edu.co/a/b/Resolución%20080.PDF")
    assert not dz.es_documento("https://x.edu.co/admisiones/tarifas")
    assert dz.nombre_archivo("1726", 2027, "https://x.edu.co/f/Acuerdo-CD-041-2026-Tarifas%20UCO.pdf") == \
        "1726_2027_web_acuerdo_cd_041_2026_tarifas_uco.pdf"


def test_mismo_sitio():
    assert dz._mismo_sitio("https://portal.ies.edu.co/x", "ies.edu.co")
    assert dz._mismo_sitio("https://www.ies.edu.co/x", "www.ies.edu.co")
    assert not dz._mismo_sitio("https://otraies.edu.co/x", "ies.edu.co")

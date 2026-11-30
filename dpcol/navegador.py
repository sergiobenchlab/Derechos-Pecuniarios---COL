"""Fase 3 del descargador: páginas que arman sus enlaces con JavaScript y cola manual.

- `renderizar_enlaces`: abre la página en un navegador sin interfaz (Playwright + Chrome del Mac)
  y devuelve los enlaces ya construidos. Si la página es un desafío anti‑bots (Incapsula,
  Cloudflare, redirección de verificación, captcha) **se detiene** y lo informa: no se intenta
  resolver ni evadir; la institución pasa a la cola manual.
- `incorporar_manuales`: archivos descargados a mano en `<salida>/_manual/` (nombre que empiece
  por el código de la institución) se copian a los candidatos para validarse y promoverse igual
  que los descargados por el programa.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from .extraer import plano

_DESAFIO_URL = re.compile(r"[?&]ssa=|/cdn-cgi/challenge|_incapsula_resource|/captcha|challenge-platform", re.I)
_DESAFIO_TEXTO = re.compile(r"just a moment|attention required|request unsuccessful|incapsula|verify you are human|"
                            r"verificando que eres humano|captcha|access denied|checking your browser", re.I)


_DESAFIO_HTML = re.compile(r"_incapsula_resource|incap_ses|visid_incap|/cdn-cgi/challenge-platform|cf-chl-|"
                           r"__cf_chl|ddos-guard|perimeterx|_pxcaptcha|datadome", re.I)


def es_desafio_html(html: str) -> bool:
    """Marcadores en el código de la página (no en el texto visible): Incapsula responde con código 200 y una
    página mínima ("noindex,nofollow" + script /_Incapsula_Resource) que no muestra texto ni enlaces."""
    return bool(_DESAFIO_HTML.search((html or "")[:30_000]))


def es_desafio(url: str, titulo: str = "", texto: str = "", html: str = "") -> bool:
    """True si la respuesta es una página de verificación anti‑bots y no el contenido."""
    if _DESAFIO_URL.search(url or "") or es_desafio_html(html):
        return True
    muestra = f"{titulo} {(texto or '')[:3000]}"
    return bool(_DESAFIO_TEXTO.search(muestra)) and len(texto or "") < 20_000


class Navegador:
    """Un navegador por corrida (Playwright no es seguro entre hilos: se usa en secuencia)."""

    def __init__(self, agente: str, espera_ms: int = 4000):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            self._b = self._pw.chromium.launch(headless=True, channel="chrome")
        except Exception:  # sin Chrome instalado: Chromium de Playwright
            self._b = self._pw.chromium.launch(headless=True)
        self._ctx = self._b.new_context(user_agent=agente, locale="es-CO")
        self.espera_ms = espera_ms

    def renderizar_enlaces(self, url: str) -> tuple[list[tuple[str, str]], str]:
        """(enlaces [(href, texto)], estado) con estado OK | DESAFIO | ERROR <tipo>."""
        pg = self._ctx.new_page()
        try:
            pg.goto(url, wait_until="domcontentloaded", timeout=45_000)
            pg.wait_for_timeout(self.espera_ms)
            if es_desafio(pg.url, pg.title(), pg.inner_text("body") if pg.query_selector("body") else "",
                          pg.content()):
                return [], "DESAFIO"
            enl = []
            for fr in pg.frames:
                try:
                    enl += fr.eval_on_selector_all(
                        "a[href]", "els => els.map(e => [e.href, (e.innerText || e.title || '').trim()])")
                except Exception:
                    pass
            return [(h.split("#")[0], " ".join(t.split())) for h, t in enl if h.startswith("http")], "OK"
        except Exception as e:
            return [], f"ERROR {type(e).__name__}"
        finally:
            pg.close()

    def cerrar(self):
        try:
            self._b.close()
        finally:
            self._pw.stop()


def incorporar_manuales(salida: Path, candidatos: Path, anio: int, carpetas_inst: dict[str, str], log=print) -> int:
    """Copia <salida>/_manual/<CÓD>_*.{pdf,xlsx,...} a <candidatos>/<CÓD>-<IES>/<año>/<CÓD>_<año>_manual_*.
    No borra los originales. Devuelve cuántos archivos nuevos incorporó."""
    manual = salida / "_manual"
    manual.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in manual.iterdir():
        m = re.match(r"(\d{3,5})[_\- ]", f.name)
        if not f.is_file() or not m:
            continue
        cod = m.group(1)
        destino = candidatos / carpetas_inst.get(cod, cod) / str(anio)
        slug = re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", plano(f.stem[len(cod):])))[:60].strip("_") or "documento"
        g = destino / f"{cod}_{anio}_manual_{slug}{f.suffix.lower()}"
        if g.exists():
            continue
        destino.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, g)
        n += 1
        log(f"   manual incorporado: {g.name}")
    return n


# ------------------------------------------------- recorrido aislado con tiempo límite

def _recorrer_hijo(urls: list[str], dominio: str, agente: str, max_paginas: int, cola_salida) -> None:
    """Corre en un proceso hijo: un navegador recorre las semillas y, un nivel más, los enlaces de
    matrícula/tarifas del mismo sitio. Envía (enlaces [(href, texto, página)], estado, páginas)."""
    from urllib import robotparser
    from urllib.parse import unquote, urlparse

    rp = robotparser.RobotFileParser()
    try:
        import requests
        r = requests.get(f"https://{urlparse(urls[0]).netloc}/robots.txt", headers={"User-Agent": agente}, timeout=8)
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    except Exception:
        rp.parse([])
    d = dominio.removeprefix("www.")
    nav = Navegador(agente)
    salida, estado, vistas, cola = [], "OK", [], list(urls)
    try:
        while cola and len(vistas) < max_paginas:
            u = cola.pop(0)
            if u in vistas or not rp.can_fetch(agente, u):
                continue
            vistas.append(u)
            enl, est = nav.renderizar_enlaces(u)
            if est == "DESAFIO":
                estado = "DESAFIO"
                break
            for h, t in enl:
                salida.append((h, t, u))
                host = urlparse(h).netloc.lower().removeprefix("www.")
                es_doc = re.search(r"\.(?:pdf|xlsx?|docx?)(?:/|$)", urlparse(h).path, re.I)
                if not es_doc and (host == d or host.endswith("." + d)) and re.search(
                        r"pecuniari|matricula|tarifa|valores", plano(f"{t} {unquote(h)}")) and h not in vistas:
                    cola.append(h)
    finally:
        nav.cerrar()
    cola_salida.put((salida, estado, vistas))


def recorrer_con_navegador(urls: list[str], dominio: str, agente: str, max_paginas: int = 4,
                           limite_s: int = 150) -> tuple[list[tuple[str, str, str]], str, list[str]]:
    """Recorre en un proceso aparte; si pasa `limite_s` se termina (TIEMPO_AGOTADO) y la corrida sigue."""
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    p = ctx.Process(target=_recorrer_hijo, args=(urls, dominio, agente, max_paginas, q), daemon=True)
    p.start()
    try:
        res = q.get(timeout=limite_s)
    except Exception:
        res = ([], "TIEMPO_AGOTADO", [])
    p.join(5)
    if p.is_alive():
        p.kill()
        p.join(5)
    return res

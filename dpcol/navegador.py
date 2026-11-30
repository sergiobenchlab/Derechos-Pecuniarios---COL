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


def es_desafio(url: str, titulo: str = "", texto: str = "") -> bool:
    """True si la respuesta es una página de verificación anti‑bots y no el contenido."""
    if _DESAFIO_URL.search(url or ""):
        return True
    muestra = f"{titulo} {(texto or '')[:3000]}"
    return bool(_DESAFIO_TEXTO.search(muestra)) and len(texto or "") < 20_000


class Navegador:
    """Un navegador por corrida (Playwright no es seguro entre hilos: se usa en secuencia)."""

    def __init__(self, agente: str, espera_ms: int = 6000):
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
            if es_desafio(pg.url, pg.title(), pg.inner_text("body") if pg.query_selector("body") else ""):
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

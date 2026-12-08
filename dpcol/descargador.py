"""Descargador de actos de derechos pecuniarios desde las páginas web de las IES.

Flujo por institución (solo lo que esté publicado en la web; no evade protecciones):
  1. Semillas: URL_PAGINA del catálogo, página de inicio (MEN) y sitemaps.
  2. Recorrido acotado del mismo sitio: solo enlaces cuyo texto o URL hablen de matrícula,
     derechos pecuniarios, tarifas, acuerdos/resoluciones o transparencia (MAX_PAGINAS).
  3. WordPress: biblioteca de medios (/wp-json/wp/v2/media?search=...&after=...).
  4. Cada documento enlazado (PDF/XLSX/DOCX) recibe un puntaje (año, palabras clave) y los
     que superan el umbral se descargan a la carpeta de candidatos.
  5. Los candidatos pasan por validar_documentos con el año objetivo; los que resultan actos
     del año se copian a 01_DOCUMENTOS/<CÓD>-<IES>/<AÑO>/ (dpcol.descargador.promover).

Respeta robots.txt y espera ESPERA_DOMINIO segundos entre peticiones al mismo sitio. Todo
queda en <salida>/descargador_urls_<año>.csv (cada URL vista) y descargas_web.csv.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib import robotparser
from urllib.parse import unquote, urljoin, urlparse

import pandas as pd

from .extraer import plano
from .navegador import es_desafio

AGENTE = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/124.0 Safari/537.36")
ESPERA_DOMINIO = 1.0
MAX_PAGINAS = 40
MAX_BYTES = 60_000_000
UMBRAL = 5
EXT_DOC = (".pdf", ".xlsx", ".xls", ".docx", ".doc")
_RE_TEMA = re.compile(r"pecuni?ari|matricula|liquidacion|derechos academicos|tarifa|valores|costos|precios|inversion|acuerdos?|resoluci|normativ|"
                      r"transparencia|financ|admisiones|secretaria general|documentos institucionales|consejo")
_RE_EXCLUIR = re.compile(r"facebook|twitter|instagram|youtube|linkedin|whatsapp|mailto:|tel:|javascript:|\.(?:jpe?g|png|gif|"
                         r"svg|webp|mp4|mp3|zip|css|js)(?:\?|$)")


# ---------------------------------------------------------------- HTML y puntaje

class _Enlaces(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.enlaces: list[tuple[str, str]] = []
        self._href = None
        self._texto: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            a = dict(attrs)
            self._href = a.get("href")
            self._texto = [a.get("title") or "", a.get("aria-label") or ""]

    def handle_data(self, data):
        if self._href is not None:
            self._texto.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.enlaces.append((self._href, " ".join(" ".join(self._texto).split())))
            self._href = None


def enlaces(html: str, base: str) -> list[tuple[str, str]]:
    """(url absoluta sin fragmento, texto del enlace) de una página."""
    p = _Enlaces()
    try:
        p.feed(html)
    except Exception:  # HTML roto: lo leído hasta el error sirve
        pass
    out, vistos = [], set()
    for href, texto in p.enlaces:
        href = href.strip()
        if not href or _RE_EXCLUIR.search(href.lower()):
            continue
        u = urljoin(base, href).split("#")[0]
        if u.startswith("http") and u not in vistos:
            vistos.add(u)
            out.append((u, texto))
    return out


_RE_DOC = re.compile(r"\.(?:pdf|xlsx?|docx?)(?:/|$)", re.I)  # Liferay: ".../acto.pdf/<uuid>"


def es_documento(url: str) -> bool:
    return bool(_RE_DOC.search(urlparse(url).path)) or "/download" in url.lower() or "visit.php" in url.lower()


def puntaje(url: str, texto: str, anio: int) -> int:
    """Qué tan probable es que el documento sea el acto de derechos pecuniarios del año."""
    t = plano(f"{texto} {unquote(urlparse(url).path)}")
    s = 0
    if re.search(r"pecuni?ari", t):   # también la errata frecuente "pecunarios"
        s += 4
    if re.search(r"matricula|tarifa|valores|costos|precios|liquidacion|derechos academicos", t):
        s += 2
    if re.search(r"smmlv|salarios? minimos?|estrato|matricula maxima", t):
        s += 1  # tablas de las públicas: valores en salarios mínimos o por estrato
    if re.search(r"acuerdo|resolucion|acta|decreto", t):
        s += 1
    if str(anio) in t:
        s += 3
    elif str(anio - 1) in t:
        s -= 2  # documento del año anterior (puede ser el acto que rige; puntúa bajo, no se descarta)
    elif re.search(r"\b20[012]\d\b", t):
        s -= 4  # acto de años anteriores
    if re.search(r"colegio|jardin|bachillerato|preescolar|pensiones|costos educativos", t):
        s -= 4  # tarifas de colegios o jardines de la misma entidad, no de educación superior
    if re.search(r"reglamento|calendario|politica|estatuto|informe|egresad|beca|convocatoria|grado ", t):
        s -= 3
    return s


def nombre_archivo(cod: str, anio: int, url: str, ext: str | None = None) -> str:
    base = Path(unquote(urlparse(url).path)).stem or "documento"
    slug = re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", plano(base)))[:60].strip("_") or "documento"
    ext = ext or Path(urlparse(url).path).suffix.lower() or ".pdf"
    return f"{cod}_{anio}_web_{slug}{ext}"


# ---------------------------------------------------------------------- cliente

@dataclass
class Cliente:
    espera: float = ESPERA_DOMINIO
    timeout: int = 20
    _ultimo: dict = field(default_factory=dict)
    _robots: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    protegidos: set = field(default_factory=set)   # dominios que respondieron con un desafío anti‑bots

    def __post_init__(self):
        import requests

        self.s = requests.Session()
        self.s.headers.update({"User-Agent": AGENTE, "Accept-Language": "es-CO,es;q=0.9"})

    def _permitido(self, url: str) -> bool:
        dom = urlparse(url).netloc
        if dom not in self._robots:
            rp = robotparser.RobotFileParser()
            try:
                r = self.s.get(f"{urlparse(url).scheme}://{dom}/robots.txt", timeout=8)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except Exception:
                rp.parse([])
            self._robots[dom] = rp
        return self._robots[dom].can_fetch(AGENTE, url)

    def _pausa(self, url: str):
        dom = urlparse(url).netloc
        with self._lock:
            esperar = self._ultimo.get(dom, 0) + self.espera - time.time()
            self._ultimo[dom] = max(time.time(), self._ultimo.get(dom, 0) + self.espera)
        if esperar > 0:
            time.sleep(esperar)

    def get(self, url: str, stream: bool = False, intentos: int = 3, **kw):
        if not self._permitido(url):
            raise PermissionError(f"robots.txt no permite {url}")
        ultimo = None
        for intento in range(intentos):
            self._pausa(url)
            try:
                r = self.s.get(url, timeout=self.timeout, stream=stream, allow_redirects=True, **kw)
                html = "" if stream or "html" not in r.headers.get("Content-Type", "html") else r.text[:30_000]
                # Incapsula y similares responden incluso con código 200: se revisa también el código de la página
                if r.status_code == 403 or es_desafio(r.url, "", html, html) and (
                        r.status_code in (403, 429, 503) or len(r.text if not stream else "") < 20_000):
                    self.protegidos.add(urlparse(url).netloc.lower().removeprefix("www."))
                return r
            except Exception as e:  # red: reintento con espera
                ultimo = e
                time.sleep(2 * (intento + 1))
        raise ultimo


# ----------------------------------------------------------------- descubrimiento

def _mismo_sitio(url: str, dominio: str) -> bool:
    h = urlparse(url).netloc.lower().removeprefix("www.")
    d = dominio.lower().removeprefix("www.")
    return h == d or h.endswith("." + d)


def _sitemap(cli: Cliente, raiz: str, dominio: str) -> list[str]:
    urls = []
    for ruta in ("/sitemap.xml", "/wp-sitemap.xml", "/sitemap_index.xml"):
        try:
            r = cli.get(urljoin(raiz, ruta))
        except Exception:
            continue
        if r.status_code != 200 or "<loc>" not in r.text:
            continue
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)
        subs = [u for u in locs if u.endswith(".xml")][:15]
        for s in subs:
            try:
                rs = cli.get(s)
                locs += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", rs.text) if rs.status_code == 200 else []
            except Exception:
                pass
        urls += [u for u in locs if not u.endswith(".xml") and _mismo_sitio(u, dominio)]
        break
    return urls


def _wordpress_medios(cli: Cliente, raiz: str, anio: int) -> list[tuple[str, str]]:
    out = []
    for termino in ("pecuniarios", "matricula", "tarifas", "derechos", str(anio)):
        url = urljoin(raiz, f"/wp-json/wp/v2/media?search={termino}&per_page=100&after={anio - 1}-06-01T00:00:00")
        try:
            r = cli.get(url)
            datos = r.json() if r.status_code == 200 and r.text.lstrip().startswith("[") else []
        except Exception:
            datos = []
        for x in datos:
            if isinstance(x, dict) and x.get("source_url") and urlparse(x["source_url"]).path.lower().endswith(EXT_DOC):
                titulo = (x.get("title") or {}).get("rendered", "") if isinstance(x.get("title"), dict) else ""
                out.append((x["source_url"], f"{titulo} {x.get('date', '')[:10]}"))
    return out


def descubrir(cli: Cliente, dominio: str, semillas: list[str], anio: int, max_paginas: int = MAX_PAGINAS,
              log=print) -> tuple[list[dict], list[str]]:
    """Recorre el sitio y devuelve (documentos candidatos con puntaje, páginas visitadas)."""
    dominio = dominio.removeprefix("https://").removeprefix("http://").strip("/").removeprefix("www.")
    raiz = None
    # variantes: algunos sitios solo responden con www, o solo por http
    for cand in (f"https://{dominio}/", f"https://www.{dominio}/", f"http://www.{dominio}/", f"http://{dominio}/"):
        try:
            r0 = cli.get(cand, intentos=1)
        except Exception:
            continue
        if r0.status_code < 400:
            raiz = f"{urlparse(r0.url).scheme}://{urlparse(r0.url).netloc}/"
            nuevo = urlparse(r0.url).netloc.lower().removeprefix("www.")
            if nuevo and not _mismo_sitio(r0.url, dominio):  # dominio viejo que redirige al nuevo
                log(f"   {dominio} redirige a {nuevo}")
                dominio = nuevo
            break
    if raiz is None:
        log(f"   {dominio}: el sitio no responde")
        semillas_ok = [u for u in semillas if u]
        if not semillas_ok:
            return [], []
        raiz = f"https://{dominio}/"
    docs: dict[str, dict] = {}
    cola = [(u, 0, "semilla") for u in semillas if u] + [(raiz, 0, "inicio")]
    try:
        cola += [(u, 1, "sitemap") for u in _sitemap(cli, raiz, dominio) if _RE_TEMA.search(plano(unquote(u)))][:30]
    except Exception:
        pass
    visitadas: list[str] = []
    vistas = set()
    while cola and len(visitadas) < max_paginas:
        url, prof, origen = cola.pop(0)
        if url in vistas:
            continue
        vistas.add(url)
        if es_documento(url):
            docs.setdefault(url, {"URL": url, "TEXTO": origen, "PAGINA_ORIGEN": "", "PUNTAJE": puntaje(url, origen, anio)})
            continue
        try:
            r = cli.get(url)
        except Exception as e:
            log(f"   {url}: {type(e).__name__}")
            continue
        tipo = r.headers.get("Content-Type", "")
        if r.status_code != 200 or "html" not in tipo:
            if r.status_code == 200 and any(x in tipo for x in ("pdf", "spreadsheet", "excel", "msword")):
                docs.setdefault(url, {"URL": url, "TEXTO": origen, "PAGINA_ORIGEN": "", "PUNTAJE": puntaje(url, origen, anio)})
            continue
        visitadas.append(url)
        for u, texto in enlaces(r.text, r.url):
            if es_documento(u):
                p = puntaje(u, texto, anio)
                if u not in docs or p > docs[u]["PUNTAJE"]:
                    docs[u] = {"URL": u, "TEXTO": texto[:200], "PAGINA_ORIGEN": r.url, "PUNTAJE": p}
            elif _mismo_sitio(u, dominio) and prof < 2 and u not in vistas and _RE_TEMA.search(plano(f"{texto} {unquote(u)}")):
                # primero lo más específico (pecuniarios/matrícula) en la cola
                prio = 0 if re.search(r"pecuniari|matricula|tarifa", plano(f"{texto} {unquote(u)}")) else 1
                cola.insert(0, (u, prof + 1, texto[:80])) if prio == 0 else cola.append((u, prof + 1, texto[:80]))
    if "wp-content" in " ".join(visitadas + list(docs)) or not visitadas:
        for u, texto in _wordpress_medios(cli, raiz, anio):
            p = puntaje(u, texto, anio)
            if u not in docs or p > docs[u]["PUNTAJE"]:
                docs[u] = {"URL": u, "TEXTO": texto[:200], "PAGINA_ORIGEN": "wp-json/media", "PUNTAJE": p}
    return sorted(docs.values(), key=lambda d: -d["PUNTAJE"]), visitadas


# ---------------------------------------------------------------------- descarga

_EXT_TIPO = {"pdf": ".pdf", "spreadsheetml": ".xlsx", "ms-excel": ".xls", "wordprocessingml": ".docx", "msword": ".doc"}


def descargar(cli: Cliente, url: str, destino_dir: Path, cod: str, anio: int) -> dict:
    """Descarga un documento a destino_dir. Devuelve {ARCHIVO, SHA256, BYTES, ESTADO_DESCARGA}."""
    try:
        r = cli.get(url, stream=True)
    except Exception as e:
        return {"ESTADO_DESCARGA": f"ERROR {type(e).__name__}"}
    if r.status_code != 200:
        return {"ESTADO_DESCARGA": f"HTTP {r.status_code}"}
    tipo = r.headers.get("Content-Type", "").lower()
    if "html" in tipo:
        return {"ESTADO_DESCARGA": "NO_ES_DOCUMENTO"}
    ext = next((e for k, e in _EXT_TIPO.items() if k in tipo), None)
    datos = b""
    for trozo in r.iter_content(1 << 16):
        datos += trozo
        if len(datos) > MAX_BYTES:
            return {"ESTADO_DESCARGA": "DEMASIADO_GRANDE"}
    if datos[:4] == b"%PDF":
        ext = ".pdf"
    sha = hashlib.sha256(datos).hexdigest()
    destino_dir.mkdir(parents=True, exist_ok=True)
    nombre = nombre_archivo(cod, anio, r.url, ext)
    f = destino_dir / nombre
    if f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() != sha:
        k = 2
        while (destino_dir / f"{f.stem}_v{k}{f.suffix}").exists():
            k += 1
        f = destino_dir / f"{f.stem}_v{k}{f.suffix}"   # versión nueva publicada en la misma URL
    if not f.exists():
        f.write_bytes(datos)
    return {"ARCHIVO": f.name, "SHA256": sha, "BYTES": len(datos), "ESTADO_DESCARGA": "OK",
            "ULTIMA_MODIFICACION": r.headers.get("Last-Modified", "")}


# ------------------------------------------------------------------------ corrida

def _carpeta_inst(salida: Path, cod: str, institucion: str, anio: int) -> Path:
    return salida / "_candidatos" / f"{cod}-{re.sub(r'[^A-Z0-9 ]', '', str(institucion).upper()).strip()}" / str(anio)


def _segundo_intento_navegador(cli: Cliente, inst: pd.DataFrame, filas: list[dict], salida: Path, anio: int,
                               ya: set, max_docs: int, log=print) -> list[dict]:
    """Instituciones sin ningún documento sobre el umbral: se abren sus páginas semilla y su inicio en
    un navegador (enlaces armados con JavaScript), con un nivel más en enlaces temáticos. Cada
    institución corre en un proceso aparte con tiempo límite. Si aparece un desafío anti‑bots se
    detiene y la institución queda como ACCESO_PROTEGIDO."""
    from .navegador import recorrer_con_navegador

    con_algo = {f["CODIGO_INSTITUCION"] for f in filas if float(f.get("PUNTAJE") or -99) >= UMBRAL}
    pendientes = [r for r in inst.itertuples() if str(r.CODIGO_INSTITUCION) not in con_algo
                  and str(r.DOMINIO).removeprefix("www.") not in cli.protegidos]
    nuevas = []
    for r in pendientes:
        t0 = time.time()
        cod = str(r.CODIGO_INSTITUCION)
        semillas = [u for u in re.split(r"[|\s]+", str(getattr(r, "URL_PAGINA", "") or "")) if u.startswith("http")]
        urls = (semillas + [f"https://www.{str(r.DOMINIO).removeprefix('www.')}/"])[:4]
        enl, estado, vistas = recorrer_con_navegador(urls, str(r.DOMINIO), AGENTE)
        if estado == "DESAFIO":
            cli.protegidos.add(str(r.DOMINIO).removeprefix("www."))
        docs = {}
        for h, t, pag in enl:
            if es_documento(h):
                p = puntaje(h, t, anio)
                if h not in docs or p > docs[h]["PUNTAJE"]:
                    docs[h] = {"URL": h, "TEXTO": t[:200], "PAGINA_ORIGEN": pag + " (navegador)", "PUNTAJE": p}
        ok = 0
        for d in sorted(docs.values(), key=lambda x: -x["PUNTAJE"]):
            fila = {"FECHA": date.today().isoformat(), "CODIGO_INSTITUCION": cod, "DOMINIO": r.DOMINIO, **d}
            if d["PUNTAJE"] >= UMBRAL and ok < max_docs:
                fila.update({"ESTADO_DESCARGA": "YA_DESCARGADO"} if d["URL"] in ya else
                            descargar(cli, d["URL"], _carpeta_inst(salida, cod, r.INSTITUCION, anio), cod, anio))
                ok += fila.get("ESTADO_DESCARGA") == "OK"
            else:
                fila["ESTADO_DESCARGA"] = "BAJO_PUNTAJE"
            nuevas.append(fila)
        log(f"{cod} (navegador): {len(vistas)} páginas, {len(docs)} documentos, {ok} descargados, "
            f"{time.time() - t0:.0f}s" + ("" if estado == "OK" else f" | {estado}"))
    return nuevas


def correr(precios: Path, anio: int, instituciones: pd.DataFrame, salida: Path, max_docs: int = 8,
           hilos: int = 10, navegador: bool = True, log=print) -> pd.DataFrame:
    """instituciones: CODIGO_INSTITUCION, INSTITUCION, DOMINIO, URL_PAGINA (opcional), PRIORIDAD.

    Descarga candidatos a <salida>/_candidatos/<CÓD>-<IES>/<año>/ y registra cada URL vista en
    <salida>/descargador_urls_<año>.csv. No descarga de nuevo un sha256 ya visto."""
    from concurrent.futures import ThreadPoolExecutor

    salida.mkdir(parents=True, exist_ok=True)
    reg_path = salida / f"descargador_urls_{anio}.csv"
    previo = pd.read_csv(reg_path, sep=";", dtype=str) if reg_path.exists() else pd.DataFrame(columns=["URL", "SHA256"])
    ya = set(previo.loc[previo.get("ESTADO_DESCARGA", pd.Series(dtype=str)).eq("OK"), "URL"]) if len(previo) else set()
    cli = Cliente()
    filas, lock = [], threading.Lock()
    inst = instituciones.sort_values("PRIORIDAD") if "PRIORIDAD" in instituciones else instituciones

    def una(r):
        t0 = time.time()
        cod = str(r.CODIGO_INSTITUCION)
        carpeta = _carpeta_inst(salida, cod, r.INSTITUCION, anio)
        semillas = [u for u in re.split(r"[|\s]+", str(getattr(r, "URL_PAGINA", "") or "")) if u.startswith("http")]
        try:
            docs, pags = descubrir(cli, str(r.DOMINIO), semillas, anio, log=log)
        except Exception as e:
            docs, pags = [], []
            log(f"   {cod}: error de descubrimiento {e}")
        locales = []
        for d in docs:
            fila = {"FECHA": date.today().isoformat(), "CODIGO_INSTITUCION": cod, "DOMINIO": r.DOMINIO, **d}
            if d["PUNTAJE"] >= UMBRAL and len([x for x in locales if x.get("ESTADO_DESCARGA") == "OK"]) < max_docs:
                if d["URL"] in ya:
                    fila["ESTADO_DESCARGA"] = "YA_DESCARGADO"
                else:
                    fila.update(descargar(cli, d["URL"], carpeta, cod, anio))
            else:
                fila["ESTADO_DESCARGA"] = "BAJO_PUNTAJE"
            locales.append(fila)
        ok = sum(1 for x in locales if x.get("ESTADO_DESCARGA") == "OK")
        log(f"{cod} {str(r.INSTITUCION)[:40]}: {len(pags)} páginas, {len(docs)} documentos, {ok} descargados, "
            f"{time.time() - t0:.0f}s")
        if not docs:
            locales.append({"FECHA": date.today().isoformat(), "CODIGO_INSTITUCION": cod, "DOMINIO": r.DOMINIO,
                            "URL": "", "ESTADO_DESCARGA": "SIN_DOCUMENTOS", "PAGINAS_VISITADAS": len(pags)})
        with lock:
            filas.extend(locales)

    with ThreadPoolExecutor(hilos) as ex:
        list(ex.map(una, inst.itertuples()))
    if navegador:
        filas.extend(_segundo_intento_navegador(cli, inst, filas, salida, anio, ya, max_docs, log))
    for f in filas:  # acceso protegido: el dominio respondió con un desafío
        if f.get("ESTADO_DESCARGA") == "SIN_DOCUMENTOS" and str(f.get("DOMINIO", "")).removeprefix("www.") in cli.protegidos:
            f["ESTADO_DESCARGA"] = "ACCESO_PROTEGIDO"
    nuevo = pd.DataFrame(filas)
    reg = pd.concat([previo, nuevo], ignore_index=True)
    reg.to_csv(reg_path, sep=";", index=False, encoding="utf-8-sig")
    return nuevo


def promover(validacion_docs: pd.DataFrame, candidatos: Path, documentos: Path, anio: int,
             estados_ok: tuple[str, ...] = ("OK", "FECHA_TEMPRANA", "SOLO_INCREMENTO", "POCOS_VALORES", "SIN_CIERRE",
                                            "SIN_FECHA", "INCOMPLETO_PAGINAS", "VALORES_TEMPORALES"),
             referencia: set[str] | None = None, log=print) -> pd.DataFrame:
    """Copia a 01_DOCUMENTOS los candidatos validados como documentos de precios del año.
    No sobrescribe: si ya existe un archivo con el mismo contenido se omite.

    referencia: instituciones que publican sus valores dentro del mismo año (públicas, ver dpcol.regimen).
    Para ellas el acto vigente del año anterior, con precios, se copia a <inst>/<año-1>/: es la base de la
    referencia y de la proyección por índice mientras sale el acto del año."""
    vig = pd.to_numeric(validacion_docs.VIGENCIA_DETECTADA, errors="coerce")
    # actos válidos del año; tablas oficiales sin acto identificado solo si dicen explícitamente el año
    v = validacion_docs[(validacion_docs.ESTADO_DOC.isin(estados_ok) & (vig == anio))
                        | (validacion_docs.ESTADO_DOC.isin(["SIN_ACTO_IDENTIFICADO", "SIN_FECHA"]) & (vig == anio))]
    v = v.assign(ANIO_DESTINO=anio)
    if referencia:
        obs = validacion_docs.get("OBSERVACIONES", pd.Series("", index=validacion_docs.index)).astype(str)
        r = validacion_docs[validacion_docs.CODIGO_INSTITUCION.astype(str).isin(referencia) & (vig == anio - 1)
                            & ~validacion_docs.ESTADO_DOC.isin(["NO_LEGIBLE", "SIN_PRECIOS", "ERROR_LECTURA", "NO_PDF"])
                            & ~obs.str.contains("SIN_PRECIOS|VALORES_TEMPORALES")]
        v = pd.concat([v, r.assign(ANIO_DESTINO=anio - 1)], ignore_index=True)
    existentes = {}
    for a in sorted(set(v.ANIO_DESTINO)):
        for f in documentos.glob(f"*/{a}/*"):
            if f.is_file():
                existentes[hashlib.sha256(f.read_bytes()).hexdigest()] = f
    out = []
    for x in v.itertuples():
        src = candidatos / x.RUTA
        inst_dir = next(iter(documentos.glob(f"{x.CODIGO_INSTITUCION}-*")), None)
        destino = (inst_dir or documentos / src.parts[-3]) / str(x.ANIO_DESTINO) / src.name
        sha = hashlib.sha256(src.read_bytes()).hexdigest()
        if sha in existentes:
            out.append({"ARCHIVO": src.name, "ESTADO_PROMOCION": "YA_EXISTE", "DESTINO": str(existentes[sha])})
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, destino)
        existentes[sha] = destino
        out.append({"ARCHIVO": src.name, "ESTADO_PROMOCION": "PROMOVIDO" if x.ANIO_DESTINO == anio else "PROMOVIDO_REFERENCIA",
                    "DESTINO": str(destino),
                    "ESTADO_DOC": x.ESTADO_DOC, "ACTO": getattr(x, "ACTO", "")})
        log(f"   promovido {destino}")
    return pd.DataFrame(out)


def depurar_candidatos(salida: Path, anio: int, log=print) -> int:
    """Retira de _candidatos los archivos que con las reglas de puntaje vigentes ya no pasan el umbral
    (p. ej. descargados por una versión anterior del descargador). Devuelve cuántos retiró."""
    reg_path = salida / f"descargador_urls_{anio}.csv"
    if not reg_path.exists():
        return 0
    reg = pd.read_csv(reg_path, sep=";", dtype=str).fillna("")
    reg = reg[reg.get("ARCHIVO", pd.Series("", index=reg.index)) != ""]
    mejor = {}
    for x in reg.itertuples():
        mejor[x.ARCHIVO] = max(mejor.get(x.ARCHIVO, -99), puntaje(x.URL, x.TEXTO, anio))
    n = 0
    for f in (salida / "_candidatos").glob(f"*/{anio}/*"):
        if f.name in mejor and mejor[f.name] < UMBRAL:
            f.unlink()
            n += 1
    if n:
        log(f"   {n} candidatos retirados por puntaje bajo con las reglas vigentes")
    return n


def _regimen_anual() -> dict[str, bool]:
    """Instituciones marcadas ANUAL_ACTO en el régimen (aunque sean oficiales, p. ej. la Militar)."""
    from .regimen import leer
    r = leer()
    return {c: True for c in r.loc[r.REGIMEN == "ANUAL_ACTO", "CODIGO_INSTITUCION"]}


def ciclo(precios: Path, anio: int, paginas_csv: Path, base: Path | None = None, solo: list[str] | None = None,
          navegador: bool = True, log=print) -> pd.DataFrame:
    """Una corrida completa: descubrir y descargar → validar candidatos del año → promover a
    01_DOCUMENTOS → bitácora (descargas_web.csv) → resumen por institución."""
    from .desde_ancho import leer_base
    from .validar_documentos import programas_activos_por_institucion, validar_carpeta

    salida = precios / "03_SALIDAS" / str(anio) / "descargador"
    inst = pd.read_csv(paginas_csv, sep=";", dtype=str).fillna("")
    if solo:
        inst = inst[inst.CODIGO_INSTITUCION.isin(solo)]
    inst["PRIORIDAD"] = pd.to_numeric(inst.get("PRIORIDAD", 1), errors="coerce").fillna(9)
    vistos = correr(precios, anio, inst, salida, navegador=navegador, log=log)
    candidatos = salida / "_candidatos"
    depurar_candidatos(salida, anio, log=log)
    from .navegador import incorporar_manuales
    carpetas = {str(r.CODIGO_INSTITUCION): _carpeta_inst(salida, str(r.CODIGO_INSTITUCION), r.INSTITUCION, anio).parent.name
                for r in inst.itertuples()}
    incorporar_manuales(salida, candidatos, anio, carpetas, log=log)
    programas = programas_activos_por_institucion(leer_base(base)) if base else None
    if candidatos.exists() and any(candidatos.glob(f"*/{anio}/*")):
        docs, _ = validar_carpeta(candidatos, anio, carpetas_anio=(anio,), programas_por_inst=programas,
                                  cache=precios / "03_SALIDAS" / "_texto_documentos")
    else:
        docs = pd.DataFrame(columns=["CODIGO_INSTITUCION", "ARCHIVO", "RUTA", "ESTADO_DOC", "VIGENCIA_DETECTADA"])
    docs.to_csv(salida / f"validacion_candidatos_{anio}.csv", sep=";", index=False, encoding="utf-8-sig")
    from .regimen import codigos_no_anuales
    oficiales = set(inst.loc[inst.get("FUENTE_DOMINIO", pd.Series("", index=inst.index)).str.contains("Oficial"),
                             "CODIGO_INSTITUCION"])
    ref = (codigos_no_anuales() | oficiales) - {c for c, r in _regimen_anual().items() if r}
    prom = promover(docs, candidatos, precios / "01_DOCUMENTOS", anio, referencia=ref, log=log) if len(docs) else pd.DataFrame()
    # bitácora de lo que entra a 01_DOCUMENTOS
    promovidos = prom.ESTADO_PROMOCION.isin(["PROMOVIDO", "PROMOVIDO_REFERENCIA"]) if len(prom) else pd.Series(dtype=bool)
    if promovidos.any():
        reg = pd.read_csv(salida / f"descargador_urls_{anio}.csv", sep=";", dtype=str)
        bit = []
        for x in prom[promovidos].itertuples():
            u = reg[reg.ARCHIVO == x.ARCHIVO].tail(1)
            bit.append({"FECHA": date.today().isoformat(), "CODIGO_INSTITUCION": x.ARCHIVO.split("_")[0],
                        "URL": u.URL.iat[0] if len(u) else "", "ARCHIVO": Path(x.DESTINO).name,
                        "SHA256": u.SHA256.iat[0] if len(u) else "", "DESCRIPCION": f"descargador {anio}: {x.ACTO}"})
        f = precios / "03_SALIDAS" / "descargas_web.csv"
        pd.DataFrame(bit).to_csv(f, sep=";", index=False, header=not f.exists(), mode="a", encoding="utf-8")
    # resumen por institución
    filas = []
    for r in inst.itertuples():
        v = vistos[vistos.CODIGO_INSTITUCION == r.CODIGO_INSTITUCION] if len(vistos) else vistos
        d = docs[docs.CODIGO_INSTITUCION.astype(str) == r.CODIGO_INSTITUCION] if len(docs) else docs
        en_docs = list((precios / "01_DOCUMENTOS").glob(f"{r.CODIGO_INSTITUCION}-*/{anio}/*"))
        validos = d[d.ESTADO_DOC.isin(["OK", "FECHA_TEMPRANA", "SOLO_INCREMENTO", "POCOS_VALORES", "SIN_CIERRE",
                                       "SIN_FECHA", "INCOMPLETO_PAGINAS", "VALORES_TEMPORALES"])] if len(d) else d
        protegido = len(v) and (v.get("ESTADO_DESCARGA", pd.Series(dtype=str)) == "ACCESO_PROTEGIDO").any()
        sin_acceso = len(v) and (v.get("ESTADO_DESCARGA", pd.Series(dtype=str)) == "SIN_DOCUMENTOS").all() \
            and pd.to_numeric(v.get("PAGINAS_VISITADAS", pd.Series(dtype=str)), errors="coerce").fillna(0).sum() == 0
        estado = ("DOCUMENTO_DELANIO_DESTINO" if en_docs else "CANDIDATOS_SIN_ACTO" if len(d) else
                  "ACCESO_PROTEGIDO" if protegido else "SIN_ACCESO" if (sin_acceso or not len(v)) else
                  "SIN_DOCUMENTOS_RELEVANTES")
        filas.append({"CODIGO_INSTITUCION": r.CODIGO_INSTITUCION, "INSTITUCION": r.INSTITUCION, "DOMINIO": r.DOMINIO,
                      "DOCUMENTOS_VISTOS": int(v.URL.astype(bool).sum()) if len(v) else 0,
                      "DESCARGADOS": int((v.get("ESTADO_DESCARGA", pd.Series(dtype=str)) == "OK").sum()) if len(v) else 0,
                      "CANDIDATOS_VALIDADOS": len(d), "VALIDOS_DELANIO_DESTINO": len(validos),
                      "ARCHIVOS_EN_01_DOCUMENTOS": len(en_docs), "ESTADO": estado})
    res = pd.DataFrame(filas)
    res.to_csv(salida / f"resumen_descargador_{anio}.csv", sep=";", index=False, encoding="utf-8-sig")
    cola_manual(res, inst, salida, anio)
    return res


def actualizar_extraccion(precios: Path, anio: int, base: Path, log=print) -> pd.DataFrame | None:
    """Fase 4: con los documentos del año ya en 01_DOCUMENTOS, valida, extrae y resume cobertura.

    Referencias para el control de calidad: base anterior (precios del año previo) y costo SNIES del
    año previo, porque los del año objetivo aún no existen; un incremento normal (≈5–8 %) queda dentro
    del ±10 % del control."""
    from .desde_ancho import leer_base
    from .extraccion import correr as extraer
    from .io import escribir_csv
    from .maestro import cargar_periodos
    from .validar_documentos import programas_activos_por_institucion, validar_carpeta

    documentos = precios / "01_DOCUMENTOS"
    con_docs = sorted({f.parent.parent.name.split("-")[0] for f in documentos.glob(f"*/{anio}/*") if f.is_file()})
    if not con_docs:
        log("   sin documentos del año: no hay extracción que actualizar")
        return None
    salida = precios / "03_SALIDAS" / str(anio)
    programas = programas_activos_por_institucion(leer_base(base))
    docs, inst = validar_carpeta(documentos, anio, carpetas_anio=(anio,), programas_por_inst=programas,
                                 cache=precios / "03_SALIDAS" / "_texto_documentos", solo=set(con_docs))
    escribir_csv(docs, salida / f"validacion_documentos_{anio}.csv")
    escribir_csv(inst, salida / f"validacion_instituciones_{anio}.csv")
    per = cargar_periodos().set_index("ANIO")["ID_PRD"].astype(int)
    previo = salida.parent / str(anio - 1) / f"panorama_snies_programas_{anio - 1}.csv"
    r = extraer(precios, anio, int(per[anio]), base, precios / "02_BASES" / "T08_PRECIOS.csv", previo,
                salida / "extraccion", log=log, solo=con_docs, id_prd_snies=int(per[anio - 1]))
    r = r[r.CODIGO_INSTITUCION.astype(str).isin(con_docs)]
    log(f"   extracción {anio}: {len(r)} instituciones, {int(r.EXTRAIDOS.sum())} programas, "
        f"calidad OK en {int((r.CALIDAD_EXTRACCION == 'OK').sum())}")
    try:
        extraer_referencias(precios, anio, base, log=log)
    except Exception as e:  # la referencia de las públicas no debe tumbar la extracción del año
        log(f"   referencias {anio - 1}: error {e}")
    return r


def _aceptar_fecha_base(docs: pd.DataFrame, vinst: pd.DataFrame, anio_ref: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """En las públicas el documento vigente suele citar en el encabezado el acuerdo de base (p. ej. USCO:
    Acuerdo 010 de 2024) aunque sus valores sean del año: si la vigencia detectada es la de referencia, la
    fecha fuera de rango no lo descarta."""
    from .validar_documentos import resumen_institucion

    if docs.empty or "VIGENCIA_DETECTADA" not in docs:
        return docs, vinst
    m = (docs.ESTADO_DOC == "FECHA_FUERA_DE_RANGO") & (docs.VIGENCIA_DETECTADA.astype(str).str[:4] == str(anio_ref))
    if not m.any():
        return docs, vinst
    docs = docs.copy()
    docs.loc[m, "ESTADO_DOC"] = "FECHA_TEMPRANA"
    docs.loc[m, "OBSERVACIONES"] = docs.loc[m, "OBSERVACIONES"].fillna("").astype(str) + "; FECHA_ACTO_BASE"
    return docs, resumen_institucion(docs, anio_ref)


def extraer_referencias(precios: Path, anio: int, base: Path, log=print) -> pd.DataFrame | None:
    """Precios del acto vigente del año anterior de las instituciones que publican dentro del año
    (públicas; ver dpcol.regimen y promover(referencia=...)). Se validan y extraen con el mismo extractor,
    sin tocar las salidas del año anterior: todo queda en 03_SALIDAS/<año>/referencia/. El panorama
    granular lo usa como precio de referencia y para proyectar por índice."""
    from .desde_ancho import leer_base
    from .extraccion import correr as extraer
    from .io import escribir_csv
    from .maestro import cargar_periodos
    from .regimen import codigos_no_anuales
    from .validar_documentos import programas_activos_por_institucion, validar_carpeta

    anio_ref = anio - 1
    documentos = precios / "01_DOCUMENTOS"
    pag = Path(__file__).resolve().parent.parent / "fuentes" / "paginas_ies.csv"
    inst = pd.read_csv(pag, sep=";", dtype=str).fillna("") if pag.exists() else pd.DataFrame(columns=["CODIGO_INSTITUCION"])
    oficiales = set(inst.loc[inst.get("FUENTE_DOMINIO", pd.Series("", index=inst.index)).str.contains("Oficial"),
                             "CODIGO_INSTITUCION"])
    ref = (codigos_no_anuales() | oficiales) - set(_regimen_anual())
    con_docs = sorted({f.parent.parent.name.split("-")[0] for f in documentos.glob(f"*/{anio_ref}/*")
                       if f.is_file() and f.parent.parent.name.split("-")[0] in ref})
    if not con_docs:
        return None
    salida = precios / "03_SALIDAS" / str(anio) / "referencia"
    programas = programas_activos_por_institucion(leer_base(base))
    docs, vinst = validar_carpeta(documentos, anio_ref, carpetas_anio=(anio_ref,), programas_por_inst=programas,
                                  cache=precios / "03_SALIDAS" / "_texto_documentos", solo=set(con_docs))
    docs, vinst = _aceptar_fecha_base(docs, vinst, anio_ref)
    escribir_csv(docs, salida / f"validacion_documentos_{anio_ref}.csv")
    escribir_csv(vinst, salida / f"validacion_instituciones_{anio_ref}.csv")
    per = cargar_periodos().set_index("ANIO")["ID_PRD"].astype(int)
    panorama = precios / "03_SALIDAS" / str(anio_ref) / f"panorama_snies_programas_{anio_ref}.csv"
    from .extraer import fijar_anio
    try:
        r = extraer(precios, anio_ref, int(per[anio_ref]), base, precios / "02_BASES" / "T08_PRECIOS.csv", panorama,
                    salida, log=log, solo=con_docs, val_dir=salida)
    except ValueError as e:  # ningún acto de referencia trajo precios por programa
        log(f"   referencias {anio_ref}: sin precios por programa ({e})")
        return None
    finally:
        fijar_anio(anio)  # el extractor quedó en el año de referencia
    r = r[r.CODIGO_INSTITUCION.astype(str).isin(con_docs)]
    log(f"   referencias {anio_ref} (actos vigentes de públicas): {len(r)} instituciones, "
        f"{int(r.EXTRAIDOS.sum())} programas")
    return r


def cola_manual(res: pd.DataFrame, inst: pd.DataFrame, salida: Path, anio: int) -> pd.DataFrame:
    """Instituciones que el programa no puede leer (desafío anti‑bots o sitio sin respuesta) o con nota
    manual en paginas_ies.csv, sin documento del año todavía: qué revisar en el navegador y dónde dejarlo."""
    nota = inst.set_index("CODIGO_INSTITUCION").get("NOTA_MANUAL", pd.Series(dtype=str))
    paginas = inst.set_index("CODIGO_INSTITUCION").get("URL_PAGINA", pd.Series(dtype=str))
    c = res[(res.ESTADO.isin(["ACCESO_PROTEGIDO", "SIN_ACCESO"]) | res.CODIGO_INSTITUCION.map(nota).fillna("").astype(bool))
            & (res.ESTADO != "DOCUMENTO_DELANIO_DESTINO")].copy()
    c["PAGINA_A_REVISAR"] = c.CODIGO_INSTITUCION.map(paginas).fillna("").str.split("|").str[0]
    c.loc[c.PAGINA_A_REVISAR == "", "PAGINA_A_REVISAR"] = "https://www." + c.DOMINIO.str.removeprefix("www.") + "/"
    c["QUE_BUSCAR"] = c.CODIGO_INSTITUCION.map(nota).fillna("").replace("", f"Acuerdo/resolución de derechos pecuniarios {anio}")
    c["DONDE_DEJARLO"] = f"03_SALIDAS/{anio}/descargador/_manual/" + c.CODIGO_INSTITUCION + "_<nombre>.pdf"
    c = c[["CODIGO_INSTITUCION", "INSTITUCION", "ESTADO", "PAGINA_A_REVISAR", "QUE_BUSCAR", "DONDE_DEJARLO"]]
    c.to_csv(salida / f"cola_manual_{anio}.csv", sep=";", index=False, encoding="utf-8-sig")
    return c

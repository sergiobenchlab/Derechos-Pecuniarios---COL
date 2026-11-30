# Plan: descargador de actos de derechos pecuniarios 2027

Objetivo: conseguir, para cada institución del catálogo, el acto administrativo que fija los
derechos pecuniarios de la vigencia 2027 (acuerdo, resolución o acta, completo y firmado),
dejarlo validado en `01_DOCUMENTOS/<CÓD>-<IES>/2027/` y alimentar la extracción hasta el
T08 2027 (`ID_PRD` 63).

## 1. Calendario

| Ventana | Qué pasa | Qué hacemos |
|---|---|---|
| Ago–oct 2026 | Algunas IES aprueban temprano (consejos de agosto–octubre) | Primera corrida al arrancar: recoge lo ya publicado |
| 1 nov – 15 dic 2026 | Plazo legal para reportar al MEN y publicar en la web (Res. 20434/2016 mod. 19591/2017) | Corrida **dos veces por semana** |
| 16 dic 2026 – 31 ene 2027 | Rezagados, correcciones, actos modificatorios | Corrida semanal; solicitud formal a Secretarías Generales de las que falten |
| Feb 2027 | Cierre | Corrida final, T08 2027 y reporte de cobertura |

## 2. Flujo

```
catálogo de páginas ─► descubrimiento ─► descarga ─► validación 2027 ─► extracción ─► T08 2027
 (URL_PAGINA)          (enlaces PDF/XLSX   (desde el Mac,  (acto, fecha,      (genérico +
                        candidatos)         bitácora, sha)  vigencia, firmas)  adaptadores)
```

Todo queda trazado en `fuentes/catalogo_fuentes.csv` (una fila por institución y año, con
`ESTADO`: PENDIENTE → URL_IDENTIFICADA → DESCARGADO → VALIDADO → EXTRAIDO, o NO_PUBLICADO /
ERROR) y en `03_SALIDAS/descargas_web.csv` (cada archivo bajado: fecha, URL, sha256, nota).

### 2.1 Catálogo de páginas fuente

La mayoría de las instituciones no tiene URL registrada: los documentos 2026 vinieron del
SharePoint. Primer entregable: **`URL_PAGINA` para las 80 instituciones**, en tres pasos:
1. Reusar las URL conocidas de 2026 (`descargas_web.csv`, archivos `*_url.txt`).
2. Para el resto, búsqueda web dirigida (`"<IES> derechos pecuniarios 2027"`, `"... acuerdo
   matrícula 2027"`, página de transparencia o Secretaría General) y verificación humana de la
   página propuesta.
3. Marcar el CMS del sitio (WordPress, Drupal, SharePoint/aspx, S3, otro), porque define la
   estrategia de descubrimiento.

### 2.2 Descubrimiento (en orden, por institución)

1. **Página conocida**: descargar `URL_PAGINA` y listar enlaces a PDF/XLSX/DOCX cuyo texto o
   nombre de archivo mencione `2027`, `pecuniari`, `matr[ií]cula`, `tarifa`, `acuerdo`, `resoluci`.
2. **API del CMS** (funcionó en 2026 donde la página no listaba el acto):
   - WordPress: `/wp-json/wp/v2/media?search=<término>&after=2026-06-01&per_page=100`.
   - Drupal: carpetas `sites/default/files/2026-MM/` enlazadas desde las páginas de documentos.
3. **Búsqueda web** con el nombre del acto del año anterior + 2027.
4. **Navegador sin interfaz** (Playwright con el Chrome del Mac) solo para páginas que arman los
   enlaces con JavaScript.
5. **Cola manual**: sitios con protección anti‑bots o que exigen sesión. **No se evaden
   protecciones**; se revisan en el navegador y se descargan a mano (queda registrado igual).

### 2.3 Descarga

- Se ejecuta **en el Mac**: la red de la sesión en la nube bloquea los sitios universitarios.
- Cliente con agente de navegador, tiempo límite, 3 reintentos con espera y máximo 1 petición
  por segundo por dominio.
- Se guarda con nombre normalizado `<CÓD>_2027_<descripción>.<ext>`; si el sha256 ya existe no
  se duplica; si la URL publica una versión nueva se guarda como `_v2` (nunca se sobrescribe).
- Bitácora en `descargas_web.csv` y actualización de `URL_DOCUMENTO`, `SHA256`,
  `FECHA_DESCARGA` y `ESTADO` en el catálogo.

### 2.4 Validación 2027

`dpcol validar-documentos --anio 2027` con las mismas reglas de 2026, desplazadas un año: acto
identificado, expedición entre junio y diciembre de 2026 (o fecha temprana justificada),
vigencia 2027, páginas completas, cierre/firmas. Resultado por documento y por institución;
lo que no pase queda en `notas_revision_2027.csv` con la razón (p. ej. “solo tabla”, “acto
incompleto en la fuente”).

### 2.5 Extracción

`dpcol.extraccion.correr(anio=2027, id_prd=63)`, con el extractor genérico, los adaptadores por
institución y el control de calidad contra la base 2026 y el SNIES. Al pasar de año, se espera
que una parte de los adaptadores falle por cambios de formato: cada fallo queda visible como
`SIN_EXTRACCION` o `REVISAR_EXTRACCION` y se ajusta el adaptador.

## 3. Fases

| Fase | Contenido | Entregable |
|---|---|---|
| 0. Año como parámetro | Quitar el año fijo de validación, extracción y adaptadores (varios buscan “2026” en el texto); periodo 2027 en `config/periodos.csv` | Pruebas pasando con 2026 y 2027 |
| 1. Catálogo de URLs | `URL_PAGINA` y CMS para las 80 instituciones | Catálogo 2027 con `URL_IDENTIFICADA` |
| 2. Descargador v1 | `dpcol/descargador.py` + comando `python -m dpcol descargar --anio 2027` (pasos 2.2.1–2.2.3, 2.3) | Primera corrida y bitácora |
| 3. Páginas con JavaScript y cola manual | Playwright en el Mac; lista de pendientes manuales | Cobertura de los sitios difíciles |
| 4. Corridas periódicas | Según el calendario; validación y extracción incrementales; tablero de cobertura por institución | T08 2027 parcial cada semana y final en febrero |

## 4. Riesgos

- **Actos no publicados** (solo tabla, acto incompleto): solicitud formal a la Secretaría General
  con plantilla; mientras tanto la tabla oficial entra como `tabla_oficial_sin_acto`.
- **Sitios migrados o caídos**: copia en el Wayback Machine cuando esté disponible.
- **Protección anti‑bots / JavaScript**: Playwright o cola manual, sin evadir protecciones.
- **Cambios de formato**: los adaptadores se revisan con el control de calidad de cada corrida.

## 5. Decisiones (30-nov-2026)

1. **Ejecución programada en el Mac**: agente launchd, lunes y jueves 7:10; después del 15 de
   diciembre solo lunes (`scripts/instalar_programacion.sh`; registros en
   `03_SALIDAS/<año>/descargador/logs/`). Cada corrida hace `git pull` antes de ejecutar.
2. **Alcance**: las 80 instituciones de la base, con prioridad. `fuentes/paginas_ies.csv` admite más
   filas (`PRIORIDAD` > 1) para ampliar con la lista del MEN (datos.gov.co, conjunto n5yy-8nav).
3. **Solo lo publicado en la web**: no se envían solicitudes a las Secretarías Generales por ahora.

## 6. Estado de implementación

- Fase 0 (año como parámetro): hecha (`extraer.fijar_anio`).
- Fase 1 (sitios): `fuentes/paginas_ies.csv` con dominio para las 80 (actos 2026 o MEN) y página
  semilla cuando se conoce.
- Fase 2 (descargador v1): `python -m dpcol descargar --precios PRECIOS --anio 2027 --base BASE`.
  Salidas en `03_SALIDAS/<año>/descargador/`: `descargador_urls_<año>.csv` (cada URL vista, puntaje,
  estado), `_candidatos/`, `validacion_candidatos_<año>.csv`, `resumen_descargador_<año>.csv`.
  Los candidatos validados como documentos del año se copian a `01_DOCUMENTOS/<CÓD>-<IES>/<año>/`.
- Fase 3 (JavaScript y cola manual): `dpcol/navegador.py`. Las instituciones sin ningún documento
  sobre el umbral se reabren con Playwright + Chrome (semillas e inicio, un nivel más en enlaces de
  matrícula/tarifas). Ante un desafío anti‑bots (Incapsula, Cloudflare, redirección de verificación,
  captcha) el programa se detiene y la institución queda `ACCESO_PROTEGIDO`. `cola_manual_<año>.csv`
  dice qué página revisar y qué buscar (`NOTA_MANUAL` en `paginas_ies.csv`); lo descargado a mano se
  deja en `03_SALIDAS/<año>/descargador/_manual/<CÓD>_<nombre>.pdf` y la siguiente corrida lo valida y
  lo promueve como cualquier candidato.
- Fase 4 (corridas periódicas con extracción): la corrida programada termina con
  `actualizar_extraccion()`: valida `01_DOCUMENTOS/*/<año>/`, extrae precios de esas instituciones
  (adaptadores incluidos) con el costo SNIES del año previo como referencia de unidad y escribe
  `03_SALIDAS/<año>/extraccion/` y `validacion_*_<año>.csv`.


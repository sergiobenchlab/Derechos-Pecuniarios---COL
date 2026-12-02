# Metodología de normalización

## Formato T08

| Columna | Descripción |
|---|---|
| `ID_IES` | ID de institución en el aplicativo (incluye seccionales) |
| `ID_PRGRM` | ID de programa en el aplicativo |
| `ID_PRD` | Período: 57=2024, 59=2025, 61=2026, 63=2027 (supuesto, confirmar) |
| `FCH_INC_PRD` | Fecha de inicio del período, serial de Excel (45292 = 2024‑01‑01) |
| `PRC` | Precio tal como lo publica la fuente |
| `FUENTE` | `DERECHOS PECUNIARIOS` (publicado por la IES) o `SNIES` |
| `PRC_HMGNZD` | Precio equivalente a un semestre (6 meses). Vacío en filas SNIES, como en el histórico |
| `PRD_PRC` | Unidad con la que se interpretó `PRC` |

## Conversión a equivalente semestral

| Unidad | Factor sobre `PRC` |
|---|---|
| Semestral | ×1 |
| Anual | ×0,5 |
| Cuatrimestral | ×1,5 |
| Trimestral | ×2 |
| Bimestral / Mensual | ×3 / ×6 |
| Crédito | × créditos ÷ períodos × (6 ÷ meses del período del programa) |
| Total / Cohorte | ÷ (períodos × meses del período ÷ 6) |
| Periodo | × 6 ÷ meses del período del programa |

Créditos, períodos y periodicidad salen del maestro de programas (base ancha).
Si la periodicidad es `Periodos`, `Sin definir` o vacía se asume semestral y se marca.

Verificado contra `T08_PRECIOS.csv` (2024‑2026): estas reglas reproducen la
homogeneización original en el 95 % de las filas (18.144 de 19.064).

## SNIES como referencia

El precio SNIES está expresado por período del programa; se lleva a semestre
con la periodicidad. `RATIO_SNIES = PRC_HMGNZD / SNIES_semestral`:

- `0,6 ≤ ratio ≤ 1,6` → **OK**.
- Fuera de ese rango se prueban las demás unidades; si alguna deja el ratio en
  `[0,8; 1,25]` se usa esa unidad → **UNIDAD_REINTERPRETADA** (p. ej. un "Total"
  que en realidad es semestral). El `PRC` no cambia.
- Programa anual con precio "Semestral" ≈ SNIES anual → **REVISAR_PERIODICIDAD**
  (puede estar mal la etiqueta o la periodicidad del maestro). No se cambia.
- Ninguna unidad lo explica → **REVISAR_RATIO_SNIES**. No se cambia.

## Estados

| Estado | Significado |
|---|---|
| `OK` | Unidad declarada coherente con SNIES |
| `SIN_REFERENCIA_SNIES` | No hay SNIES para comparar; se usa la unidad declarada |
| `UNIDAD_REINTERPRETADA` | Se cambió la unidad por evidencia de SNIES |
| `UNIDAD_ASUMIDA` | Unidad vacía o no reconocida; se asumió semestral |
| `REVISAR_PERIODICIDAD` | Ambigüedad anual/semestral |
| `REVISAR_RATIO_SNIES` | Diferencia con SNIES que ninguna unidad explica |
| `REVISAR_RANGO` | `PRC_HMGNZD` fuera de [100.000; 150.000.000] |
| `REVISAR_SIN_MAESTRO` | Precio por crédito/total sin créditos o períodos en el maestro |
| `ERROR_VALOR` | `PRC` > 500 millones (error de separadores) |
| `SIN_PRECIO` | Sin valor |

`ALERTA_VARIACION` marca variaciones anuales fuera de [‑5 %, +25 %] (mediana
histórica ≈ 5,5 %) y `PRC_CON_DECIMALES` marca precios con centavos.

## Hallazgos sobre la base 2026 (T08_PRECIOS.csv, mar‑2026)

- La homogeneización por **crédito** original era correcta (precio × créditos/períodos ≈ SNIES, mediana 1,00);
  el notebook de auditoría la descartó.
- La regla del notebook "si DP > 2,5 × SNIES, usar SNIES" reemplazaba datos de la IES por SNIES. Se eliminó.
- Cerca de la mitad de las filas marcadas **Total** son en realidad semestrales (ratio ≈ 1 con SNIES).
- **1.653 filas de 2026 (65 IES) tienen precios con decimales** y variación mediana de exactamente 5,5 %
  sobre 2025: muy probablemente son proyecciones, no precios publicados.
- `on_bad_lines='skip'` en los notebooks descartaba filas sin aviso; aquí está prohibido.

## Validación de documentos fuente (`dpcol validar-documentos`)

Para los precios del año N se espera un **acto administrativo** (acuerdo, resolución,
acta, circular, orden ejecutiva…) **expedido en noviembre o diciembre de N‑1**, que diga
que fija valores **para N**, con su tabla de valores, todas sus páginas y su cierre/firma.
Se revisan las carpetas `N-1/` y `N/` de cada institución, porque un acto expedido en
2025 para 2026 puede haber quedado en `2025/` por el año de su nombre.

Por documento se extrae el texto (OCR con Tesseract en páginas escaneadas, guardado en
caché) y se determina:

| Campo | Cómo |
|---|---|
| Acto | Tipo + identificador en el encabezado; se prefiere el que va seguido de "por el/la cual…" y se ignoran referencias ("Personería jurídica: Resolución…", "mediante Acuerdo…") |
| Fecha de expedición | "Dado en … a los 28 días del mes de noviembre de 2025"; si no, la fecha del encabezado |
| Vigencia | La del título ("…para el año 2026"); si no, en actos de sep‑dic se toma el año siguiente cuando se menciona |
| Completo | "Página X de N" vs. páginas del archivo, y cierre en la última página |
| Precios | Montos con separador de miles (con o sin `$`, también `1'200.000`) |
| Cobertura | % de programas activos de la institución cuyo nombre aparece en el texto |

Estados por documento: `OK`, `OTRO_ANIO_OK` (acto del año de su carpeta, p. ej. precios 2025
en `2025/`), `SOLO_INCREMENTO` (fija un % sin tabla), `FECHA_TEMPRANA` (ene‑oct de N‑1),
`FECHA_TARDIA` (ene‑mar de N), `SIN_CIERRE`, `SIN_FECHA`, `SIN_ACTO_IDENTIFICADO`
(tabla de tarifas sin acto), `FECHA_FUERA_DE_RANGO`, `INCOMPLETO_PAGINAS`,
`VIGENCIA_DISTINTA`, `SIN_PRECIOS` (p. ej. un reglamento), `NO_LEGIBLE`, `NO_PDF`.

Por institución: `COMPLETO` (al menos un acto `OK` para N), `REVISAR` (hay acto para N con
observaciones), `SOLO_TABULAR` (solo XLSX/CSV), `FALTA_ACTO`.

Caso de referencia — Universidad Simón Bolívar 2026: `PRECIOS 2026.pdf` (escaneado) es el
Acuerdo de Sala General No. 65 de 2025 (28‑nov‑2025), "para el año 2026", 9 de 9 páginas,
con cierre → `OK`. `SIMON_BOLIVAR_2026.pdf` es el Reglamento (Acuerdo 58 de 2019) → `SIN_PRECIOS`.

### Fuente completa "acto + tabla"

Algunas IES expiden un acto que solo fija el **porcentaje** de incremento (p. ej. "IPC + 1",
"será del 5,51 %") y publican los valores en una tabla aparte. Si para el año existe un acto
válido con estado `SOLO_INCREMENTO` o `POCOS_VALORES` y además una tabla con valores
(PDF con montos o XLSX/CSV), la institución queda `COMPLETO` con `TIPO_FUENTE = acto+tabla`.

### Búsqueda de actos faltantes (2026)

Cuando solo hay tablas de tarifas, se busca el acto en el sitio oficial (búsqueda web
restringida al dominio de la IES, revisión de las páginas de matrículas/derechos pecuniarios
y de las referencias que citan las propias tablas). Las descargas se hacen al equipo local,
se validan antes de copiarse a `01_DOCUMENTOS/<IES>/2026/`, y quedan registradas en
`03_SALIDAS/descargas_web.csv` y en el inventario (`ESTADO = DESCARGADO_WEB`, URL en `RUTA_ORIGINAL`).

### Revisión de cierres, firmas y fechas

- El cierre se busca en **todo** el documento con señales fuertes ("Dado en", "Comuníquese",
  "Cúmplase", "Firmado digitalmente", "El Presidente… El Secretario", "Cordialmente"), porque
  muchos actos llevan los anexos con las tablas **después** de la firma (Santo Tomás, Comfenalco,
  UDI, San José…). Las firmas digitales del PDF también cuentan como cierre (Andes, UNIR).
- Fechas de cierre con año en letras y paréntesis ("…de noviembre, de dos mil veinticinco (2025)")
  y fecha de **sesión** en el encabezado ("en sesión ordinaria No. 665 del cinco (05) de agosto de 2025").
- Si el título dice "valores … **temporales**", el acto se marca `VALORES_TEMPORALES` y no se toma
  como principal (Icesi Res. 1627: valores de inscripción anticipada).
- Las conclusiones de la revisión manual quedan en `03_SALIDAS/<año>/notas_revision_<año>.csv`.


## Actos con fecha temprana

Un acto válido para el año N expedido antes de noviembre de N‑1 cuenta como fuente completa
(`TIPO_FUENTE = acto_fecha_temprana`); se conserva la marca `FECHA_TEMPRANA` en el documento.

## Panorama SNIES (`dpcol panorama-snies`)

SNIES publica, por programa, el `COSTO_MATRÍCULA_ESTUD_NUEVOS` que reporta cada IES (consulta
pública HECAA → "Descargar programas"). No es necesariamente el precio del acto, pero sirve de
referencia. Por programa se lleva a equivalente semestral con la periodicidad de SNIES, se compara
con el precio DP y se clasifica: `DP_IGUAL_SNIES` (±0,2 %), `DP_CERCA_SNIES` (±10 %),
`DP_DIFERENCIA_MEDIA` (±20 %), `DP_DIFERENCIA_ALTA`, `DP_PROYECTADO` (precio con decimales),
`SIN_DP`, `SIN_SNIES`. Por institución: programas activos en SNIES, cobertura DP, conteos por
clase, mediana DP/SNIES, cuántos costos SNIES cambiaron frente a la base y estado del documento.

Lectura: un precio DP idéntico a SNIES puede significar que la IES reporta a SNIES el valor de
su acto o que la base se llenó con SNIES; solo la extracción del acto lo resuelve.

## Extracción de precios (`dpcol extraer`)

Por cada documento válido del año se aplican, en orden, y se consolida un precio por programa:

1. **Tablas** (PDF con capa de texto, pdfplumber) y **XLSX/CSV**: cruce por código SNIES de la fila
   o por nombre; se descartan columnas de matrícula extraordinaria, descuentos, año anterior,
   incrementos e inscripción; la columna "2026" tiene prioridad.
2. **Líneas de texto** (incluye OCR) y **texto con disposición** (tablas sin bordes):
   - cruce por código SNIES en la línea, nombre exacto, sin prefijo de nivel, sin nivel/modalidad/ciudad
     ("PREGRADO CICLOS PRESENCIAL … BARRANQUILLA"), prefijo único (nombres truncados) o aproximado único;
   - unidad por sección ("Valor crédito" / "Valor semestre");
   - nombres partidos en dos líneas, créditos antes del valor, `$` leído como `5` y espacios del OCR;
   - valores en miles de pesos;
   - "valor 2025 · % · valor 2026" → el valor después del %; "valor 2025 · %" sin columna 2026 →
     se calcula valor × (1 + %);
   - programa como encabezado y filas por semestre ("I", "II", "I‑IV", también en vertical): se toma
     la del primer semestre;
   - columnas separadas (lista de nombres y luego lista de montos) no se emparejan.
3. **Valor único** por grupo (p. ej. especialidades médico‑quirúrgicas o "todos los programas").

Prioridad al consolidar: código SNIES > nombre exacto > otros; cohorte de estudiantes nuevos
sobre antiguos; tabla sobre texto. Si un programa recibe valores distintos se marca `CONFLICTO`.

Lo extraído pasa por `normalizar` (con SNIES como referencia de unidad) y se compara con la base
anterior y con SNIES. **Control de calidad por institución**: si menos del 50 % de lo extraído está
a ±10 % de SNIES o de la base, la institución queda `REVISAR_EXTRACCION` y no se usa
automáticamente; sin precios extraídos queda `SIN_EXTRACCION`.

**Costo SNIES anual en posgrados por crédito (`SNIES_ANUAL`).** Algunas IES reportan a SNIES el
valor de un año académico aunque el programa declare periodicidad semestral: en especializaciones
de dos semestres, crédito × créditos del programa = costo SNIES; en maestrías de cuatro semestres,
crédito × créditos = 2 × costo SNIES. El precio extraído por crédito (crédito × créditos ÷ períodos)
es el semestral correcto y se conserva como `PRC_HMGNZD`. Cuando la unidad extraída es `Credito` y
el semestral extraído está a ±2 % de la mitad del costo SNIES, la fila se marca `SNIES_ANUAL` y
cuenta como consistente en el control de calidad. Si la base anterior copió el costo SNIES, ese
valor queda duplicado y debe reemplazarse por el extraído.

### Adaptadores por institución (`dpcol/adaptadores.py`)

Para formatos que la extracción genérica no lee bien. Sus precios tienen prioridad máxima al
consolidar y quedan con `CRUCE = adaptador_*`.

| Código | Institución | Regla |
|---|---|---|
| 1706 | Externado | Tabla de 17 columnas por programa (código SNIES); matrícula 2026 de admitidos (col. 12) en miles: semestre 1 en posgrado, primera fila del bloque (cohorte más reciente) en pregrado |
| 1818 | UCC | Una resolución por campus con tablas en imagen dentro de páginas con texto → OCR forzado; valor del crédito para estudiantes nuevos (primera columna; 0 = no abre cohorte); cruce restringido al campus del archivo |
| 4813 | CUN | Ciclos propedéuticos (TÉCNICO / TECNOLÓGICO / PROFESIONAL) con columnas NUEVOS/ANTIGUOS; cada ciclo se asigna al programa del nivel correspondiente |

Segunda tanda (`dpcol/adaptadores_inst.py`). Son **exclusivos**: reemplazan la extracción
genérica de la institución, que asignaba valores equivocados (p. ej. un valor único a todo).
Reciben también el texto en caché del documento; los de tablas escaneadas repiten el OCR con
segmentación por renglón (`--psm 6`, 300 dpi). Los montos se leen con `dinero()`, tolerante a
separadores de OCR ("10.144,100", "16 580 000", "4'370.822").

| Código | Institución | Regla |
|---|---|---|
| 2811 | Escuela Colombiana de Ingeniería | Posgrado: valor único del crédito (con la excepción que nombre el acto). Pregrado: la tabla por categoría es ilegible; se usa la matrícula máxima por área que fija el acto (ingenierías / economía y administración / matemáticas) |
| 2813 | EIA | Nombre del programa y valor "$ NN NNN NNN" en renglones separados; se excluyen "otros derechos" |
| 4702 | FESSANJOSE | Valor de matrícula único para todos los programas |
| 4710 | TecMD | Único valor de matrícula publicado (programas con registro calificado 2023–2024) aplicado a todos; queda marcado en el cruce |
| 2704 | CESA | Acta sin tabla; la tabla viene en el XLSX anexo por bloques (programa / "Valor ..." 2025, 2026); unidad según la etiqueta (semestre, programa, cuatrimestre) |
| 2712 | Konrad Lorenz | Bloques "a) Programa de X:" con 2025 → 2026 por cohorte; se toma 2026 de estudiantes nuevos |
| 2720 | Juan de Castellanos | Texto corrido "($valor) para los estudiantes del programa de NOMBRE" |
| 2744 | CESMAG | Valor del crédito 2026; si la columna es ilegible se calcula 2025 × (1 + incremento total del renglón), redondeado a mil |
| 2728 | Areandina | Tabla sede/nivel/modalidad/programa/código Banner/semestre leída por coordenadas, anclada en el código; valor del primer semestre disponible |
| 5802 | ECCI | Renglones programa + valores; se toma la matrícula 2026 (último valor ≥ 1 M), con modalidad según el título de la página |
| 2709 | San Martín | Solo artículos de matrícula: presencial por sede (encabezado "SEDE X") y a distancia por programa y ciudad |
| 1825 | Autónoma de Manizales | Tabla sin acto (OCR por renglón); cruce por código SNIES; valor de jornada diurna |
| 1812 | Medellín | Pregrado: promedio de las escalas socioeconómicas de la facultad (criterio de la base), solo con ≥ 5 escalas legibles. Posgrado: valor del crédito por nivel y área de conocimiento |
| 1710 | UPB (seccionales) | Resolución rectoral por seccional: bloques "PROGRAMA (SNIES nnnn)" con matrícula semestral promedio y valor del crédito; cruce exacto por código SNIES; cohorte según la sección (continuos o NUEVOS); se toma la matrícula (mayor valor del renglón) de la primera tabla del bloque. Las circulares de tarifas provisionales no se usan |
| 1830 | Autónoma de Occidente | Resolución por artículos: nuevos diurno (art. 2) con nocturno de respaldo (art. 4); antiguos hasta 2017 y excesos de créditos se omiten; virtual con columnas total/semestre/crédito → semestre; tecnológico presencial con valor único del texto; posgrado semestral o por crédito. Números de artículo leídos por OCR en orden creciente; nombres con ruido de OCR (también el prefijo de nivel: "EsDecialización") cruzados por similitud dentro del nivel y la modalidad. En tablas total/semestre/crédito se toma el semestre en cualquier artículo; las resoluciones solo de programas virtuales asumen modalidad virtual. Homónimos: híbrida y dual valen lo mismo que el presencial (lo dice la resolución); en posgrado, la versión virtual sin tabla propia toma el valor del homónimo (criterio de la base); el pregrado virtual tiene tabla propia (la base le había copiado el precio presencial) |

Casos sin adaptador por ser de unidad y no de extracción: Sergio Arboleda (valor por crédito de
especializaciones; SNIES y la base registran el valor anual como si fuera semestral).

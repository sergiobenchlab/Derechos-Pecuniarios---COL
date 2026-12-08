#!/bin/bash
# Corrida programada del descargador (launchd en el Mac). Lunes y jueves hasta el 15 de diciembre;
# después solo lunes. Variables: DPCOL_PRECIOS (carpeta PRECIOS) y DPCOL_ANIO (año de precios).
set -u
# caffeinate -i: el Mac no entra en reposo mientras corre (el 7-dic una caída de red dejó 40 sitios sin acceso)
export PATH="/opt/anaconda3/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PRECIOS="${DPCOL_PRECIOS:-$HOME/Documents/BENCHLAB/PRECIOS}"
ANIO="${DPCOL_ANIO:-2027}"
LOGS="$PRECIOS/03_SALIDAS/$ANIO/descargador/logs"
mkdir -p "$LOGS"
LOG="$LOGS/$(date +%Y-%m-%d_%H%M).log"
# base ampliada (base Benchlab + programas SNIES de las IES nuevas, dpcol base-ampliada) si existe
BASE="$PRECIOS/02_BASES/BASE_AMPLIADA_$ANIO.csv"
[ -f "$BASE" ] || BASE="$PRECIOS/02_BASES/PRECIOS_2026_AUDITORIA.xlsx"

dia=$(date +%u)   # 1 = lunes, 4 = jueves
mmdd=$(date +%m%d)
if [ "$dia" = "4" ] && { [ "$mmdd" -gt 1215 ] || [ "$mmdd" -lt 1101 ]; }; then
  echo "jueves fuera de la ventana 1-nov a 15-dic: no se corre" >> "$LOGS/omitidas.log"
  exit 0
fi

{
  echo "== $(date) | año $ANIO"
  cd "$REPO" && git pull -q --ff-only || echo "aviso: git pull falló; se usa el código local"
  caffeinate -i python3 -m dpcol descargar --precios "$PRECIOS" --anio "$ANIO" \
      --base "$BASE" --extraer
  echo "== fin $(date) (código de salida $?)"
} >> "$LOG" 2>&1

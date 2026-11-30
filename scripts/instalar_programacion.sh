#!/bin/bash
# Instala (o reinstala) la corrida programada del descargador en el Mac del usuario.
# Desinstalar: launchctl bootout gui/$(id -u)/co.benchlab.dpcol.descargar && rm ~/Library/LaunchAgents/co.benchlab.dpcol.descargar.plist
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Library/LaunchAgents/co.benchlab.dpcol.descargar.plist"
mkdir -p "$HOME/Library/LaunchAgents"
sed "s#__REPO__#$REPO#" "$REPO/scripts/co.benchlab.dpcol.descargar.plist" > "$DEST"
launchctl bootout "gui/$(id -u)/co.benchlab.dpcol.descargar" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
launchctl print "gui/$(id -u)/co.benchlab.dpcol.descargar" | grep -E "state|path" | head -5
echo "programado: lunes y jueves 7:10 (jueves solo entre 1-nov y 15-dic)"

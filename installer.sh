#!/bin/bash
# Met la page en service sur le Wi-Fi de la maison. Relançable sans risque.
set -euo pipefail
cd "$(dirname "$0")"
nom=local.zero-papier.web; agent="$HOME/Library/LaunchAgents/$nom.plist"; domaine="gui/$(id -u)"
mkdir -p logs
[ -x bin/zp-scan ] || ./construire.sh
python3 -c 'import sys; from zero_papier import acces; sys.exit(not acces.defini())' || ./zp motdepasse
sed "s#__PROJET__#$PWD#g" "launchd/$nom.plist" > "$agent"
launchctl bootout "$domaine/$nom" 2>/dev/null && sleep 1 || true
launchctl bootstrap "$domaine" "$agent"
echo "Page : http://$(scutil --get LocalHostName | tr 'A-Z' 'a-z').local:8765"
ip=$(ipconfig getifaddr en0 || ipconfig getifaddr en1 || true)
[ -z "$ip" ] || echo "ou   : http://$ip:8765"

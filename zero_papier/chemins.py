"""Où vivent les données. Hors d'iCloud et hors du dépôt, volontairement."""
import json
import os
from pathlib import Path

PROJET = Path(__file__).resolve().parent.parent
SCAN = PROJET / "bin" / "zp-scan"

RACINE = Path(os.environ.get("ZERO_PAPIER_RACINE", Path.home() / "ZeroPapier"))
ORIGINAUX = RACINE / "originaux"      # photos telles que reçues, jamais modifiées
DOCUMENTS = RACINE / "documents"      # PDF classés : catégorie/année/
DEPOT = RACINE / "depot"              # photos déposées à la main sur le Mac
BASE = RACINE / "base.sqlite"
CONFIG = RACINE / "config.json"       # empreinte du mot de passe et secret des sessions
# Copies temporaires, faites à la demande seulement (voir partage.py).
PARTAGE = Path(os.environ.get("ZERO_PAPIER_PARTAGE", Path.home() / "Library/Mobile Documents/com~apple~CloudDocs/Automations/zero-papier"))


def preparer() -> None:
    os.umask(0o077)                   # rien n'est lisible par un autre compte du Mac
    for d in (RACINE, ORIGINAUX, DOCUMENTS, DEPOT):
        d.mkdir(parents=True, exist_ok=True)


def config() -> dict:
    return json.loads(CONFIG.read_text()) if CONFIG.exists() else {}


def ecrire_config(valeurs: dict) -> None:
    CONFIG.write_text(json.dumps(valeurs, indent=2, ensure_ascii=False))
    CONFIG.chmod(0o600)

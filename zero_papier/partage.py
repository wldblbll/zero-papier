"""Copier un document dans iCloud Drive, à la demande, pour l'ouvrir hors de la maison.

Seule la copie demandée sort de l'archive, et elle est effacée au bout d'un jour.
On n'efface que ce qu'on a copié : le registre dit quoi, jamais le contenu du dossier.
"""
import json
import os
import shutil
import time

from . import chemins

DUREE_S = 24 * 3600


def _registre() -> dict[str, float]:
    f = chemins.RACINE / "partages.json"
    return json.loads(f.read_text()) if f.exists() else {}


def _ecrire(registre: dict[str, float]) -> None:
    f = chemins.RACINE / "partages.json"
    temporaire = f.with_suffix(".partiel")
    temporaire.write_text(json.dumps(registre, ensure_ascii=False))
    os.replace(temporaire, f)


def partager(b, doc_id: int) -> str:
    """Rend le nom du fichier copié. À appeler sous verrou."""
    d = b.execute("SELECT pdf FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not d:
        raise ValueError("Ce document n'existe plus.")
    source = chemins.DOCUMENTS / d["pdf"]
    if not chemins.PARTAGE.parent.is_dir():
        raise ValueError("Dossier iCloud introuvable sur ce Mac.")
    chemins.PARTAGE.mkdir(exist_ok=True)
    # Inscrit avant d'être copié : une copie interrompue sera effacée aussi.
    _ecrire({**_registre(), source.name: time.time() + DUREE_S})
    shutil.copyfile(source, chemins.PARTAGE / source.name)
    return source.name


def purger(noms: set[str] | None = None) -> int:
    """Efface les copies expirées, ou celles qui sont nommées. À appeler sous verrou."""
    registre, gardes = _registre(), {}
    for nom, fin in registre.items():
        if nom in noms if noms is not None else fin <= time.time():
            (chemins.PARTAGE / nom).unlink(missing_ok=True)
        else:
            gardes[nom] = fin
    if gardes != registre:
        _ecrire(gardes)
    return len(registre) - len(gardes)

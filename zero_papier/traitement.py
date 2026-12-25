"""De la photo au document classé."""
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from . import base, chemins, extraction, partage

ESSAIS_MAX = 3
ECART_PAGES_MS = 10 * 60 * 1000
LOT_ABANDONNE_MS = 60 * 60 * 1000
SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".pdf"}
CHAMPS = ("type", "emetteur", "categorie", "date_doc", "montant", "reference", "membre_id", "a_verifier")


class DejaEnCours(RuntimeError):
    pass


@contextmanager
def verrou(attente_s: float = 0):
    """Une seule écriture à la fois : le terminal et la page web partagent la base."""
    chemins.preparer()
    with open(chemins.RACINE / ".verrou", "w") as f:
        fin = time.monotonic() + attente_s
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if time.monotonic() >= fin:
                    raise DejaEnCours("Un traitement est déjà en cours, réessaie dans un instant.") from e
                time.sleep(0.3)
        yield


def _suffixe(contenu: bytes) -> str:
    if contenu[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if contenu[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if contenu[4:8] == b"ftyp":
        return ".heic"
    if contenu[:4] == b"RIFF" and contenu[8:12] == b"WEBP":
        return ".webp"
    if contenu[:4] in (b"II*\0", b"MM\0*"):
        return ".tif"
    if b"%PDF-" in contenu[:1024]:
        return ".pdf"
    raise ValueError("Format inconnu : il faut une photo ou un PDF.")


def recevoir(b, ident: str, contenu: bytes, prise_le: int, lot: str | None = None) -> bool:
    """Range l'original sur le disque. Rend False si on l'avait déjà."""
    sha = hashlib.sha256(contenu).hexdigest()
    if b.execute("SELECT 1 FROM photos WHERE sha=?", (sha,)).fetchone():
        b.execute("INSERT OR IGNORE INTO photos(id, sha, prise_le, statut) VALUES(?,?,?,'doublon')", (ident, sha, prise_le))
        b.commit()
        return False
    cible = chemins.ORIGINAUX / (sha[:24] + _suffixe(contenu))
    temporaire = cible.with_suffix(".partiel")
    with open(temporaire, "wb") as f:
        f.write(contenu)
        f.flush()
        os.fsync(f.fileno())
    if cible.suffix == ".pdf":
        # Refuser tout de suite un PDF protégé ou abîmé, plutôt qu'échouer au classement.
        r = subprocess.run([str(chemins.SCAN), "--verifier", str(temporaire)], capture_output=True, text=True, timeout=60)
        if r.returncode:
            temporaire.unlink()
            raise ValueError(r.stderr.strip().split("zp-scan : ")[-1] + ".")
    temporaire.replace(cible)
    # Un lot reste « en cours » tant que toutes ses pages ne sont pas arrivées.
    b.execute("INSERT INTO photos(id, sha, fichier, prise_le, lot, statut) VALUES(?,?,?,?,?,?)",
              (ident, sha, cible.name, prise_le, lot, "lot" if lot else "recue"))
    b.commit()
    return True


def recevoir_depot(b, dire=print) -> tuple[int, int]:
    nouvelles = echecs = 0
    for f in sorted(chemins.DEPOT.iterdir()):
        if f.suffix.lower() not in SUFFIXES:
            continue
        try:
            contenu = f.read_bytes()
            nouvelles += recevoir(b, "depot:" + hashlib.sha256(contenu).hexdigest(), contenu,
                                  int(f.stat().st_mtime * 1000))
            f.unlink()                        # l'original est à l'abri dans originaux/
        except (OSError, ValueError) as e:
            echecs += 1
            dire(f"  {f.name} : {e}")
    return nouvelles, echecs


def _nom(doc) -> str:
    morceaux = [doc["date_doc"] or "sans-date", doc["emetteur"] or "inconnu", doc["type"] or "Autre"]
    if doc["montant"] is not None:
        morceaux.append(f"{doc['montant']:.2f}€".replace(".", ","))
    propre = "_".join(re.sub(r"[^\w€,.-]+", "-", str(m)).strip("-.")[:60] for m in morceaux)
    return f"{propre}_{doc['id']}.pdf"         # l'identifiant évite toute collision


def ranger(b, doc_id: int, source: Path | None = None) -> None:
    """Place le PDF sous catégorie/année/ avec un nom parlant."""
    d = b.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    actuel = chemins.DOCUMENTS / d["pdf"] if d["pdf"] else None
    # La catégorie sert de nom de dossier : elle vient toujours de la liste de l'utilisateur.
    connue = b.execute("SELECT nom FROM categories WHERE nom=?", (d["categorie"],)).fetchone()
    categorie = connue["nom"] if connue else "Autre"
    relatif = Path(categorie) / (d["date_doc"] or "sans-date")[:4 if d["date_doc"] else None] / _nom(d)
    cible = chemins.DOCUMENTS / relatif
    cible.parent.mkdir(parents=True, exist_ok=True)
    if source:
        source.replace(cible)
        if actuel and actuel != cible:
            actuel.unlink(missing_ok=True)
    elif actuel and actuel != cible:
        actuel.replace(cible)
    if actuel and actuel.parent != cible.parent:
        for dossier in (actuel.parent, actuel.parent.parent):
            try:
                dossier.rmdir()                # seulement s'il est vide
            except OSError:
                break
    b.execute("UPDATE documents SET pdf=? WHERE id=?", (str(relatif), doc_id))
    base.indexer(b, doc_id)


def numeriser(photos: list, sortie: Path) -> list[dict]:
    if not chemins.SCAN.exists():
        raise RuntimeError("bin/zp-scan manque : lancer ./construire.sh")
    r = subprocess.run([str(chemins.SCAN), str(sortie), *(str(chemins.ORIGINAUX / p["fichier"]) for p in photos)],
                       capture_output=True, timeout=max(600, 120 * len(photos)))
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[-300:] or "zp-scan a échoué")
    return json.loads(r.stdout)


def lire_fiche(b, lignes: list[str]) -> dict:
    categories = base.categories(b)
    # Les règles parlent en clés ; un renommage ne doit pas les casser.
    noms = {c["cle"] or f"perso:{c['id']}": c["nom"] for c in categories}
    cles = {nom: cle for cle, nom in noms.items()}
    appris = {r["cle"]: (r["nom"], cles.get(r["categorie"], "Autre")) for r in b.execute("SELECT * FROM emetteurs")}
    famille = {m["nom"]: m["id"] for m in base.membres(b)}
    fiche = extraction.analyser(lignes, appris, list(famille))
    fiche["membre_id"] = famille.get(fiche.pop("membre"))
    fiche["categorie"] = noms.get(fiche["categorie"], "Autre")
    # Les mots-clés choisis par l'utilisateur passent avant les règles.
    texte = " ".join(extraction.simplifier("\n".join(lignes)).split())
    for c in categories:
        mots = [" ".join(extraction.simplifier(m).split()) for m in c["mots"].split(",")]
        if any(m and re.search(rf"(?<!\w){re.escape(m)}(?!\w)", texte) for m in mots):
            fiche["categorie"] = c["nom"]
            break
    if fiche["type"] != "Ordonnance":
        fiche["a_verifier"] = int(not (fiche["emetteur"] and fiche["date_doc"] and fiche["type"] != "Autre"
                                       and fiche["categorie"] != "Autre"))
    return fiche


PROPOSABLES = ("type", "categorie", "membre_id", "date_doc", "emetteur", "montant", "reference")


def _proposer(b, d) -> tuple[dict, dict]:
    """Ce que les règles changeraient à un document : {champ: (nouveau, coché d'avance)}."""
    fiche = lire_fiche(b, (d["texte"] or "").split("\n"))
    proteges = set(d["corriges"].split(","))
    paie = fiche["type"] == "Bulletin de paie"
    sortie = {}
    for c in PROPOSABLES:
        ancien, nouveau = d[c], fiche[c]
        if ancien == nouveau or c in proteges:
            continue
        if nouveau is None:
            # Ne rien trouver n'est pas une raison d'effacer, sauf une adresse prise pour un médecin.
            if not (c == "emetteur" and fiche["type"] == "Ordonnance" and extraction.ADRESSE.search(extraction.simplifier(ancien))):
                continue
        elif nouveau == "Autre":
            continue
        # Fiche déjà validée : on ne coche que ce qui comble un vide ou corrige une paie.
        coche = d["a_verifier"] or ancien in (None, "", "Autre") or (paie and c in ("date_doc", "categorie"))
        sortie[c] = (nouveau, bool(coche))
    return sortie, fiche


def propositions(b, doc_id: int | None = None) -> list[tuple]:
    """Rien n'est écrit : [(document, {champ: (nouveau, coché)})]."""
    docs = b.execute("SELECT * FROM documents WHERE ?1 IS NULL OR id=?1 ORDER BY id", (doc_id,)).fetchall()
    return [(d, p) for d in docs if (p := _proposer(b, d)[0])]


def appliquer(b, choix: dict[int, set[str]]) -> int:
    """Applique les champs retenus, document par document."""
    faits = 0
    for doc_id, champs in choix.items():
        d = b.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        if not d:
            continue
        possibles, fiche = _proposer(b, d)
        retenus = [c for c in PROPOSABLES if c in champs and c in possibles]
        if not retenus:
            continue
        a_verifier = d["a_verifier"] and (fiche["a_verifier"] or len(retenus) < len(possibles))
        b.execute(f"UPDATE documents SET {','.join(c + '=?' for c in retenus)}, a_verifier=? WHERE id=?",
                  (*(possibles[c][0] for c in retenus), int(bool(a_verifier)), doc_id))
        ranger(b, doc_id)
        b.commit()
        faits += 1
    return faits


def construire(b, photos: list, doc_id: int | None = None) -> int:
    """Fabrique le PDF et la fiche. Avec doc_id, refait ce document en gardant ses corrections."""
    descripteur, nom = tempfile.mkstemp(suffix=".pdf", dir=chemins.RACINE)
    os.close(descripteur)
    temporaire = Path(nom)
    try:
        pages = numeriser(photos, temporaire)
        lignes = [r for p in pages for r in extraction.rangees(p["lignes"])]
        fiche = lire_fiche(b, lignes)
        # Reste « à vérifier » : analyser() l'a marqué ainsi faute d'émetteur connu.
        if fiche["type"] != "Ordonnance":
            fiche["emetteur"] = fiche["emetteur"] or extraction.suggerer_emetteur(pages[0]["lignes"])
        texte = "\n".join(lignes)
        if doc_id is None:
            doc_id = b.execute(f"INSERT INTO documents({','.join(CHAMPS)}, texte) VALUES({','.join('?' * len(CHAMPS))}, ?)",
                               (*(fiche[c] for c in CHAMPS), texte)).lastrowid
        else:
            ancien = b.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            if ancien["a_verifier"]:
                b.execute(f"UPDATE documents SET {','.join(c + '=?' for c in CHAMPS)} WHERE id=?",
                          (*(fiche[c] for c in CHAMPS), doc_id))
            b.execute("UPDATE documents SET texte=? WHERE id=?", (texte, doc_id))
        b.execute("UPDATE documents SET pages=? WHERE id=?", (len(pages), doc_id))
        for n, p in enumerate(photos, 1):
            b.execute("UPDATE photos SET statut='classee', erreur=NULL, doc_id=?, page=? WHERE id=?", (doc_id, n, p["id"]))
        ranger(b, doc_id, temporaire)
        b.commit()
        return doc_id
    except BaseException:
        b.rollback()
        raise
    finally:
        temporaire.unlink(missing_ok=True)


def photos_du(b, doc_id: int) -> list:
    return b.execute("SELECT * FROM photos WHERE doc_id=? ORDER BY page", (doc_id,)).fetchall()


def _suite_de(b, photo, doc_id: int) -> int | None:
    """« Page 2/3 » photographiée juste après « Page 1/3 » du même émetteur : même document."""
    d = b.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    n = extraction.numero_page(d["texte"] or "")
    if not n or n[0] < 2:
        return None
    for c in b.execute("SELECT d.*, max(p.prise_le) fin, coalesce(d.pages, count(*)) nb FROM documents d JOIN photos p ON p.doc_id=d.id "
                       "WHERE d.id<>? GROUP BY d.id HAVING abs(?-fin)<? ORDER BY fin DESC",
                       (doc_id, photo["prise_le"], ECART_PAGES_MS)).fetchall():
        premiere = extraction.numero_page(c["texte"] or "")
        memes = not (c["emetteur"] and d["emetteur"]) or c["emetteur"] == d["emetteur"]
        if premiere == (1, n[1]) and c["nb"] == n[0] - 1 and memes:
            return c["id"]
    return None


def fusionner(b, ids: list[int]) -> int:
    garde, *autres = ids
    photos = [p for i in ids for p in photos_du(b, i)]
    construire(b, photos, garde)
    tags = {t["id"] for liste in base.tags_des(b, ids).values() for t in liste}
    base.definir_tags(b, garde, tags)          # le document réuni garde les tags de chacun
    for i in autres:
        _effacer(b, i)
    b.commit()
    return garde


def separer(b, doc_id: int) -> None:
    premiere, *reste = photos_du(b, doc_id)
    tags = {t["id"] for t in base.tags_des(b, [doc_id]).get(doc_id, [])}
    for p in reste:
        base.definir_tags(b, construire(b, [p]), tags)
    construire(b, [premiere], doc_id)


def _effacer(b, doc_id: int) -> None:
    d = b.execute("SELECT pdf FROM documents WHERE id=?", (doc_id,)).fetchone()
    b.execute("DELETE FROM recherche WHERE rowid=?", (doc_id,))
    b.execute("DELETE FROM documents_tags WHERE doc_id=?", (doc_id,))   # SQLite réutilise les numéros
    b.execute("DELETE FROM documents WHERE id=?", (doc_id,))
    if d and d["pdf"]:
        (chemins.DOCUMENTS / d["pdf"]).unlink(missing_ok=True)


def supprimer(b, ids: list[int]) -> int:
    """Définitif : la fiche, le PDF et le fichier d'origine. Le même papier pourra être renvoyé."""
    fichiers, faits = [], 0
    for i in dict.fromkeys(ids):
        d = b.execute("SELECT pdf FROM documents WHERE id=?", (i,)).fetchone()
        if not d:
            continue
        for p in photos_du(b, i):
            fichiers.append(chemins.ORIGINAUX / p["fichier"])
            b.execute("DELETE FROM photos WHERE sha=?", (p["sha"],))     # avec ses envois en double
        if d["pdf"]:
            fichiers.append(chemins.DOCUMENTS / d["pdf"])
        b.execute("DELETE FROM recherche WHERE rowid=?", (i,))
        b.execute("DELETE FROM documents_tags WHERE doc_id=?", (i,))
        b.execute("DELETE FROM documents WHERE id=?", (i,))
        faits += 1
    b.commit()                                 # la base d'abord : jamais de fiche sans fichier
    for f in fichiers:
        f.unlink(missing_ok=True)
    partage.purger({f.name for f in fichiers})
    return faits


def corriger(b, doc_id: int, valeurs: dict) -> None:
    d = b.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    a_la_main = set(filter(None, d["corriges"].split(","))) | {c for c in PROPOSABLES if d[c] != valeurs[c]}
    b.execute("UPDATE documents SET corriges=? WHERE id=?", (",".join(sorted(a_la_main)), doc_id))
    b.execute("UPDATE documents SET type=?, emetteur=?, categorie=?, date_doc=?, montant=?, reference=?, membre_id=?, notes=?, a_verifier=0 "
              "WHERE id=?", (*(valeurs[c] for c in ("type", "emetteur", "categorie", "date_doc", "montant", "reference", "membre_id", "notes")), doc_id))
    texte = b.execute("SELECT texte FROM documents WHERE id=?", (doc_id,)).fetchone()["texte"] or ""
    if valeurs["emetteur"] and valeurs["type"] != "Ordonnance":   # un cabinet a plusieurs médecins
        categorie = valeurs["categorie"]
        if valeurs["type"] == "Bulletin de paie":
            # Une attestation du même employeur n'est pas une paie.
            t = b.execute("SELECT nom FROM categories WHERE cle='Travail'").fetchone()
            categorie = t["nom"] if t else categorie
        # Le premier identifiant suffit : les suivants sont souvent ceux d'un tiers (banque, médiateur).
        for cle in extraction.empreintes(texte)[:1]:
            b.execute("INSERT OR REPLACE INTO emetteurs VALUES(?,?,?)", (cle, valeurs["emetteur"], categorie))
    ranger(b, doc_id)
    b.commit()


def _reclasser(b, ancien: str, nouveau: str) -> None:
    docs = b.execute("SELECT id FROM documents WHERE categorie=?", (ancien,)).fetchall()
    b.execute("UPDATE documents SET categorie=? WHERE categorie=?", (nouveau, ancien))
    b.execute("UPDATE emetteurs SET categorie=? WHERE categorie=?", (nouveau, ancien))
    b.commit()
    for d in docs:
        ranger(b, d["id"])
        b.commit()                             # fichier déplacé et base restent d'accord


def ecrire_categorie(b, nom: str, mots: str, categorie_id: int | None = None) -> None:
    """Ajoute une catégorie, ou modifie celle qui est donnée."""
    nom = unicodedata.normalize("NFC", " ".join(nom.split()))
    # Le nom devient un dossier.
    if not re.fullmatch(r"\w[\w '’&,()+-]{0,39}", nom):
        raise ValueError("Nom de catégorie invalide : lettres, chiffres, espaces et tirets seulement.")
    mots = ", ".join(m for m in (" ".join(x.split()) for x in mots[:500].split(",")) if len(m) >= 3)
    try:
        if categorie_id is None:
            b.execute("INSERT INTO categories(nom, mots) VALUES(?,?)", (nom, mots))
            b.commit()
            return
        c = b.execute("SELECT * FROM categories WHERE id=?", (categorie_id,)).fetchone()
        if not c or c["cle"] == "Autre":
            raise ValueError("Cette catégorie ne se modifie pas.")
        b.execute("UPDATE categories SET nom=?, mots=? WHERE id=?", (nom, mots, categorie_id))
    except sqlite3.IntegrityError as e:
        b.rollback()
        raise ValueError(f"« {nom} » existe déjà.") from e
    if nom != c["nom"]:
        _reclasser(b, c["nom"], nom)
    b.commit()


def retirer_categorie(b, categorie_id: int) -> None:
    """Ses documents ne sont pas supprimés : ils passent dans « Autre »."""
    c = b.execute("SELECT * FROM categories WHERE id=?", (categorie_id,)).fetchone()
    if not c or c["cle"] == "Autre":
        raise ValueError("Cette catégorie ne se retire pas.")
    b.execute("DELETE FROM categories WHERE id=?", (categorie_id,))
    _reclasser(b, c["nom"], "Autre")


def synchroniser(dire=print) -> dict:
    with verrou():
        b = base.ouvrir()
        bilan = {"nouvelles": 0, "classees": 0, "echecs": 0}
        n, e = recevoir_depot(b, dire)
        bilan["nouvelles"] += n; bilan["echecs"] += e
        classees, echecs = traiter_attente(b, dire)
        bilan["classees"] += classees; bilan["echecs"] += echecs
        return bilan


def traiter_attente(b, dire=print) -> tuple[int, int]:
    """Classe tout ce qui est reçu. À appeler sous verrou."""
    # Un envoi interrompu (réseau coupé) ne doit pas bloquer ses pages pour toujours.
    b.execute("UPDATE photos SET statut='recue' WHERE statut='lot' AND prise_le<?", (int(time.time() * 1000) - LOT_ABANDONNE_MS,))
    b.commit()
    groupes: dict[str, list] = {}
    for p in b.execute("SELECT * FROM photos WHERE statut='recue' AND essais<? ORDER BY prise_le, id", (ESSAIS_MAX,)):
        groupes.setdefault(p["lot"] or p["id"], []).append(p)
    classees = echecs = 0
    for photos in groupes.values():
        try:
            doc = construire(b, photos)
            classees += len(photos)
            # Un envoi groupé dit déjà ce qui va ensemble : pas de devinette.
            if not photos[0]["lot"] and (parent := _suite_de(b, photos[0], doc)):
                doc = fusionner(b, [parent, doc])
            dire("  " + b.execute("SELECT pdf FROM documents WHERE id=?", (doc,)).fetchone()["pdf"])
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as err:
            echecs += len(photos)
            b.executemany("UPDATE photos SET essais=essais+1, erreur=? WHERE id=?", [(str(err), p["id"]) for p in photos])
            b.commit()
            dire(f"  échec : {err}")
    return classees, echecs


def recevoir_envoi(b, lot: str, rang: int, contenu: bytes) -> bool:
    """Une page envoyée depuis la page web."""
    return recevoir(b, "web:" + hashlib.sha256(contenu).hexdigest(), contenu, int(time.time() * 1000) + rang, lot)


def deja_classe(b, contenu: bytes) -> int | None:
    """Le document déjà fait à partir de ce fichier."""
    r = b.execute("SELECT doc_id FROM photos WHERE sha=? AND doc_id IS NOT NULL", (hashlib.sha256(contenu).hexdigest(),)).fetchone()
    return r["doc_id"] if r else None


def terminer_envoi(b, lot: str) -> tuple[int | None, str | None]:
    """Toutes les pages sont là : fabrique le document et rend son numéro, ou l'erreur."""
    b.execute("UPDATE photos SET statut='recue' WHERE lot=? AND statut='lot'", (lot,))
    b.commit()
    with verrou(attente_s=90):
        traiter_attente(b, lambda _: None)
    r = b.execute("SELECT doc_id, erreur FROM photos WHERE lot=? ORDER BY doc_id IS NULL", (lot,)).fetchone()
    return (r["doc_id"], r["erreur"]) if r else (None, None)

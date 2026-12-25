"""La base SQLite et la recherche plein texte."""
import re
import sqlite3
import unicodedata

from . import chemins, extraction

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, type TEXT, emetteur TEXT, categorie TEXT, date_doc TEXT, montant REAL,
  reference TEXT, membre_id INTEGER REFERENCES membres(id), notes TEXT DEFAULT '', texte TEXT, pdf TEXT, a_verifier INTEGER DEFAULT 1,
  ajoute_le TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS photos(
  id TEXT PRIMARY KEY, sha TEXT, fichier TEXT, prise_le INTEGER, statut TEXT DEFAULT 'recue',
  erreur TEXT, essais INTEGER DEFAULT 0, doc_id INTEGER REFERENCES documents(id), page INTEGER,
  lot TEXT);             -- photos envoyées ensemble : un seul document
CREATE INDEX IF NOT EXISTS photos_sha ON photos(sha);
-- membre_id vide : le document est à tout le foyer.
CREATE TABLE IF NOT EXISTS membres(id INTEGER PRIMARY KEY, nom TEXT NOT NULL UNIQUE COLLATE NOCASE);
-- cle : nom d'origine, sous lequel les règles d'extraction désignent la catégorie.
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, nom TEXT NOT NULL UNIQUE COLLATE NOCASE, cle TEXT UNIQUE, mots TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS emetteurs(cle TEXT PRIMARY KEY, nom TEXT, categorie TEXT);
-- cle : le nom sans accents ni majuscules, pour ne pas créer « Impots » à côté de « Impôts ».
CREATE TABLE IF NOT EXISTS tags(id INTEGER PRIMARY KEY, nom TEXT NOT NULL, cle TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS documents_tags(
  doc_id INTEGER NOT NULL REFERENCES documents(id), tag_id INTEGER NOT NULL REFERENCES tags(id), PRIMARY KEY(doc_id, tag_id));
CREATE INDEX IF NOT EXISTS documents_tags_tag ON documents_tags(tag_id);
CREATE VIRTUAL TABLE IF NOT EXISTS recherche USING fts5(
  contenu, tokenize="unicode61 remove_diacritics 2");
"""


def ouvrir() -> sqlite3.Connection:
    chemins.preparer()
    b = sqlite3.connect(chemins.BASE, timeout=30)
    b.row_factory = sqlite3.Row
    b.executescript(SCHEMA)
    if "membre_id" not in {c["name"] for c in b.execute("PRAGMA table_info(documents)")}:
        b.execute("ALTER TABLE documents ADD COLUMN membre_id INTEGER REFERENCES membres(id)")
    if "pages" not in {c["name"] for c in b.execute("PRAGMA table_info(documents)")}:
        b.execute("ALTER TABLE documents ADD COLUMN pages INTEGER")   # un PDF reçu en compte plusieurs
    if "corriges" not in {c["name"] for c in b.execute("PRAGMA table_info(documents)")}:
        # Champs changés à la main : la détection n'y touche plus.
        b.execute("ALTER TABLE documents ADD COLUMN corriges TEXT NOT NULL DEFAULT ''")
    if not b.execute("SELECT 1 FROM categories").fetchone():
        # Une seule fois : « Autre » ne se retire pas, la table n'est donc plus jamais vide.
        b.executemany("INSERT OR IGNORE INTO categories(nom, cle) VALUES(?,?)", [(c, c) for c in extraction.CATEGORIES])
        b.commit()
    return b


def categories(b) -> list[sqlite3.Row]:
    lignes = b.execute("SELECT c.*, (SELECT count(*) FROM documents d WHERE d.categorie=c.nom) nb FROM categories c").fetchall()
    return sorted(lignes, key=lambda c: (c["cle"] == "Autre", extraction.simplifier(c["nom"])))


def indexer(b, doc_id: int) -> None:
    d = b.execute("SELECT d.*, m.nom membre FROM documents d LEFT JOIN membres m ON m.id=d.membre_id WHERE d.id=?", (doc_id,)).fetchone()
    b.execute("DELETE FROM recherche WHERE rowid=?", (doc_id,))
    if d:
        contenu = "\n".join(str(d[c] or "") for c in ("emetteur", "type", "categorie", "reference", "membre", "notes", "date_doc", "texte"))
        contenu += "\n" + "\n".join(t["nom"] for t in tags_des(b, [doc_id]).get(doc_id, []))
        b.execute("INSERT INTO recherche(rowid, contenu) VALUES(?,?)", (doc_id, contenu))


def membres(b) -> list[sqlite3.Row]:
    return b.execute("SELECT m.id, m.nom, count(d.id) nb FROM membres m LEFT JOIN documents d ON d.membre_id=m.id "
                     "GROUP BY m.id ORDER BY m.nom").fetchall()


def nommer_membre(b, nom: str, membre_id: int | None = None) -> None:
    """Ajoute un membre, ou renomme celui qui est donné."""
    nom = " ".join(nom.split())
    if not re.search(r"[^\W\d_]", nom) or len(nom) > 40:
        raise ValueError("Prénom invalide.")
    try:
        if membre_id is None:
            b.execute("INSERT INTO membres(nom) VALUES(?)", (nom,))
        else:
            b.execute("UPDATE membres SET nom=? WHERE id=?", (nom, membre_id))
            for d in b.execute("SELECT id FROM documents WHERE membre_id=?", (membre_id,)).fetchall():
                indexer(b, d["id"])
    except sqlite3.IntegrityError as e:
        b.rollback()
        raise ValueError(f"{nom} existe déjà.") from e
    b.commit()


def retirer_membre(b, membre_id: int) -> None:
    """Ses documents ne sont pas supprimés : ils reviennent au foyer."""
    docs = b.execute("SELECT id FROM documents WHERE membre_id=?", (membre_id,)).fetchall()
    b.execute("UPDATE documents SET membre_id=NULL WHERE membre_id=?", (membre_id,))
    b.execute("DELETE FROM membres WHERE id=?", (membre_id,))
    for d in docs:
        indexer(b, d["id"])
    b.commit()


def tags(b) -> list[sqlite3.Row]:
    """Les plus utilisés d'abord."""
    return b.execute("SELECT t.*, count(l.doc_id) nb FROM tags t LEFT JOIN documents_tags l ON l.tag_id=t.id "
                     "GROUP BY t.id ORDER BY nb DESC, t.cle").fetchall()


def tags_des(b, ids: list[int]) -> dict[int, list[sqlite3.Row]]:
    sortie: dict[int, list] = {}
    for r in b.execute("SELECT l.doc_id, t.id, t.nom FROM documents_tags l JOIN tags t ON t.id=l.tag_id "
                       f"WHERE l.doc_id IN ({','.join('?' * len(ids))}) ORDER BY t.cle", ids):
        sortie.setdefault(r["doc_id"], []).append(r)
    return sortie


def _nom_tag(nom: str) -> tuple[str, str]:
    nom = unicodedata.normalize("NFC", " ".join(nom.split())).lstrip("# ")
    if not re.search(r"\w", nom) or len(nom) > 40 or "," in nom:
        raise ValueError("Nom de tag invalide : 40 caractères au plus, sans virgule.")
    return nom, extraction.simplifier(nom)


def creer_tag(b, nom: str) -> int:
    """Rend le tag de ce nom, en le créant au besoin. Sans valider la transaction."""
    nom, cle = _nom_tag(nom)
    b.execute("INSERT OR IGNORE INTO tags(nom, cle) VALUES(?,?)", (nom, cle))
    return b.execute("SELECT id FROM tags WHERE cle=?", (cle,)).fetchone()["id"]


def renommer_tag(b, tag_id: int, nom: str) -> None:
    nom, cle = _nom_tag(nom)
    try:
        b.execute("UPDATE tags SET nom=?, cle=? WHERE id=?", (nom, cle, tag_id))
    except sqlite3.IntegrityError as e:
        b.rollback()
        raise ValueError(f"Le tag « {nom} » existe déjà.") from e
    for d in b.execute("SELECT doc_id FROM documents_tags WHERE tag_id=?", (tag_id,)).fetchall():
        indexer(b, d["doc_id"])
    b.commit()


def retirer_tag(b, tag_id: int) -> None:
    """Les documents restent, ils perdent seulement ce tag."""
    docs = b.execute("SELECT doc_id FROM documents_tags WHERE tag_id=?", (tag_id,)).fetchall()
    b.execute("DELETE FROM documents_tags WHERE tag_id=?", (tag_id,))
    b.execute("DELETE FROM tags WHERE id=?", (tag_id,))
    for d in docs:
        indexer(b, d["doc_id"])
    b.commit()


def taguer(b, ids: list[int], tag_id: int, mettre: bool = True) -> None:
    """Met ou enlève un tag sur plusieurs documents d'un coup."""
    for i in ids:
        if mettre:
            b.execute("INSERT OR IGNORE INTO documents_tags SELECT d.id, t.id FROM documents d, tags t WHERE d.id=? AND t.id=?", (i, tag_id))
        else:
            b.execute("DELETE FROM documents_tags WHERE doc_id=? AND tag_id=?", (i, tag_id))
        indexer(b, i)
    b.commit()


def definir_tags(b, doc_id: int, tag_ids: set[int]) -> None:
    """Remplace les tags d'un document."""
    b.execute("DELETE FROM documents_tags WHERE doc_id=?", (doc_id,))
    b.executemany("INSERT INTO documents_tags SELECT ?, id FROM tags WHERE id=?", [(doc_id, t) for t in tag_ids])
    indexer(b, doc_id)
    b.commit()


def chercher(b, texte="", categorie="", annee="", a_verifier=False, membre="", limite=1000, tags=(), sans_tag=False, ids=None) -> list[sqlite3.Row]:
    ou, valeurs = [], []
    mots = re.findall(r"\w+", texte)
    source = "documents d"
    if mots:
        source = "recherche r JOIN documents d ON d.id = r.rowid"
        ou.append("r.contenu MATCH ?")
        valeurs.append(" ".join(f'"{m}"*' for m in mots))
    if categorie:
        ou.append("d.categorie = ?"); valeurs.append(categorie)
    if annee:
        ou.append("substr(d.date_doc,1,4) = ?"); valeurs.append(annee)
    if membre == "foyer":
        ou.append("d.membre_id IS NULL")
    elif membre.isdigit():
        ou.append("d.membre_id = ?"); valeurs.append(int(membre))
    for t in tags:                             # plusieurs tags : les documents qui les ont tous
        ou.append("EXISTS(SELECT 1 FROM documents_tags l WHERE l.doc_id=d.id AND l.tag_id=?)"); valeurs.append(t)
    if sans_tag:
        ou.append("NOT EXISTS(SELECT 1 FROM documents_tags l WHERE l.doc_id=d.id)")
    if ids is not None:
        ou.append(f"d.id IN ({','.join('?' * len(ids))})"); valeurs.extend(ids)
    if a_verifier:
        ou.append("d.a_verifier = 1")
    filtre = " WHERE " + " AND ".join(ou) if ou else ""
    return b.execute(f"SELECT d.*, m.nom membre FROM {source} LEFT JOIN membres m ON m.id=d.membre_id{filtre} ORDER BY d.date_doc IS NULL, d.date_doc DESC, d.id DESC LIMIT ?",
                     (*valeurs, limite)).fetchall()

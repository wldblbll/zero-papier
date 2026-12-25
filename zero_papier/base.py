"""La base SQLite et la recherche plein texte."""
import re
import sqlite3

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


def chercher(b, texte="", categorie="", annee="", a_verifier=False, membre="", limite=200) -> list[sqlite3.Row]:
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
    if a_verifier:
        ou.append("d.a_verifier = 1")
    filtre = " WHERE " + " AND ".join(ou) if ou else ""
    return b.execute(f"SELECT d.*, m.nom membre FROM {source} LEFT JOIN membres m ON m.id=d.membre_id{filtre} ORDER BY d.date_doc IS NULL, d.date_doc DESC, d.id DESC LIMIT ?",
                     (*valeurs, limite)).fetchall()

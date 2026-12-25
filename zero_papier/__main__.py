import argparse
import getpass
import subprocess
import sys

from . import acces, base, chemins, traitement, web


def main() -> int:
    p = argparse.ArgumentParser(prog="zp", description="Photos de documents -> archive cherchable, en local.")
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("motdepasse", help="choisir le mot de passe de la page web")
    s.add_parser("sync", help="classer les photos déposées dans depot/")
    c = s.add_parser("chercher", help="chercher dans les documents")
    c.add_argument("mots", nargs="+")
    o = s.add_parser("ouvrir", help="ouvrir le PDF d'un document")
    o.add_argument("id", type=int)
    s.add_parser("web", help="page de recherche et de correction").add_argument("--port", type=int, default=web.PORT)
    s.add_parser("etat", help="ce qui est classé, à vérifier, en échec")
    a = p.parse_args()
    chemins.preparer()

    if a.cmd == "motdepasse":
        mot = getpass.getpass(f"Mot de passe ({acces.LONGUEUR_MIN} caractères au moins) : ")
        if mot != getpass.getpass("Encore une fois : "):
            print("Les deux saisies diffèrent.", file=sys.stderr)
            return 1
        acces.definir(mot)
        print("Enregistré. Les appareils déjà connectés devront le saisir à nouveau.")
    elif a.cmd == "sync":
        r = traitement.synchroniser()
        print(f"{r['nouvelles']} nouvelle(s) photo(s), {r['classees']} classée(s), {r['echecs']} échec(s)")
        return int(bool(r["echecs"]))
    elif a.cmd == "chercher":
        for d in base.chercher(base.ouvrir(), " ".join(a.mots)):
            print(f"{d['id']:>5}  {d['date_doc'] or '—':10}  {d['emetteur'] or '?':22}  {d['type']:16}  {web.euros(d['montant'])}")
    elif a.cmd == "ouvrir":
        d = base.ouvrir().execute("SELECT pdf FROM documents WHERE id=?", (a.id,)).fetchone()
        if not d:
            print("Document inconnu.", file=sys.stderr)
            return 1
        subprocess.run(["open", str(chemins.DOCUMENTS / d["pdf"])], check=True)
    elif a.cmd == "web":
        web.servir(a.port)
    elif a.cmd == "etat":
        b = base.ouvrir()
        un = lambda sql: b.execute(sql).fetchone()[0]
        print(f"Documents : {un('SELECT count(*) FROM documents')}, dont {un('SELECT count(*) FROM documents WHERE a_verifier=1')} à vérifier")
        for r in b.execute("SELECT fichier, essais, erreur FROM photos WHERE statut='recue'"):
            print(f"En attente : {r['fichier']} ({r['essais']} essai(s)) {r['erreur'] or ''}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (traitement.DejaEnCours, ValueError, OSError) as err:
        print(err, file=sys.stderr)
        sys.exit(1)

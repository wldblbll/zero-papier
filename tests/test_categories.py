import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zero_papier import base, chemins, traitement as t


class Categories(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.r = Path(d.name)
        for nom, v in (("RACINE", self.r), ("ORIGINAUX", self.r / "o"), ("DOCUMENTS", self.r / "d"), ("DEPOT", self.r / "x"), ("BASE", self.r / "b")):
            p = mock.patch.object(chemins, nom, v)
            p.start()
            self.addCleanup(p.stop)
        self.b = base.ouvrir()
        self.addCleanup(self.b.close)

    def document(self, categorie):
        source = self.r / "s.pdf"
        source.write_text("pdf")
        i = self.b.execute("INSERT INTO documents(type, categorie, texte) VALUES('Facture', ?, '')", (categorie,)).lastrowid
        t.ranger(self.b, i, source)
        self.b.commit()
        return i

    def lire(self, i):
        d = self.b.execute("SELECT * FROM documents WHERE id=?", (i,)).fetchone()
        self.assertTrue((chemins.DOCUMENTS / d["pdf"]).is_file())
        return d["categorie"], d["pdf"].split("/")[0]

    def numero(self, nom):
        return next(c["id"] for c in base.categories(self.b) if c["nom"] == nom)

    def test_renommer_garde_les_regles(self):
        i = self.document("Achats")
        t.ecrire_categorie(self.b, "Courses", "", self.numero("Achats"))
        self.assertEqual(self.lire(i), ("Courses", "Courses"))
        self.assertFalse((chemins.DOCUMENTS / "Achats").exists())
        self.assertEqual(t.lire_fiche(self.b, ["IKEA", "Facture du 02/02/2024"])["categorie"], "Courses")

    def test_retirer(self):
        i = self.document("Achats")
        t.retirer_categorie(self.b, self.numero("Achats"))
        self.assertEqual(self.lire(i), ("Autre", "Autre"))
        self.assertEqual(t.lire_fiche(self.b, ["IKEA", "Facture du 02/02/2024"])["categorie"], "Autre")
        self.b.close()
        self.b = base.ouvrir()
        self.assertNotIn("Achats", [c["nom"] for c in base.categories(self.b)])   # ne revient pas
        with self.assertRaises(ValueError):
            t.retirer_categorie(self.b, self.numero("Autre"))

    def test_mots_cles(self):
        t.ecrire_categorie(self.b, "Judo", "club de judo, dojo")
        self.assertEqual(t.lire_fiche(self.b, ["IKEA", "Club de  Judo"])["categorie"], "Judo")
        self.assertEqual(t.lire_fiche(self.b, ["IKEA", "dojos"])["categorie"], "Achats")

    def test_noms_refuses(self):
        for nom in ("", "../x", "a/b", ".cache", "achats"):
            with self.assertRaises(ValueError):
                t.ecrire_categorie(self.b, nom, "")

    def test_detection_respecte_les_corrections(self):
        i = self.document("Autre")
        texte = "BULLETIN DE PAIE\nDu 01/03/2026 au 31/03/2026\nDate d'entrée : 02/09/2019\nPaul Exemple"
        base.nommer_membre(self.b, "Paul")
        self.b.execute("UPDATE documents SET texte=?, date_doc='2019-09-02', emetteur='Clinique', a_verifier=0 WHERE id=?", (texte, i))
        self.b.commit()
        (_, p), = t.propositions(self.b)
        self.assertEqual((p["date_doc"], p["type"][1], p["membre_id"][1]), (("2026-03-31", True), False, True))
        self.assertNotIn("emetteur", p)                      # rien trouvé : on n'efface pas
        d = dict(self.b.execute("SELECT * FROM documents WHERE id=?", (i,)).fetchone())
        t.corriger(self.b, i, {**d, "date_doc": "2026-04-05"})
        (_, p), = t.propositions(self.b)
        self.assertNotIn("date_doc", p)                      # corrigé à la main
        self.assertEqual(t.appliquer(self.b, {i: {"type", "date_doc", "texte"}}), 1)
        d = self.b.execute("SELECT * FROM documents WHERE id=?", (i,)).fetchone()
        self.assertEqual((d["type"], d["date_doc"], d["categorie"]), ("Bulletin de paie", "2026-04-05", "Autre"))

    @unittest.skipUnless(chemins.SCAN.exists(), "bin/zp-scan non compilé")
    def test_pdf_abime_refuse(self):
        with self.assertRaisesRegex(ValueError, "^PDF illisible ou abîmé.$"):
            t.recevoir(self.b, "x", b"%PDF-1.4 casse", 0)
        self.assertEqual(list(chemins.ORIGINAUX.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "Format inconnu"):
            t.recevoir(self.b, "y", b"bonjour", 0)

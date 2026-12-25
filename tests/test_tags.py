import unittest

import test_categories
from zero_papier import base, chemins, traitement as t, web


class Tags(unittest.TestCase):
    setUp, document = test_categories.Categories.setUp, test_categories.Categories.document

    def noms(self, i):
        return [x["nom"] for x in base.tags_des(self.b, [i]).get(i, [])]

    def ids(self, **q):
        return {d["id"] for d in base.chercher(self.b, **q)}

    def test_plusieurs_tags_par_document(self):
        x, y, z = (self.document("Achats") for _ in range(3))
        impots, maison = base.creer_tag(self.b, "Impôts"), base.creer_tag(self.b, "Maison")
        base.taguer(self.b, [x, y], impots)
        base.taguer(self.b, [y, 999], maison)                # un document disparu est ignoré
        self.assertEqual(self.noms(y), ["Impôts", "Maison"])
        self.assertEqual(self.ids(tags=[impots]), {x, y})
        self.assertEqual(self.ids(tags=[impots, maison]), {y})
        self.assertEqual(self.ids(sans_tag=True), {z})
        self.assertEqual(self.ids(texte="impots"), {x, y})   # la recherche les connaît
        base.taguer(self.b, [x, y], impots, False)
        self.assertEqual((self.noms(x), self.noms(y)), ([], ["Maison"]))

    def test_noms(self):
        i = base.creer_tag(self.b, "Impôts")
        self.assertEqual(base.creer_tag(self.b, "  #impots "), i)
        autre = base.creer_tag(self.b, "École")
        with self.assertRaisesRegex(ValueError, "existe déjà"):
            base.renommer_tag(self.b, autre, "IMPOTS")
        for nom in ("", " , ", "a,b", "x" * 41):
            with self.assertRaises(ValueError):
                base.creer_tag(self.b, nom)

    def test_renommer_et_retirer(self):
        d, tag = self.document("Achats"), base.creer_tag(self.b, "Vacances")
        base.taguer(self.b, [d], tag)
        base.renommer_tag(self.b, tag, "Voyage")
        self.assertEqual((self.ids(texte="voyage"), self.ids(texte="vacances")), ({d}, set()))
        base.retirer_tag(self.b, tag)
        self.assertEqual((self.ids(texte="voyage"), self.ids()), (set(), {d}))

    def test_numero_reutilise(self):
        d = self.document("Achats")
        base.taguer(self.b, [d], base.creer_tag(self.b, "Vacances"))
        t.supprimer(self.b, [d])
        self.assertEqual(self.document("Achats"), d)         # même numéro, autre document
        self.assertEqual(self.noms(d), [])

    def test_supprimer(self):
        d, garde = self.document("Achats"), self.document("Achats")
        original = chemins.ORIGINAUX / "x.jpg"
        original.write_text("photo")
        self.b.executemany("INSERT INTO photos(id, sha, fichier, doc_id, page, statut) VALUES(?,?,?,?,?,?)",
                           [("a", "s", "x.jpg", d, 1, "classee"), ("b", "s", None, None, None, "doublon")])
        self.assertEqual(t.supprimer(self.b, [d, d, 999]), 1)
        self.assertFalse(original.exists())
        self.assertEqual(self.ids(), {garde})
        self.assertEqual(self.b.execute("SELECT count(*) FROM photos").fetchone()[0], 0)
        self.assertEqual(len([f for f in chemins.DOCUMENTS.rglob("*.pdf")]), 1)

    def test_retour_a_la_liste(self):
        self.assertEqual(web.adresse_liste("/?tag=3&tag=5&ok=2", ok=7), "/?tag=3&tag=5&ok=7")
        for mauvais in ("//site.fr", "https://site.fr/", "/x", "/?a=1\r\nX: y", ""):
            self.assertEqual(web.adresse_liste(mauvais), "/")

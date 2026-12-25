import unittest
from unittest import mock

import test_categories
from zero_papier import base, chemins, partage, traitement as t


class Partage(unittest.TestCase):
    document = test_categories.Categories.document

    def setUp(self):
        test_categories.Categories.setUp(self)
        p = mock.patch.object(chemins, "PARTAGE", self.r / "icloud")
        p.start()
        self.addCleanup(p.stop)

    def copies(self):
        return {f.name for f in chemins.PARTAGE.iterdir()}

    def test_copie_puis_effacee(self):
        i = self.document("Achats")
        nom = partage.partager(self.b, i)
        (chemins.PARTAGE / "a-moi.pdf").write_text("x")
        self.assertEqual((partage.purger(), self.copies()), (0, {nom, "a-moi.pdf"}))
        with mock.patch.object(partage.time, "time", return_value=partage.time.time() + partage.DUREE_S + 1):
            self.assertEqual(partage.purger(), 1)
        self.assertEqual(self.copies(), {"a-moi.pdf"})       # seulement ce qu'on a copié
        self.lire = test_categories.Categories.lire.__get__(self)
        self.lire(i)                                         # l'archive n'a pas bougé

    def test_supprimer_efface_la_copie(self):
        i, j = self.document("Achats"), self.document("Achats")
        partage.partager(self.b, i)
        autre = partage.partager(self.b, j)
        t.supprimer(self.b, [i])
        self.assertEqual(self.copies(), {autre})
        with self.assertRaisesRegex(ValueError, "n'existe plus"):
            partage.partager(self.b, i)

import os
import tempfile
import unittest
from pathlib import Path

from zero_papier import acces, chemins


class Acces(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.avant, chemins.CONFIG = chemins.CONFIG, Path(self.d.name) / "config.json"
        acces._echecs.clear()

    def tearDown(self):
        chemins.CONFIG = self.avant
        self.d.cleanup()

    def test_session(self):
        self.assertFalse(acces.session_valide("9999999999.abc"))
        acces.definir("un mot assez long")
        self.assertTrue(acces.verifier("un mot assez long"))
        jeton = acces.ouvrir_session()
        self.assertTrue(acces.session_valide(jeton))
        self.assertFalse(acces.session_valide("9" + jeton))
        self.assertFalse(acces.session_valide(""))
        acces.definir("un autre mot de passe")
        self.assertFalse(acces.session_valide(jeton))

    def test_trop_d_essais(self):
        acces.definir("un mot assez long")
        for _ in range(acces.ECHECS_MAX):
            self.assertFalse(acces.verifier("faux"))
        with self.assertRaises(ValueError):
            acces.verifier("un mot assez long")

    def test_trop_court(self):
        with self.assertRaises(ValueError):
            acces.definir("court")

import unittest

from zero_papier import extraction as x


class Extraction(unittest.TestCase):
    def test_facture(self):
        f = x.analyser(["EDF", "Facture n° 10 234 567 du 12/03/2024", "Prélèvement le 28/03/2024",
                        "Total HT  70,17 €", "Total TTC  84,20 €"])
        self.assertEqual((f["type"], f["emetteur"], f["categorie"], f["date_doc"], f["montant"], f["a_verifier"]),
                         ("Facture", "EDF", "Énergie et eau", "2024-03-12", 84.20, 0))

    def test_date_naissance_ignoree(self):
        self.assertEqual(x.trouver_date(["Né le 04/05/1980", "Paris, le 3 février 2021"]), "2021-02-03")

    def test_rien_n_est_invente(self):
        f = x.analyser(["bonjour"])
        self.assertEqual((f["emetteur"], f["date_doc"], f["montant"], f["a_verifier"]), (None, None, None, 1))

    def test_montant_milliers_et_ligne_dessous(self):
        self.assertEqual(x.trouver_montant(["Net à payer", "1 234,56 €"]), 1234.56)
        self.assertEqual(x.trouver_montant(["TVA 20,00 %  12,00", "Total TTC 1.072,00 EUR"]), 1072.0)
        self.assertEqual(x.trouver_montant(["Total TTC 84,20 € dont TVA 14,03 €"]), 84.20)

    def test_rangees(self):
        bloc = lambda t, a, y: {"t": t, "x": a, "y": y, "w": .1, "h": .02}
        self.assertEqual(x.rangees([bloc("84,20", .8, .501), bloc("Total TTC", .1, .5), bloc("Merci", .1, .6)]),
                         ["Total TTC  84,20", "Merci"])

    def test_apprentissage(self):
        t = ["Plomberie Martin", "SIRET 732 829 320 00074", "Facture du 02/02/2022"]
        self.assertEqual(x.empreintes("\n".join(t)), ["siren:732829320"])
        f = x.analyser(t, {"siren:732829320": ("Plomberie Martin", "Logement")})
        self.assertEqual((f["emetteur"], f["categorie"]), ("Plomberie Martin", "Logement"))


class Ordonnance(unittest.TestCase):
    F = ["Alice", "Zoé", "Paul"]

    def lire(self, *lignes):
        f = x.analyser(list(lignes), {}, self.F)
        return f["type"], f["emetteur"], f["membre"], f["a_verifier"]

    def test_medecin_et_patient(self):
        self.assertEqual(self.lire("12 rue du Docteur Calmette  38000 Grenoble", "Dr Claire FICTIVE Médecin généraliste",
                                   "ORDONNANCE", "Le 14/11/2023", "Mme ZOE EXEMPLE, née le 04/05/2015"),
                         ("Ordonnance", "Dr Claire FICTIVE", "Zoé", 0))

    def test_sans_titre_ou_titre_seul(self):
        self.assertEqual(self.lire("Claire FICTIVE", "Médecin généraliste", "Ordonnance", "Paul Exemple")[1:3], ("Dr Claire FICTIVE", "Paul"))
        self.assertEqual(self.lire("DOCTEUR", "Jean de La Tour", "Ordonnance")[1], "Dr Jean de La Tour")

    def test_medecin_au_prenom_de_la_famille(self):
        self.assertEqual(self.lire("Docteur Alice Martin  Ordonnance", "Patient : Paul Exemple", "Dr Alice Martin")[1:3], ("Dr Alice Martin", "Paul"))
        self.assertIsNone(self.lire("Docteur Alice Martin", "Ordonnance")[2])

    def test_rien_n_est_invente(self):
        self.assertEqual(self.lire("4 avenue du Dr Roux, 75015 Paris", "Ordonnance", "Alice Exemple", "Paul Exemple"), ("Ordonnance", None, None, 1))


class Paie(unittest.TestCase):
    def test_bulletin(self):
        f = x.analyser(["Société Exemple", "BULLETIN DE PAIE", "Paiement le 28/11/2024", "Mme Zoé Exemple", "Urssaf  120,00",
                        "Net à payer avant impôt  2 100,00", "Net payé  1 950,00"], {}, ["Zoé"])
        self.assertEqual((f["type"], f["emetteur"], f["categorie"], f["montant"], f["membre"]),
                         ("Bulletin de paie", None, "Bulletins de paie", 1950.0, "Zoé"))


class Foyer(unittest.TestCase):
    def membre(self, *l):
        return x.analyser(list(l), {}, ["Paul", "Zoé"])["membre"]

    def test_membre_partout_sauf_couple(self):
        self.assertEqual(self.membre("EDF", "M. Paul Exemple", "Facture du 02/02/2024"), "Paul")
        self.assertIsNone(self.membre("EDF", "M. et Mme Paul Exemple", "Facture du 02/02/2024"))
        self.assertIsNone(self.membre("EDF", "Paul et Zoé Exemple", "Facture du 02/02/2024"))
        self.assertEqual(self.membre("École des Lilas", "Certificat", "Enfant : Zoé Exemple"), "Zoé")


class Dates(unittest.TestCase):
    def test_paie(self):
        l = ["CLINIQUE  BULLETIN DE PAIE", "Du 01/03/2026 au 31/03/2026", "Date d'entrée  : 02/09/2019", "Ancienneté : 02/09/2019",
             "du 01/03/2028 au 31/03/2028", "Congés payés (01/06/2025 - 31/05/2026)", "du 01/03/2026 au 31/03/2026"]
        self.assertEqual(x.analyser(l)["date_doc"], "2026-03-31")
        self.assertEqual(x.trouver_date_paie(["Date d'entrée 01/09/2019", "Période : février 2024"]), "2024-02-29")

    def test_naissance_jamais_retenue(self):
        self.assertEqual(x.trouver_date(["Nom et prénom de naissance", "04/05/1988", "Exemple-ville, le lundi 14 Septembre 2026"]), "2026-09-14")
        self.assertIsNone(x.trouver_date(["Mme Exemple, née le 04/05/1988"]))


class OrdonnanceSansLeMot(unittest.TestCase):
    def genre(self, *l):
        f = x.analyser(list(l), {}, ["Zoé"])
        return f["type"], f["emetteur"], f["membre"]

    def test_reconnues(self):
        self.assertEqual(self.genre("Mme Claire FICTIVE", "Sage-Femme", "Mme Zoé Exemple, née le 04/05/1988", "1 comprimé par jour, QSP 3 mois"),
                         ("Ordonnance", "Claire FICTIVE", "Zoé"))
        self.assertEqual(self.genre("Docteur Claire Fictive", "Zoé Exemple", "Doliprane")[0], "Ordonnance")
        self.assertEqual(self.genre("Docteur Claire Fictive", "Zoé Exemple", "Échographie du genou")[0], "Ordonnance")

    def test_ecartees(self):
        self.assertNotEqual(self.genre("Pharmacie Exemple", "Facture", "Dr Fictive", "Doliprane")[0], "Ordonnance")
        self.assertEqual(self.genre("Hôpital", "Compte-rendu", "Dr Fictive", "1 comprimé par jour")[0], "Compte rendu")
        self.assertNotEqual(self.genre("Docteur Claire Fictive", "Rendez-vous le 02/02/2024")[0], "Ordonnance")


if __name__ == "__main__":
    unittest.main()

"""Tirer d'un texte reconnu de quoi classer le document. Règles seules, pas de modèle.

Chaque information est soit trouvée, soit laissée vide : on ne devine pas. Un
document incomplet est marqué « à vérifier ».
"""
import re
import unicodedata
from calendar import monthrange
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

# Catégories de départ, et noms sous lesquels les règles les désignent. L'utilisateur les
# renomme, retire ou complète dans Paramètres (table `categories`).
CATEGORIES = ["Énergie et eau", "Télécom", "Impôts", "Santé", "Assurance", "Banque", "Logement",
              "Travail", "Bulletins de paie", "École et enfants", "Véhicule et transport", "Achats", "Identité", "Autre"]
TYPES = ["Facture", "Quittance", "Contrat", "Relevé", "Avis", "Attestation", "Bulletin de paie",
         "Ordonnance", "Compte rendu", "Devis", "Ticket", "Garantie", "Courrier", "Autre"]

# (motif, émetteur, catégorie) — motifs sur texte sans accent, en minuscules.
CONNUS = [
    (r"\bedf\b|electricite de france", "EDF", "Énergie et eau"),
    (r"\bengie\b", "Engie", "Énergie et eau"),
    (r"total ?energies", "TotalEnergies", "Énergie et eau"),
    (r"\bveolia\b", "Veolia", "Énergie et eau"),
    (r"\bsuez\b", "Suez", "Énergie et eau"),
    (r"\bfree mobile\b", "Free Mobile", "Télécom"),
    (r"\bfreebox\b|free\.fr", "Free", "Télécom"),
    (r"\borange\.fr|orange s\.?a", "Orange", "Télécom"),
    (r"\bsfr\b", "SFR", "Télécom"),
    (r"bouygues telecom", "Bouygues Telecom", "Télécom"),
    (r"finances publiques|impots\.gouv", "Impôts", "Impôts"),
    (r"urssaf", "Urssaf", "Travail"),
    (r"france travail|pole emploi", "France Travail", "Travail"),
    (r"assurance maladie|ameli\.fr|\bcpam\b", "Assurance Maladie", "Santé"),
    (r"\bdoctolib\b", "Doctolib", "Santé"),
    (r"allocations familiales|\bcaf\.fr", "CAF", "École et enfants"),
    (r"\bmaif\b", "MAIF", "Assurance"),
    (r"\bmacif\b", "Macif", "Assurance"),
    (r"\bmatmut\b", "Matmut", "Assurance"),
    (r"\baxa\b", "AXA", "Assurance"),
    (r"\ballianz\b", "Allianz", "Assurance"),
    (r"\bgroupama\b", "Groupama", "Assurance"),
    (r"credit agricole", "Crédit Agricole", "Banque"),
    (r"bnp paribas", "BNP Paribas", "Banque"),
    (r"societe generale", "Société Générale", "Banque"),
    (r"boursorama|boursobank", "BoursoBank", "Banque"),
    (r"la banque postale", "La Banque Postale", "Banque"),
    (r"credit mutuel", "Crédit Mutuel", "Banque"),
    (r"caisse d'epargne", "Caisse d'Épargne", "Banque"),
    (r"sncf", "SNCF", "Véhicule et transport"),
    (r"\bikea\b", "IKEA", "Achats"),
    (r"leroy merlin", "Leroy Merlin", "Achats"),
    (r"\bdarty\b", "Darty", "Achats"),
    (r"\bfnac\b", "Fnac", "Achats"),
    (r"\bboulanger\b", "Boulanger", "Achats"),
    (r"decathlon", "Decathlon", "Achats"),
    (r"\bcarrefour\b", "Carrefour", "Achats"),
    (r"\bleclerc\b", "E.Leclerc", "Achats"),
]

MOTS_CATEGORIE = {
    "Énergie et eau": r"electricite|gaz naturel|\bkwh\b|compteur|eau potable|assainissement",
    "Télécom": r"forfait mobile|\bfibre\b|abonnement internet|ligne mobile",
    "Impôts": r"impot|taxe fonciere|taxe d'habitation|avis d'imposition|numero fiscal",
    "Santé": r"ordonnance|docteur|\bdr\b|patient|medecin|pharmacie|mutuelle|hopital|clinique|remboursement de soins",
    "Assurance": r"assurance|sinistre|cotisation|police n|societaire|responsabilite civile",
    "Banque": r"releve de compte|\bvirement\b|\bpret\b|\bepargne\b|solde (?:crediteur|debiteur)",
    "Logement": r"\bloyer\b|quittance|locataire|bailleur|syndic|copropriete|charges locatives",
    "Travail": r"employeur|salarie|contrat de travail|conges payes",
    "École et enfants": r"\becole\b|scolaire|\bcreche\b|periscolaire|\beleve\b|cantine|\bcollege\b",
    "Véhicule et transport": r"immatriculation|controle technique|\bgarage\b|carte grise|vidange|\bpneus?\b|peage",
    "Achats": r"garantie|ticket|\bcaisse\b|articles?\b|livraison|bon de commande",
    "Identité": r"carte nationale d'identite|passeport|acte de naissance|livret de famille|permis de conduire",
}

MOTIFS_TYPE = [
    ("Bulletin de paie", r"(?:bulletin|fiche) de (?:paie|paye|salaire)"),
    ("Quittance", r"quittance"),
    ("Compte rendu", r"compte[- ]rendu|(?:lettre|courrier) de (?:sortie|liaison|consultation)"),
    ("Devis", r"\bdevis\b"),
    ("Relevé", r"releve (?:de compte|bancaire|d'identite|de prestations)"),
    ("Avis", r"avis d(?:'|e )(?:imposition|impot|echeance|situation|taxe)|taxe fonciere"),
    ("Attestation", r"\battestation\b|certificat"),
    ("Facture", r"\bfactures?\b"),
    ("Contrat", r"\bcontrat\b|conditions particulieres"),
    ("Garantie", r"bon de garantie|certificat de garantie"),
    ("Ticket", r"ticket|carte bancaire|\brendu\b"),
    ("Courrier", r"madame, monsieur|\bobjet ?:"),
]

MOIS = {m: i for i, m in enumerate(["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
                                    "septembre", "octobre", "novembre", "decembre"], 1)}
DATE_NUM = re.compile(r"(?<!\d)(\d{1,2}) ?[/.\-] ?(\d{1,2}) ?[/.\-] ?(\d{4}|\d{2})(?!\d)")
DATE_ISO = re.compile(r"(?<!\d)((?:19|20)\d\d)-(\d\d)-(\d\d)(?!\d)")
DATE_MOT = re.compile(r"(?<!\d)(\d{1,2})(?:er)? (" + "|".join(MOIS) + r") (\d{4})(?!\d)")
MONTANT = re.compile(r"(?<![\d,.])(\d{1,3}(?:[ .\u202f\u00a0]\d{3})+|\d+) ?[,.] ?(\d{2})(?![\d%/.])(?! ?%)")
JOURS = re.compile(r"\b(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche) ")
# Des dates qui parlent de la personne, pas du document.
ETAT_CIVIL = r"naissance|\bnee?(?:\(e\))?\b|entree|anciennete|embauche"
DOMAINES_COMMUNS = {"gmail.com", "orange.fr", "wanadoo.fr", "free.fr", "hotmail.com", "hotmail.fr", "yahoo.fr",
                    "outlook.com", "outlook.fr", "laposte.net", "sfr.fr", "icloud.com", "impots.gouv.fr",
                    "service-public.fr", "legifrance.gouv.fr"}


def simplifier(t: str) -> str:
    t = t.replace("’", "'").replace("œ", "oe")
    t = "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c))
    return t.lower()


def rangees(lignes: list[dict]) -> list[str]:
    """Recolle ce qui est sur la même rangée : « Total TTC » et « 84,20 € » sont souvent
    deux blocs distincts pour l'OCR."""
    groupes: list[list[dict]] = []
    for l in sorted(lignes, key=lambda l: l["y"] + l["h"] / 2):
        milieu = l["y"] + l["h"] / 2
        if groupes:
            ref = groupes[-1][-1]
            if abs(milieu - (ref["y"] + ref["h"] / 2)) < 0.45 * min(l["h"], ref["h"]):
                groupes[-1].append(l)
                continue
        groupes.append([l])
    return ["  ".join(l["t"] for l in sorted(g, key=lambda l: l["x"])) for g in groupes]


def _date(j, m, a, avance: int = 0) -> date | None:
    a = int(a)
    if a < 100:
        a += 2000 if a <= date.today().year % 100 else 1900
    try:
        d = date(a, int(m), int(j))
    except ValueError:
        return None
    return d if date(1950, 1, 1) <= d <= date.today() + timedelta(days=avance) else None


def trouver_date(lignes: list[str]) -> str | None:
    """La date d'émission : la mieux placée, pas la première venue."""
    meilleurs = []
    precedente = ""
    for rang, brut in enumerate(lignes):
        s = JOURS.sub("", simplifier(brut))
        # Dans un formulaire, « Date de naissance » est souvent écrit sur la ligne du dessus.
        dessus, precedente = precedente, s
        trouvees = [(m.start(), _date(*m.groups())) for m in DATE_NUM.finditer(s)]
        trouvees += [(m.start(), _date(m[3], m[2], m[1])) for m in DATE_ISO.finditer(s)]
        trouvees += [(m.start(), _date(m[1], MOIS[m[2]], m[3])) for m in DATE_MOT.finditer(s)]
        for pos, d in trouvees:
            if not d:
                continue
            avant = s[max(0, pos - 45):pos]
            note = -rang * 0.02
            if re.search(ETAT_CIVIL, avant) or (not avant.strip() and re.search(ETAT_CIVIL, dessus)):
                note -= 8
            if re.search(r"(facture|emise?|edite|etabli|date)\D{0,30}$", avant):
                note += 3
            if re.search(r"(?:^|, ?|\ba [\w-]+ |^ ?[\w-]+(?: [\w-]+){0,2} )(?:le|1e) ?$", avant):
                note += 2
            if re.search(r"echeance|limite|avant le|prelev|valable|expire|commande|consult", avant):
                note -= 4
            if re.search(r"\b(du|au|periode)\W{0,3}$", avant) and not re.search(r"facture|releve|avis", avant):
                note -= 1.5
            meilleurs.append((note, d))
    meilleurs = [x for x in meilleurs if x[0] > -3]
    if meilleurs:
        # Bien plus vieille que les autres, sans libellé : une naissance, une ouverture de contrat…
        recente = max(d for _, d in meilleurs)
        meilleurs = [(n - 1.5 if (recente - d).days > 3650 else n, d) for n, d in meilleurs]
    return max(meilleurs, key=lambda x: x[0])[1].isoformat() if meilleurs else None


def trouver_date_paie(lignes: list[str]) -> str | None:
    """La fin de la période payée, jamais la date d'embauche. Elle est répétée sur le
    bulletin : la majorité l'emporte, ce qui efface les chiffres mal lus."""
    fins: Counter = Counter()
    for brut in lignes:
        for m in re.finditer(r"\bdu ?" + DATE_NUM.pattern + r" ?au ?" + DATE_NUM.pattern, simplifier(brut)):
            debut, fin = _date(*m.groups()[:3], avance=45), _date(*m.groups()[3:], avance=45)
            if debut and fin and 0 <= (fin - debut).days <= 31:
                fins[fin] += 1
    if fins:
        return fins.most_common(1)[0][0].isoformat()
    for brut in lignes:
        s = simplifier(brut)
        if re.search(ETAT_CIVIL, s):
            continue
        m = re.search(r"(?<!\d )\b(" + "|".join(MOIS) + r") ((?:19|20)\d\d)\b", s)
        if m:
            an, mois = int(m[2]), MOIS[m[1]]
            fin = date(an, mois, monthrange(an, mois)[1])
            if fin <= date.today() + timedelta(days=45):
                return fin.isoformat()
    return trouver_date(lignes)


def trouver_montant(lignes: list[str]) -> float | None:
    paliers = [r"net a payer|total ttc|montant ttc|total a payer|reste a payer|a regler|montant (?:total )?(?:du|a payer)"
               r"|montant preleve|total t\.t\.c|net paye",
               r"\btotal\b|\bmontant\b|\bttc\b"]
    for motif in paliers:
        trouves = []
        for i, brut in enumerate(lignes):
            s = simplifier(brut)
            m = re.search(motif, s)
            if not m or re.search(r"avant impot|total h\.?t|montant h\.?t|total tva|sous.total", s):
                continue
            # Le montant suit son libellé, sinon il est sur la ligne du dessous.
            nombres = MONTANT.findall(s[m.end():]) or (
                MONTANT.findall(simplifier(lignes[i + 1])) if i + 1 < len(lignes) else [])
            trouves += [float(re.sub(r"\D", "", e) + "." + c) for e, c in nombres[:1]]
        if trouves:
            return max(trouves)
    return None


def trouver_reference(lignes: list[str]) -> str | None:
    for brut in lignes:
        m = re.search(r"(?:facture|r[ée]f[ée]rence|dossier|contrat|client)\s*(?:n\s?[°ºo]|num[ée]ro|:)\s*:?\s*"
                      r"([A-Z0-9][A-Z0-9\-/]{3,24})", brut, re.I)
        if m and re.search(r"\d{3}", m[1]):
            return m[1]
    return None


VOIE = r"\b(?:rue|avenue|av|boulevard|bd|place|allee|allees|chemin|square|impasse|quai|route|cours|esplanade)\b"
ADRESSE = re.compile(VOIE + r"|\b\d{5}\b|\bcedex\b|\btel\b|telephone|(?:\d\d[ .]){4}\d\d")
SPECIALITE = re.compile(r"\b(medecin|medecine|generaliste|chirurgien|chirurgie|dentiste|cardiologue|dermatologue|pediatre|"
                        r"gynecologue|ophtalmologue|ophtalmologiste|orl|psychiatre|rhumatologue|radiologue|sage-femme|"
                        r"kinesitherapeute|neurologue|specialiste|endocrinologue|allergologue|orthodontiste|pneumologue|osteopathe|podologue)\b")
_MOT_NOM = r"(?:[A-ZÀ-Ý][A-Za-zÀ-ÿ'’.\-]*|d[eu]|la|le|van|von|ben|el)"
NOM = re.compile(rf"\s*:?\s*({_MOT_NOM}(?: {_MOT_NOM}){{0,4}})")
CONTEXTE_MEMBRE = re.compile(r"patiente?|\bnom\b|prenom|\bm\.|\bmr\b|\bmme\b|\bmlle\b|monsieur|madame|enfant|\bnee?\b|\bans\b|\bpour\b")


MEDICAMENTS = frozenset(l for l in (Path(__file__).parent / "medicaments.txt").read_text().split("\n") if l and l[0] != "#")
PRESCRIPTEUR = re.compile(r"\brpps\b|\badeli\b|\bdocteur\b|\bdr\b|\bmedecin\b|sage.femme|centre medical|cabinet medical")
POSOLOGIE = re.compile(r"\bfois (?:par|/) ?jour|\bpar jour\b|\bmatin(?:,| et) (?:midi|(?:le )?soir)|\bcomprimes?\b|\bgelules?\b|\bsachets?\b"
                       r"|\bq\.?s\.?p\b|a renouveler|\d ?mg\b|\d ?gouttes?\b|\bpendant \d+ (?:jours|semaines|mois)|\bsuppositoires?\b")
ACTE = re.compile(r"faire (?:pratiquer|realiser|faire)|\bprescription\b|je prescris|echographie|radiographie|\birm\b|scanner|mammographie"
                  r"|prise de sang|bilan (?:sanguin|biologique)|seances? de (?:kine|reeducation|orthophonie)|semelles|\bnfs\b|\becbu\b|analyses? biologique")
COMPTE_RENDU = re.compile(r"compte[- ]rendu|(?:lettre|courrier) de (?:sortie|liaison|consultation)|date d'entree/sortie|motif d'hospitalisation|antecedents|cher confrere|chere? consoeur")


def est_ordonnance(tete: str, s: str) -> bool:
    """Le mot en tête de page suffit. Sinon : un prescripteur, et ce qu'il prescrit."""
    if re.search(r"\bordonnances?\b", tete):
        return True
    if not PRESCRIPTEUR.search(s) or COMPTE_RENDU.search(s) or re.search(r"\bfacture\b|note d'honoraires|honoraires (?:percus|:|\d)|feuille de soins|remboursement|tiers payant", s):
        return False
    # Une ordonnance est courte ; une notice ou un contrat de santé cite aussi des traitements.
    if len(s) > 3500:
        return False
    return bool(POSOLOGIE.search(s) or ACTE.search(s) or MEDICAMENTS & set(re.findall(r"[a-z][a-z0-9-]{3,}", s)))


def _segments(lignes: list[str]) -> list[str]:
    """Les blocs d'une même rangée, séparés : le médecin et le patient sont souvent côte à côte."""
    return [s.strip() for l in lignes for s in l.split("  ") if s.strip()]


def _nom_propre(brut: str) -> str | None:
    mots = []
    for mot in brut.split():
        if SPECIALITE.search(simplifier(mot)):
            break
        mots.append(mot)
    while mots and mots[-1].islower():
        mots.pop()
    nom = " ".join(mots).strip(" .-")
    return nom if len(re.findall(r"[^\W\d_]", nom)) >= 3 else None


def trouver_medecin(lignes: list[str]) -> str | None:
    blocs = _segments(lignes)
    for i, bloc in enumerate(blocs):
        for m in re.finditer(r"\b(?:docteur|dr)\b\.?", bloc, re.I):
            avant = simplifier(bloc[:m.start()])
            # « rue du Docteur Calmette » est une adresse, « Cher Dr X » un destinataire.
            if re.search(VOIE + r"[^,]*$|\bcher\b|\bchere\b|traitant|remplacant|confrere", avant):
                continue
            suite = bloc[m.end():]
            if not suite.strip(" :") and i + 1 < len(blocs) and not ADRESSE.search(simplifier(blocs[i + 1])):
                suite = blocs[i + 1]
            if (n := NOM.match(suite)) and (nom := _nom_propre(n[1])):
                return "Dr " + nom
    # Sans titre : le nom est écrit juste au-dessus de la spécialité.
    for dessus, bloc in zip(blocs, blocs[1:]):
        if SPECIALITE.search(simplifier(bloc)) and len(bloc) < 60 and not ADRESSE.search(simplifier(dessus)):
            civil = re.match(r"(?:mme|mlle|madame|m\.|monsieur)\s+", dessus, re.I)
            dessus = dessus[civil.end():] if civil else dessus
            n = NOM.fullmatch(dessus)
            if n and 2 <= len(dessus.split()) <= 4 and not re.search(
                    r"ordonnance|cabinet|centre|maison|hopital|clinique|medical|sante", simplifier(dessus)):
                if nom := _nom_propre(n[1]):
                    # Une sage-femme ou un kiné n'est pas docteur.
                    return nom if re.search(r"sage.femme|kinesi", simplifier(bloc)) else "Dr " + nom
    return None


COUPLE = re.compile(r"\b(?:m|mr|monsieur)\b\.? ?(?:et|ou|/|&)? ?(?:mme|madame)\b|\bmme?\b\.? ?(?:et|ou|/|&) ?(?:m|mr|monsieur)\b")


def trouver_membre(lignes: list[str], famille: list[str], medecin: str | None = None) -> str | None:
    """Un prénom de la famille. Deux prénoms à égalité : on ne tranche pas."""
    notes: dict[str, int] = {}
    ecarte = simplifier(medecin.removeprefix("Dr ")) if medecin else None
    for bloc in _segments(lignes):
        s = simplifier(bloc)
        if ecarte:
            s = s.replace(ecarte, " ")
        if re.search(VOIE, s):
            continue
        for prenom in famille:
            if m := re.search(rf"\b{re.escape(simplifier(prenom))}\b( (?:et|ou) [a-z]{{3}})?", s):
                if m[1]:
                    return None                # « Paul et … » : deux destinataires
                notes[prenom] = max(notes.get(prenom, 0), 2 if CONTEXTE_MEMBRE.search(s) else 1)
    if not notes:
        return None
    if any(COUPLE.search(simplifier(l)) for l in lignes[:40]):
        return None                            # adressé aux deux : c'est au foyer
    haut = [p for p, n in notes.items() if n == max(notes.values())]
    return haut[0] if len(haut) == 1 else None


def suggerer_emetteur(lignes: list[dict]) -> str | None:
    """Le plus gros texte du haut de page : en général l'enseigne. Une suggestion, à confirmer."""
    haut = [l for l in lignes if l["y"] < 0.3 and len(re.findall(r"[^\W\d_]", l["t"])) >= 3
            and not ADRESSE.search(simplifier(l["t"]))
            and not DATE_MOT.search(simplifier(l["t"])) and not DATE_NUM.search(l["t"])
            and not any(re.search(motif, simplifier(l["t"])) for _, motif in MOTIFS_TYPE)]
    return max(haut, key=lambda l: l["h"])["t"].strip()[:60] if haut else None


def _luhn(n: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(n)):
        v = int(c) * (2 if i % 2 else 1)
        total += v - 9 if v > 9 else v
    return total % 10 == 0


def empreintes(texte: str) -> list[str]:
    """Ce qui désigne l'émetteur sans ambiguïté : son SIREN, son site.
    C'est la clé sous laquelle une correction est retenue."""
    cles = []
    for m in re.finditer(r"(?:siret|siren|rcs)[^\d\n]{0,25}((?:\d[ .]?){9,14})", simplifier(texte)):
        n = re.sub(r"\D", "", m[1])[:9]
        if len(n) == 9 and _luhn(n):
            cles.append("siren:" + n)
    for m in re.finditer(r"(?:www\.|@)((?:[a-z0-9-]+\.)+(?:fr|com|net|org|eu))\b", simplifier(texte)):
        if m[1] not in DOMAINES_COMMUNS:
            cles.append("site:" + m[1])
    return list(dict.fromkeys(cles))


def numero_page(texte: str) -> tuple[int, int] | None:
    m = re.search(r"\bpage ?(\d{1,2}) ?(?:/|sur|de) ?(\d{1,2})\b", simplifier(texte))
    if m and 1 <= int(m[1]) <= int(m[2]):
        return int(m[1]), int(m[2])
    return None


def analyser(lignes: list[str], appris: dict[str, tuple[str, str]] | None = None,
             famille: list[str] | None = None) -> dict:
    texte = "\n".join(lignes)
    s = simplifier(texte)
    # Le type est annoncé en tête ; le corps cite volontiers « votre contrat ».
    tete = simplifier("\n".join(lignes[:max(12, len(lignes) // 3)]))
    genre = next((t for zone in (tete, s) for t, motif in MOTIFS_TYPE if re.search(motif, zone)), "Autre")
    if genre not in ("Bulletin de paie", "Quittance") and est_ordonnance(tete, s):
        genre = "Ordonnance"
    if genre == "Ordonnance":
        # L'émetteur est le médecin, jamais le cabinet, l'adresse ou un organisme cité.
        medecin = trouver_medecin(lignes)
        membre = trouver_membre(lignes, famille or [], medecin)
        jour = trouver_date(lignes)
        return {"type": genre, "emetteur": medecin, "categorie": "Santé", "date_doc": jour, "montant": None,
                "reference": None, "membre": membre, "a_verifier": int(not (medecin and membre and jour))}
    emetteur = categorie = None
    for cle in empreintes(texte):
        if appris and cle in appris:
            emetteur, categorie = appris[cle]
            break
    paie = genre == "Bulletin de paie"
    if paie:
        categorie = "Bulletins de paie"
    if not emetteur and not paie:              # une paie cite l'Urssaf, ce n'est pas l'employeur
        # Le nom qui apparaît le plus haut : une facture cite aussi des banques, plus bas.
        vus = [(m.start(), nom, cat) for motif, nom, cat in CONNUS if (m := re.search(motif, s))]
        if vus:
            _, emetteur, categorie = min(vus)
    if not categorie:
        notes = {c: len(re.findall(motif, s)) for c, motif in MOTS_CATEGORIE.items()}
        meilleure = max(notes, key=notes.get)
        categorie = meilleure if notes[meilleure] else "Autre"
    if categorie == "Santé" and genre in ("Autre", "Ticket", "Courrier") and COMPTE_RENDU.search(s):
        genre = "Compte rendu"
    fiche = {"type": genre, "emetteur": emetteur, "categorie": categorie, "date_doc": trouver_date_paie(lignes) if paie else trouver_date(lignes),
             "montant": trouver_montant(lignes) if genre != "Attestation" else None,
             "reference": trouver_reference(lignes),
             "membre": trouver_membre(lignes, famille or [])}
    fiche["a_verifier"] = int(not (emetteur and fiche["date_doc"] and genre != "Autre" and categorie != "Autre"))
    return fiche

# Zéro papier

Une archive de documents familiale qui tourne entièrement sur un Mac, à la maison :
on photographie une facture ou une ordonnance depuis son téléphone, ou on importe un PDF
reçu par mail, et le document ressort propre, cherchable et classé.

*Self-hosted document archive for a family: snap a paper with your phone, get a clean
searchable PDF, automatically filed. Runs on a Mac, no cloud, no LLM, no Python
dependency.*

| Photo prise au téléphone | PDF produit | Recherche |
|---|---|---|
| ![Photo de travers, avec une ombre](docs/avant.jpg) | ![Page redressée et blanchie](docs/apres.jpg) | ![Liste des documents](docs/liste.png) |

![Le tableau sur ordinateur, avec les tags](docs/tableau.png)

Les documents de ces images, comme ceux des tests, sont fictifs.

## Les choix

- **Rien ne sort de la maison, sauf un document que l'on partage soi-même.** L'OCR est celui de macOS (Vision), la base est un fichier
  SQLite, la page n'est servie que sur le réseau local.
- **Des règles plutôt qu'un LLM.** Même texte et mêmes réglages, même résultat. Chaque
  décision s'explique et se corrige. Ce qui n'est pas trouvé reste vide, et la fiche est
  « à vérifier ».
- **L'utilisateur garde la main.** Relancer la détection montre les changements avant de les
  appliquer ; un champ corrigé à la main n'est plus jamais proposé.
- **Aucune dépendance Python.** Bibliothèque standard, plus un petit outil Swift.

## Des tags plutôt que des dossiers

Un document peut porter plusieurs tags : « Impôts 2026 » et « Maison ». Après un import de
plusieurs PDF, ils arrivent déjà cochés dans la liste : toucher un tag l'applique à tous.
La vue Tags les présente comme des dossiers, et chaque tag ajouté affine le résultat.

Un clic sur une ligne du tableau ouvre le document à côté ; ↑ et ↓ passent au voisin.
Supprimer efface la fiche, le PDF et le fichier d'origine, après confirmation.

## Hors de la maison

La page n'est pas joignable de l'extérieur. Pour un besoin ponctuel, `./zp partager 12` copie
un seul PDF dans iCloud Drive, et la copie s'efface au bout d'un jour (`zp web` s'en charge).
`./zp chercher --json` permet à un autre programme, un bot de messagerie par exemple, de
proposer la liste sans voir le contenu. `ZERO_PAPIER_PARTAGE` change le dossier.

## Le parcours d'un document

```mermaid
flowchart LR
  T[Téléphone] -- Wi-Fi --> W[Page web]
  W --> O[(Photo d'origine)]
  O --> S[zp-scan, en Swift<br>redressement, contraste, OCR]
  S --> R[Règles<br>type, date, émetteur, personne]
  R --> P[(PDF rangé<br>+ base SQLite)]
  P --> W
```

| Fichier | Rôle |
|---|---|
| `scan/main.swift` | Détection de la feuille, perspective, éclairage, OCR, PDF avec texte invisible ; lecture directe du texte des PDF |
| `zero_papier/extraction.py` | Les règles |
| `zero_papier/traitement.py` | Réception, rangement, relance de la détection |
| `zero_papier/base.py` | SQLite et recherche plein texte (FTS5) |
| `zero_papier/web.py`, `acces.py` | Page web, mot de passe, sessions |

Quelques règles, parmi les plus parlantes :

- **Date d'une paie** : la fin de la période « Du … au … ». Elle est répétée sur le bulletin,
  la majorité l'emporte, ce qui efface les chiffres mal lus. Jamais la date d'embauche.
- **Ordonnance** : le mot en tête, ou un prescripteur avec une posologie, un examen ou un nom
  de `medicaments.txt`.
- **Personne** : le prénom d'un membre du foyer. « M. et Mme » ou deux prénoms : Foyer.
- **Émetteur** : une correction est retenue par SIREN ou site web, et sert aux suivants.

## Installer

Testé sur macOS 26 et Apple Silicon. Il faut Python 3.11 ou plus récent, les outils Xcode en ligne de commande,
et `poppler` pour afficher les pages (`brew install python poppler`).

```bash
./installer.sh         # compile, demande un mot de passe, met la page en service
```

Ouvrir l'adresse affichée sur le téléphone, puis « Sur l'écran d'accueil ». Les membres
de la famille et les catégories se règlent dans Paramètres.

```bash
./zp chercher edf 2024 # depuis le terminal
./zp motdepasse        # changer le mot de passe, déconnecte tous les appareils
./zp etat
./zp sync              # classer photos et PDF déposés dans ~/ZeroPapier/depot/
python3 -m unittest discover -s tests
```

## Les données

Dans `~/ZeroPapier/`, hors du dépôt : `originaux/` (photos et PDF reçus, jamais modifiés),
`documents/<catégorie>/<année>/`, `base.sqlite` et `config.json`. `ZERO_PAPIER_RACINE`
déplace ce dossier. Pas de sauvegarde intégrée : prévoir Time Machine ou équivalent.

## Sécurité et limites

- La page est en HTTP avec mot de passe, pensée pour un réseau domestique de confiance.
  **Ne pas ouvrir de port sur la box vers elle.** Les adresses publiques, les noms de domaine
  étrangers et les requêtes venues d'un autre site sont refusés.
- L'adresse en chiffres du Mac peut changer avec le réseau : préférer celle en `.local`, ou
  réserver l'adresse dans les réglages de la box.
- PDF : 200 pages et 80 Mo au plus, pas de PDF protégé par mot de passe.
- Les règles sont faites pour des documents français. L'écriture manuscrite est mal lue.

## Licence

[MIT](LICENSE). Projet conçu et piloté par son auteur, développé avec Claude Code.

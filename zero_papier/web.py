"""La page web : envoyer, chercher, corriger.

Servie sur le réseau de la maison seulement : adresses privées acceptées, les
autres refusées, et la box n'ouvre aucun port. Mot de passe dans tous les cas.
C'est du HTTP : ne pas ouvrir de port sur la box vers cette page.
"""
import html
import ipaddress
import json
import mimetypes
import re
import shutil
import subprocess
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import acces, base, chemins, extraction, traitement

PORT = 8765
ENVOI_MAX = 80 * 1024 * 1024
PDFTOPPM = shutil.which("pdftoppm") or "/opt/homebrew/bin/pdftoppm"
CSS = """
:root{color-scheme:light dark;--fond:#f7f6f3;--carte:#fff;--texte:#222;--doux:#6b6b6b;--trait:#dedbd4;--accent:#1f5f8b;--alerte:#a14a00}
@media(prefers-color-scheme:dark){:root{--fond:#1a1b1d;--carte:#25272a;--texte:#ececec;--doux:#a5a5a5;--trait:#3a3d41;--accent:#8cc4ec;--alerte:#f0a868}}
*{box-sizing:border-box}body{margin:0;background:var(--fond);color:var(--texte);font:16px/1.5 system-ui}
main{max-width:1200px;margin:auto;padding:20px 16px}a{color:var(--accent)}h1{font-size:1.3rem;margin:0 0 14px}h1 a{color:inherit;text-decoration:none}
input,select,textarea,button{font:inherit;color:inherit;background:var(--carte);border:1px solid var(--trait);border-radius:7px;padding:8px 10px}
button{cursor:pointer}button.fort{background:var(--accent);color:var(--fond);border-color:var(--accent)}
.filtres{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:14px}.filtres input[type=search]{flex:1 1 260px}
.liste{background:var(--carte);border:1px solid var(--trait);border-radius:9px}
.doc{display:grid;grid-template-columns:auto 7em 1fr auto;gap:12px;align-items:center;padding:10px 14px;border-top:1px solid var(--trait)}
.doc:first-child{border-top:0}.doc small{color:var(--doux);display:block}.montant{font-variant-numeric:tabular-nums}
.verif{color:var(--alerte)}.doux{color:var(--doux)}
.fiche{display:grid;grid-template-columns:minmax(0,3fr) minmax(260px,1fr);gap:20px}.apercu img,.lecture img{aspect-ratio:auto 210/297}.apercu{display:block;max-height:75vh;overflow:auto}.apercu img{display:block;width:100%;border:1px solid var(--trait);border-radius:9px;background:#fff;margin-bottom:10px}
.membre,.membre form{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.membre{padding:10px 0;border-top:1px solid var(--trait)}.membre input{width:11em}
.cat{border-top:1px solid var(--trait);padding:11px 0}.cat summary{cursor:pointer}.cat form{margin-top:12px}
.pour{border:0;padding:0;margin:0 0 12px;display:flex;flex-wrap:wrap;gap:8px}.pour legend{font-size:.9rem;padding:0;margin-bottom:4px}
form.champs .pour label{margin:0;position:relative}form.champs .pour input{position:absolute;opacity:0;width:1px}
.pour span{display:block;padding:10px 16px;border:1px solid var(--trait);border-radius:99px;background:var(--carte);font-size:1rem;cursor:pointer}
.pour input:checked+span{background:var(--accent);color:var(--fond);border-color:var(--accent)}.pour input:focus-visible+span{outline:3px solid var(--texte)}
.change{display:flex;gap:10px;align-items:flex-start;padding:7px 0}.change input{width:22px;height:22px;flex:none;margin:1px 0}.change span{min-width:0;overflow-wrap:anywhere}
.barre{position:sticky;top:0;left:0;z-index:1;background:var(--fond);padding:10px 0 0;width:calc(100vw - 32px);max-width:1168px}
.barre.bas{top:auto;bottom:0;padding:10px 0}
.lecture img{display:block;width:100%;margin-bottom:12px;background:#fff;cursor:zoom-in}.lecture.grand img{width:230%;cursor:zoom-out}
form.champs label{display:block;margin-bottom:10px;font-size:.9rem}form.champs :is(input,select,textarea){width:100%}
pre{white-space:pre-wrap;font-size:.85rem}.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.bouton{display:inline-block;background:var(--accent);color:var(--fond);border-radius:9px;padding:12px 18px;text-decoration:none;cursor:pointer;margin:0 8px 14px 0}
.bouton.second{background:var(--carte);color:var(--texte);border:1px solid var(--trait)}.bouton input{position:absolute;opacity:0;width:1px;height:1px}.bouton:focus-within{outline:3px solid var(--texte)}
.pages{display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 14px}.pages img{height:150px;border-radius:7px;border:1px solid var(--trait);display:block}.pages button{width:100%;margin-top:4px}
@media(max-width:760px){.fiche{grid-template-columns:1fr}.doc{grid-template-columns:auto 1fr auto}.doc time{display:none}}
"""
e = lambda v: html.escape("" if v is None else str(v))


def page(titre: str, corps: str) -> bytes:
    return (f'<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Zéro papier">'
            f"<title>{e(titre)}</title><style>{CSS}</style><main><h1><a href='/'>Zéro papier</a></h1>{corps}</main></html>").encode()


def euros(m) -> str:
    return "" if m is None else f"{m:,.2f} €".replace(",", " ").replace(".", ",")


def options(valeurs, choisi) -> str:
    return "".join(f"<option{' selected' if v == choisi else ''}>{e(v)}</option>" for v in valeurs)


RETOUR = "<p><a class='bouton second' href=/>← Tous les documents</a></p>"


def connexion(message="") -> bytes:
    return page("Connexion", f"""{f"<p class=verif>{e(message)}</p>" if message else ""}
<form method=post action=/connexion><label>Mot de passe<br><input type=password name=mot autocomplete=current-password autofocus required></label>
<button class=fort>Entrer</button></form>""")


AJOUTER = RETOUR + """
<h2 id=titre>Nouveau document</h2>
<p class=doux id=aide>Photographie la première page. Tu pourras en ajouter d'autres avant d'envoyer.</p>
<div class=pages id=pages></div>
<label class=bouton><span id=prendre>Prendre une photo</span><input id=photo type=file accept="image/*" capture=environment></label>
<label class="bouton second">Choisir des photos<input id=choix type=file accept="image/*" multiple></label>
<label class="bouton second" id=zonepdf>Importer des PDF<input id=pdf type=file accept="application/pdf,.pdf" multiple></label>
<button class=fort id=envoyer hidden></button><p id=etat role=status></p><ul id=recus></ul>
<script>
const $=i=>document.getElementById(i);let pages=[],lot=nouveau(),occupe=false;
function nouveau(){return Array.from(crypto.getRandomValues(new Uint8Array(16)),o=>o.toString(16).padStart(2,'0')).join('')}
function montrer(){$('pages').replaceChildren(...pages.map((p,i)=>{const d=document.createElement('div'),im=new Image(),b=document.createElement('button');
 im.src=p.vue;im.alt='Page '+(i+1);const n=document.createElement('div');n.textContent='Page '+(i+1);b.textContent='Retirer';b.disabled=occupe||p.recue;b.onclick=()=>{URL.revokeObjectURL(p.vue);pages.splice(i,1);montrer()};d.append(n,im,b);return d}));
 const n=pages.length;$('titre').textContent=n?'Document en cours : '+n+(n>1?' pages':' page'):'Nouveau document';
 $('prendre').textContent=n?'Ajouter une page':'Prendre une photo';
 $('aide').textContent=n?'Autre page du même document ? Ajoute-la. Sinon, envoie : le document suivant se fera à part.':"Photographie la première page. Tu pourras en ajouter d'autres avant d'envoyer.";
 $('envoyer').hidden=!n;$('zonepdf').hidden=n>0||occupe;$('envoyer').disabled=occupe;$('envoyer').textContent=n>1?'Terminer et envoyer ('+n+' pages)':'Terminer et envoyer (1 page)'}
for(const n of ['photo','choix'])$(n).onchange=ev=>{if(!occupe)for(const f of ev.target.files)pages.push({f,vue:URL.createObjectURL(f)});ev.target.value='';$('etat').textContent='';montrer()};
async function poster(u,corps){const r=await fetch(u,{method:'POST',body:corps});if(r.status===401){location='/';throw Error('Session expirée.')}
 const j=await r.json();if(!r.ok)throw Error(j.erreur);return j}
// Chaque PDF est déjà un document complet : un envoi par fichier.
$('pdf').onchange=async ev=>{const fichiers=[...ev.target.files];ev.target.value='';if(occupe||!fichiers.length)return;occupe=true;montrer();$('recus').replaceChildren();let ok=0;
 for(const [i,f] of fichiers.entries()){$('etat').textContent='Import du PDF '+(i+1)+' sur '+fichiers.length+'…';const li=document.createElement('li');li.textContent=f.name+' : ';
  try{const l=nouveau(),j=await poster('/envoi/'+l+'/0',f),fin=j.nouvelle?await poster('/envoi/'+l+'/fin'):{};
   if(fin.doc){const a=document.createElement('a');a.href='/doc/'+fin.doc;a.textContent='classé, voir';li.append(a);ok++}else li.append(j.nouvelle?'reçu, mais non classé ('+(fin.erreur||'erreur')+')':'déjà reçu auparavant')}
  catch(x){li.append('refusé. '+x.message)}$('recus').append(li)}
 $('etat').textContent=ok+' PDF classé(s) sur '+fichiers.length+'.';occupe=false;montrer()};
$('envoyer').onclick=async()=>{occupe=true;montrer();try{let deja=0;
 for(const [i,p] of pages.entries()){if(!p.recue){$('etat').textContent='Envoi de la page '+(i+1)+' sur '+pages.length+'…';const j=await poster('/envoi/'+lot+'/'+i,p.f);p.recue=true;p.deja=!j.nouvelle}deja+=p.deja?1:0}
 $('etat').textContent='Classement en cours…';const fin=await poster('/envoi/'+lot+'/fin');
 const a=document.createElement('a');if(fin.doc){a.href='/doc/'+fin.doc;a.textContent='Voir le document'}
 $('etat').replaceChildren(fin.doc?'Document classé. Tu peux en ajouter un autre. ':deja===pages.length?'Déjà reçu auparavant, rien à faire.':'Photo reçue, mais le classement a échoué. Elle est conservée.',a);
 pages.forEach(p=>URL.revokeObjectURL(p.vue));pages=[];lot=nouveau()}
 catch(x){$('etat').textContent='Échec : '+x.message+' Touche « Terminer et envoyer » pour réessayer.'}
 occupe=false;montrer()};
</script>"""


def choix_membre(b, choisi) -> str:
    return '<option value="">Foyer</option>' + "".join(
        f"<option value={m['id']}{' selected' if m['id'] == choisi else ''}>{e(m['nom'])}</option>" for m in base.membres(b))


def reglage_categories(b) -> str:
    champs = lambda c: f"""<label>Nom<input name=nom value="{e(c['nom'] if c else '')}" maxlength=40 required></label>
<label>Mots-clés (facultatif, séparés par des virgules)<input name=mots value="{e(c['mots'] if c else '')}" maxlength=500 placeholder="ex. : club de judo, licence sportive"></label>"""
    blocs = ""
    for c in base.categories(b):
        titre = f"<summary>{e(c['nom'])} <span class=doux>· {c['nb']} document(s)</span></summary>"
        if c["cle"] == "Autre":
            blocs += f"<details class=cat>{titre}<p class=doux>Reçoit ce qui n'entre nulle part ailleurs. Ne se modifie pas.</p></details>"
            continue
        blocs += f"""<details class=cat>{titre}<form class=champs method=post action=/categories/{c['id']}>{champs(c)}<button class=fort>Enregistrer</button></form>
<form method=post action=/categories/{c['id']}/retirer onsubmit="return confirm('Retirer cette catégorie ? Ses documents passent dans Autre.')"><button>Retirer</button></form></details>"""
    return f"""<h2 id=categories>Catégories</h2>
<p class=doux>Touche une catégorie pour la modifier. Un document qui contient un de ses mots-clés y est rangé automatiquement.</p>
{blocs}<details class=cat><summary><strong>+ Nouvelle catégorie</strong></summary><form class=champs method=post action=/categories>{champs(None)}<button class=fort>Ajouter</button></form></details>"""


LIBELLES = {"type": "Type", "categorie": "Catégorie", "membre_id": "Pour", "date_doc": "Date", "emetteur": "Émetteur",
            "montant": "Montant", "reference": "Référence"}


def detection(b, seul: int | None) -> bytes:
    """L'aperçu avant de relancer la détection : rien ne change sans validation."""
    noms = {m["id"]: m["nom"] for m in base.membres(b)}

    def montrer(champ, v):
        if champ == "membre_id":
            return noms.get(v, "Foyer")
        if v is None or v == "":
            return "vide"
        if champ == "date_doc":
            return "/".join(reversed(v.split("-")))
        return euros(v) if champ == "montant" else str(v)

    trouvees = traitement.propositions(b, seul)
    if not trouvees:
        return page("Détection", RETOUR + "<p>Rien à changer : la détection donne le même résultat.</p>")
    blocs = "".join(f"""<div class=cat><a href=/doc/{d['id']}>{e(d['emetteur'] or 'Émetteur inconnu')} · {e(d['type'])}</a>
<small class=doux>{'à vérifier' if d['a_verifier'] else 'déjà validé'}</small>""" + "".join(
        f"<label class=change><input type=checkbox name=c value='{d['id']}:{c}'{' checked' if coche else ''}>"
        f"<span>{LIBELLES[c]} : <s class=doux>{e(montrer(c, d[c]))}</s> → <strong>{e(montrer(c, nouveau))}</strong></span></label>"
        for c, (nouveau, coche) in p.items()) + "</div>" for d, p in trouvees)
    return page("Détection", f"""{RETOUR}<h2>Changements proposés</h2>
<p class=doux>{len(trouvees)} document(s). Décoche ce qui est faux. Sur une fiche déjà validée, les changements douteux ne sont pas cochés. Rien n'est modifié avant « Appliquer ».</p>
<form method=post action=/detection>{blocs}<div class="barre bas"><button class=fort>Appliquer les changements cochés</button></div></form>""")


def boutons_membre(b, choisi) -> str:
    """Un bouton par personne : un seul geste, sans ouvrir de liste."""
    choix = [("", "Foyer")] + [(m["id"], m["nom"]) for m in base.membres(b)]
    return "<fieldset class=pour><legend>Pour</legend>" + "".join(
        f"<label><input type=radio name=membre_id value='{i}'{' checked' if i == (choisi or '') else ''}><span>{e(nom)}</span></label>"
        for i, nom in choix) + "</fieldset>"


def parametres(b, message="") -> bytes:
    lignes = "".join(f"""<div class=membre><form method=post action=/parametres/{m['id']}><input name=nom value="{e(m['nom'])}" maxlength=40 required aria-label="Prénom">
<button>Renommer</button></form><form method=post action=/parametres/{m['id']}/retirer onsubmit="return confirm('Retirer ce membre ? Ses documents reviennent au foyer.')"><button>Retirer</button></form>
<span class=doux>{m['nb']} document(s)</span></div>""" for m in base.membres(b))
    return page("Paramètres", f"""{RETOUR}{f"<p class=verif role=status>{e(message)}</p>" if message else ""}<h2>Détection automatique</h2>
<p class=doux>Relit tous les documents avec les règles, les membres et les mots-clés actuels. Tu verras les changements avant de les accepter.</p>
<a class=bouton href=/detection>Relancer sur tous les documents</a>
<h2>Membres de la famille</h2>
<p class=doux>Écris le prénom comme sur les documents : il sert à reconnaître à qui est une ordonnance ou un papier d'école. Sans membre, un document est au Foyer.</p>
{lignes or "<p>Aucun membre pour l'instant.</p>"}
<form class=membre method=post action=/parametres><input name=nom maxlength=40 required placeholder="Prénom" aria-label="Nouveau membre"><button class=fort>Ajouter</button></form>
{reglage_categories(b)}""")


def accueil(b, q) -> bytes:
    un = lambda c: q.get(c, [""])[0]
    docs = base.chercher(b, un("q"), un("categorie"), un("annee"), bool(un("verifier")), un("membre"))
    annees = [r[0] for r in b.execute("SELECT DISTINCT substr(date_doc,1,4) a FROM documents WHERE a IS NOT NULL ORDER BY a DESC")]
    reste = b.execute("SELECT count(*) FROM documents WHERE a_verifier=1").fetchone()[0]
    rates = b.execute("SELECT count(*) FROM photos WHERE statut='recue' AND essais>0").fetchone()[0]
    fait = f"<p role=status><strong>✓ {int(un('maj'))} document(s) mis à jour.</strong></p>" if un("maj").isdigit() else ""
    if un("ok").isdigit() and (d := b.execute("SELECT * FROM documents WHERE id=?", (int(un("ok")),)).fetchone()):
        suivant = b.execute("SELECT id FROM documents WHERE a_verifier=1 ORDER BY id LIMIT 1").fetchone()
        fait = (f"<p role=status><strong>✓ Enregistré :</strong> <a href='/doc/{d['id']}'>{e(d['emetteur'] or 'Émetteur inconnu')} · {e(d['type'])}</a></p>"
                + (f"<p><a class=bouton href=/doc/{suivant['id']}>Vérifier le suivant ({reste})</a></p>" if suivant else ""))
    lignes = "".join(
        f"<div class=doc><input type=checkbox name=id value={d['id']} aria-label='Sélectionner'>"
        f"<time class=doux>{e(d['date_doc'] or '—')}</time>"
        f"<span><a href='/doc/{d['id']}'>{e(d['emetteur'] or 'Émetteur inconnu')} · {e(d['type'])}</a>"
        f"<small>{e(d['categorie'])} · {e(d['membre'] or 'Foyer')}{' · <span class=verif>à vérifier</span>' if d['a_verifier'] else ''}</small></span>"
        f"<span class=montant>{euros(d['montant'])}</span></div>" for d in docs)
    return page("Zéro papier", f"""{fait}<a class=bouton href=/ajouter>Ajouter un document</a><a class='bouton second' href=/parametres>Paramètres</a>
<form class=filtres><input type=search name=q value="{e(un('q'))}" placeholder="Chercher un mot, un émetteur, une référence…" autofocus aria-label="Recherche">
<select name=categorie aria-label="Catégorie"><option value="">Toutes catégories</option>{options([c['nom'] for c in base.categories(b)], un('categorie'))}</select>
<select name=membre aria-label="Pour"><option value="">Tout le monde</option><option value=foyer{' selected' if un('membre') == 'foyer' else ''}>Foyer</option>{choix_membre(b, int(un('membre')) if un('membre').isdigit() else None).split('</option>', 1)[1]}</select>
<select name=annee aria-label="Année"><option value="">Toutes années</option>{options(annees, un('annee'))}</select>
<label><input type=checkbox name=verifier value=1{' checked' if un('verifier') else ''}> à vérifier ({reste})</label>
<button class=fort>Chercher</button></form>
{f"<p class=verif>{rates} photo(s) en échec : voir <code>./zp etat</code>.</p>" if rates else ""}
<form method=post action=/fusionner><div class=liste>{lignes or "<p style='padding:0 14px'>Aucun document.</p>"}</div>
<div class=actions><button>Réunir les pages cochées en un seul document</button><span class=doux>{len(docs)} document(s)</span></div></form>""")


def images_pages(b, doc_id: int) -> str:
    n = b.execute("SELECT coalesce(pages, (SELECT count(*) FROM photos p WHERE p.doc_id=d.id)) FROM documents d WHERE id=?", (doc_id,)).fetchone()[0]
    return "".join(f"<img loading=lazy src='/page/{doc_id}/{i}' alt='Page {i}'>" for i in range(1, n + 1))


def lecture(b, doc_id: int, quoi: str) -> bytes | None:
    """Les pages en grand. Tout reste dans la page : depuis l'écran d'accueil d'un
    iPhone, un PDF ou un nouvel onglet s'ouvre sans aucun bouton retour."""
    photos = traitement.photos_du(b, doc_id)
    if not photos:
        return None
    if quoi == "photos":
        images = "".join(f"<img src='/original/{doc_id}/{p['page']}' alt='Photo {p['page']}'>" for p in photos if not p["fichier"].endswith(".pdf"))
    else:
        images = images_pages(b, doc_id)
    return page("Lecture", f"""<div class=barre><a class=bouton href=/doc/{doc_id}>← Retour à la fiche</a></div>
<p class=doux>Touche une page pour l'agrandir, touche encore pour réduire.</p>
<div class=lecture id=l>{images}</div><script>
const l=document.getElementById('l');l.onclick=ev=>{{const im=ev.target;if(im.tagName!=='IMG')return;const r=im.getBoundingClientRect(),x=(ev.clientX-r.left)/r.width,y=(ev.clientY-r.top)/r.height;
l.classList.toggle('grand');const n=im.getBoundingClientRect();scrollBy(n.left+x*n.width-innerWidth/2,n.top+y*n.height-innerHeight/2)}}</script>""")


def image_page(pdf, numero: int) -> bytes | None:
    r = subprocess.run([PDFTOPPM, "-jpeg", "-r", "170", "-f", str(numero), "-l", str(numero), str(pdf)],
                       capture_output=True, timeout=30)
    return r.stdout or None


def detail(b, doc_id: int) -> bytes | None:
    d = b.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not d:
        return None
    photos = traitement.photos_du(b, doc_id)
    apercu = images_pages(b, doc_id)
    recus = [p for p in photos if p["fichier"].endswith(".pdf")]
    originaux = "".join(f"<br><a href='/original/{doc_id}/{p['page']}' download>Télécharger le PDF reçu</a>" for p in recus)
    if len(recus) < len(photos):
        originaux += f"<br><a href=/doc/{doc_id}/photos>Voir la photo d'origine</a>"
    champ = lambda nom, lib, val, genre="text", plus="": f"<label>{lib}<input type={genre} name={nom} value=\"{e(val)}\" {plus}></label>"
    connus = [r[0] for r in b.execute("SELECT DISTINCT emetteur FROM documents WHERE emetteur IS NOT NULL ORDER BY 1")]
    separer = f"<form method=post action=/doc/{doc_id}/separer><button>Séparer les fichiers réunis</button></form>" if len(photos) > 1 else ""
    return page(d["emetteur"] or "Document", f"""{RETOUR}
<div class=fiche><div><a class=apercu href=/doc/{doc_id}/lire aria-label="Lire le document en grand">{apercu}</a>
<p class=doux>{apercu.count('<img')} page(s) · touche le document pour le lire en grand</p></div><div>
{"<p class=verif>À vérifier : certaines informations n'ont pas été trouvées.</p>" if d['a_verifier'] else ""}
<form class=champs method=post action=/doc/{doc_id}>
{champ('emetteur', 'Émetteur', d['emetteur'], plus='list=connus')}<datalist id=connus>{''.join(f'<option value="{e(c)}">' for c in connus)}</datalist>
<label>Type<select name=type>{options(extraction.TYPES, d['type'])}</select></label>
<label>Catégorie<select name=categorie>{options([c['nom'] for c in base.categories(b)], d['categorie'])}</select></label>
{boutons_membre(b, d['membre_id'])}
{champ('date_doc', 'Date du document', d['date_doc'], 'date')}
{champ('montant', 'Montant (€)', '' if d['montant'] is None else f"{d['montant']:.2f}", 'number', 'step=0.01')}
{champ('reference', 'Référence', d['reference'])}
<label>Notes<textarea name=notes rows=2>{e(d['notes'])}</textarea></label>
<button class=fort>Enregistrer</button></form>
<p><a href='/pdf/{doc_id}' download>Télécharger le PDF</a>{originaux}</p>
<div class=actions><a class='bouton second' href="/detection?doc={doc_id}">Relire automatiquement</a>{separer}<form method=post action=/doc/{doc_id}/ecarter onsubmit="return confirm('Retirer ce document ? La photo d’origine est conservée.')"><button>Ce n'est pas un document</button></form></div>
<details><summary>Texte reconnu</summary><pre>{e(d['texte'])}</pre></details></div></div>""")


class Serveur(BaseHTTPRequestHandler):
    timeout = 120                              # une connexion qui traîne ne garde pas son fil

    def log_message(self, *a):
        pass                                   # les recherches ne finissent pas dans un journal

    def _local(self) -> bool:
        """Refuse un site web qui tenterait de joindre ce serveur depuis le navigateur."""
        hote = self.headers.get("Host") or ""
        nom, _, port = hote.lower().rpartition(":")
        if port != str(self.server.server_port) or not ipaddress.ip_address(self.client_address[0]).is_private:
            return False
        if nom not in ("localhost", self.server.nom_local):
            try:                               # une adresse en chiffres, privée ; jamais un nom de domaine
                if not ipaddress.IPv4Address(nom).is_private:
                    return False
            except ValueError:
                return False
        return self.command == "GET" or urlparse(self.headers.get("Origin") or "").netloc == hote

    def _connecte(self) -> bool:
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "").get("session")
        except CookieError:
            return False
        return bool(c) and acces.session_valide(c.value)

    def _json(self, valeur: dict, code=200):
        self._repondre(json.dumps(valeur).encode(), "application/json", code)

    def _corps(self, maximum: int) -> bytes:
        taille = int(self.headers.get("Content-Length") or 0)
        if not 0 <= taille <= maximum:
            self.close_connection = True
            raise ValueError("Fichier trop lourd.")
        contenu = self.rfile.read(taille)
        if len(contenu) != taille:
            raise ValueError("Envoi interrompu.")
        return contenu

    def _connexion(self):
        try:
            mot = parse_qs(self._corps(2000).decode("utf-8", "replace")).get("mot", [""])[0]
            if not acces.verifier(mot):
                return self._repondre(connexion("Mot de passe incorrect."), code=401)
        except ValueError as err:
            return self._repondre(connexion(str(err)), code=429)
        self._aller("/", f"session={acces.ouvrir_session()}; HttpOnly; SameSite=Lax; Path=/; Max-Age={acces.DUREE_S}")

    def _envoi(self, lot: str, suite: str):
        b = base.ouvrir()
        try:
            if suite == "fin":
                doc, erreur = traitement.terminer_envoi(b, lot)
                return self._json({"doc": doc, "erreur": erreur})
            contenu = self._corps(ENVOI_MAX)
            self._json({"nouvelle": traitement.recevoir_envoi(b, lot, int(suite), contenu)})
        except (traitement.DejaEnCours, ValueError, OSError) as err:
            self._json({"erreur": str(err)}, 409)
        finally:
            b.close()

    def _repondre(self, corps: bytes | None, genre="text/html; charset=utf-8", code=200, nom=None):
        if corps is None:
            corps, code = page("Introuvable", "<p>Introuvable.</p>"), 404
        self.send_response(code)
        for cle, v in (("Content-Type", genre), ("Content-Length", str(len(corps))), ("Cache-Control", "no-store"),
                       ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin"),
                       ("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                        "img-src 'self' blob:; frame-ancestors 'self'; form-action 'self'"),
                       *([("Content-Disposition", "attachment; filename*=UTF-8''" + quote(nom))] if nom else [])):
            self.send_header(cle, v)
        self.end_headers()
        self.wfile.write(corps)

    def _aller(self, ou: str, cookie: str | None = None):
        self.send_response(303)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Location", ou)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self._local():
            return self._repondre(b"refus", "text/plain", 403)
        if not acces.defini():
            return self._repondre(page("Accès", "<p>Choisis d'abord un mot de passe sur le Mac : <code>./zp motdepasse</code></p>"), code=403)
        if not self._connecte():
            return self._repondre(connexion())
        u = urlparse(self.path)
        if u.path == "/ajouter":
            return self._repondre(page("Ajouter un document", AJOUTER))
        b = base.ouvrir()
        try:
            if u.path == "/":
                return self._repondre(accueil(b, parse_qs(u.query)))
            if u.path == "/detection":
                seul = parse_qs(u.query).get("doc", [""])[0]
                return self._repondre(detection(b, int(seul) if seul.isdigit() else None))
            if u.path == "/parametres":
                return self._repondre(parametres(b))
            if m := re.fullmatch(r"/doc/(\d+)", u.path):
                return self._repondre(detail(b, int(m[1])))
            if m := re.fullmatch(r"/doc/(\d+)/(lire|photos)", u.path):
                return self._repondre(lecture(b, int(m[1]), m[2]))
            fichier = nom = None
            if m := re.fullmatch(r"/page/(\d+)/(\d{1,3})", u.path):
                r = b.execute("SELECT pdf FROM documents WHERE id=?", (int(m[1]),)).fetchone()
                image = image_page(chemins.DOCUMENTS / r["pdf"], int(m[2])) if r else None
                return self._repondre(image, "image/jpeg") if image else self._repondre(None)
            if m := re.fullmatch(r"/pdf/(\d+)", u.path):
                r = b.execute("SELECT pdf FROM documents WHERE id=?", (int(m[1]),)).fetchone()
                fichier = chemins.DOCUMENTS / r["pdf"] if r else None
            elif m := re.fullmatch(r"/original/(\d+)/(\d+)", u.path):
                r = b.execute("SELECT fichier, d.pdf FROM photos p JOIN documents d ON d.id=p.doc_id WHERE doc_id=? AND page=?", (int(m[1]), int(m[2]))).fetchone()
                fichier = chemins.ORIGINAUX / r["fichier"] if r else None
                nom = r["pdf"].split("/")[-1].replace(".pdf", "-recu.pdf") if r else None
            if fichier and fichier.is_file():
                return self._repondre(fichier.read_bytes(), mimetypes.guess_type(fichier.name)[0] or "application/octet-stream", nom=(nom or fichier.name) if fichier.suffix == ".pdf" else None)
            self._repondre(None)
        finally:
            b.close()

    def do_POST(self):
        if not self._local():
            return self._repondre(b"refus", "text/plain", 403)
        if self.path == "/connexion" and acces.defini():
            return self._connexion()
        if not self._connecte():
            self.close_connection = True       # le corps n'est pas lu
            return self._repondre(connexion(), code=401)
        if m := re.fullmatch(r"/envoi/([0-9a-f]{32})/(\d{1,2}|fin)", self.path):
            return self._envoi(m[1], m[2])
        q = parse_qs(self._corps(100_000).decode("utf-8", "replace"), keep_blank_values=True)
        b = base.ouvrir()
        try:
            with traitement.verrou(attente_s=20):
                existe = lambda i: b.execute("SELECT 1 FROM documents WHERE id=?", (i,)).fetchone()
                if self.path == "/fusionner":
                    ids = [int(i) for i in q.get("id", []) if i.isdigit() and existe(int(i))]
                    if len(ids) < 2:
                        return self._aller("/")
                    # Dans l'ordre des prises de vue, pas celui de l'affichage.
                    ids.sort(key=lambda i: min(p["prise_le"] for p in traitement.photos_du(b, i)))
                    return self._aller(f"/doc/{traitement.fusionner(b, ids)}")
                if m := re.fullmatch(r"/parametres(?:/(\d+)(/retirer)?)?", self.path):
                    try:
                        if m[2]:
                            base.retirer_membre(b, int(m[1]))
                        else:
                            base.nommer_membre(b, q.get("nom", [""])[0], int(m[1]) if m[1] else None)
                    except ValueError as err:
                        return self._repondre(parametres(b, str(err)), code=409)
                    return self._aller("/parametres")
                if self.path == "/detection":
                    choix: dict[int, set[str]] = {}
                    for v in q.get("c", []):
                        if m := re.fullmatch(r"(\d+):(\w+)", v):
                            choix.setdefault(int(m[1]), set()).add(m[2])
                    return self._aller(f"/?maj={traitement.appliquer(b, choix)}")
                if m := re.fullmatch(r"/categories(?:/(\d+)(/retirer)?)?", self.path):
                    try:
                        if m[2]:
                            traitement.retirer_categorie(b, int(m[1]))
                        else:
                            traitement.ecrire_categorie(b, q.get("nom", [""])[0], q.get("mots", [""])[0], int(m[1]) if m[1] else None)
                    except ValueError as err:
                        return self._repondre(parametres(b, str(err)), code=409)
                    return self._aller("/parametres#categories")
                m = re.fullmatch(r"/doc/(\d+)(?:/(separer|ecarter))?", self.path)
                if not m or not existe(int(m[1])):
                    return self._repondre(None)
                doc_id = int(m[1])
                if m[2] == "separer":
                    traitement.separer(b, doc_id)
                    return self._aller("/")
                if m[2] == "ecarter":
                    traitement.ecarter(b, doc_id)
                    return self._aller("/")
                valeurs = self._valeurs(q)
                if valeurs["categorie"] not in {c["nom"] for c in base.categories(b)}:
                    raise ValueError("Cette catégorie n'existe plus.")
                if valeurs["membre_id"] and not b.execute("SELECT 1 FROM membres WHERE id=?", (valeurs["membre_id"],)).fetchone():
                    raise ValueError("Ce membre n'existe plus.")
                traitement.corriger(b, doc_id, valeurs)
                self._aller(f"/?ok={doc_id}")
        except (traitement.DejaEnCours, ValueError, RuntimeError) as err:
            self._repondre(page("Erreur", f"{RETOUR}<p class=verif>{e(err)}</p>"), code=409)
        finally:
            b.close()

    @staticmethod
    def _valeurs(q) -> dict:
        v = {c: q.get(c, [""])[0].strip() or None for c in ("type", "emetteur", "categorie", "date_doc", "montant", "reference", "membre_id", "notes")}
        if v["type"] not in extraction.TYPES:
            raise ValueError("Type inconnu.")
        if v["date_doc"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v["date_doc"]):
            raise ValueError("Date invalide.")
        v["montant"] = float(v["montant"].replace(",", ".")) if v["montant"] else None
        v["membre_id"] = int(v["membre_id"]) if v["membre_id"] else None
        return v


def nom_local() -> str:
    """Le nom du Mac sur le réseau de la maison (Bonjour)."""
    r = subprocess.run(["/usr/sbin/scutil", "--get", "LocalHostName"], capture_output=True, text=True)
    return (r.stdout.strip() or "localhost").lower() + (".local" if r.stdout.strip() else "")


def servir(port: int = PORT) -> None:
    serveur = ThreadingHTTPServer(("0.0.0.0", port), Serveur)
    serveur.nom_local = nom_local()
    print(f"Zéro papier : http://{serveur.nom_local}:{port}  (Ctrl-C pour arrêter)")
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass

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
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlparse

from . import acces, base, chemins, extraction, partage, traitement

PORT = 8765
ENVOI_MAX = 80 * 1024 * 1024
PDFTOPPM = shutil.which("pdftoppm") or "/opt/homebrew/bin/pdftoppm"
CSS = """
:root{color-scheme:light dark;--fond:#f7f6f3;--carte:#fff;--texte:#222;--doux:#666;--trait:#dedbd4;--accent:#1f5f8b;--alerte:#a14a00;--survol:#f0eee9}
@media(prefers-color-scheme:dark){:root{--fond:#1a1b1d;--carte:#25272a;--texte:#ececec;--doux:#a5a5a5;--trait:#3a3d41;--accent:#8cc4ec;--alerte:#f0a868;--survol:#2d3033}}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:var(--fond);color:var(--texte);font:14px/1.45 system-ui}
main{max-width:1400px;margin:auto;padding:10px 16px 24px}a{color:var(--accent)}h2{font-size:1.05rem;margin:18px 0 6px}p{margin:6px 0}
.ico{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;vertical-align:-3px}
input,select,textarea,button,.bouton{font:inherit;color:inherit;background:var(--carte);border:1px solid var(--trait);border-radius:6px;padding:4px 8px}
select{min-height:30px}#nouveau{min-width:0}#nouveau input{min-width:0}input[type=checkbox]{width:16px;height:16px;margin:0;accent-color:var(--accent);flex:none}
button,.bouton{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:30px;min-width:30px;cursor:pointer;text-decoration:none;white-space:nowrap}
.fort{background:var(--accent);color:var(--fond);border-color:var(--accent)}button:disabled{opacity:.45;cursor:default}
.bouton input[type=file]{position:absolute;opacity:0;width:1px;height:1px}:is(.bouton:focus-within,a:focus-visible,button:focus-visible){outline:2px solid var(--accent);outline-offset:1px}
header{display:flex;align-items:center;gap:4px;max-width:1400px;margin:auto;padding:10px 16px 0}header strong{margin-right:8px;font-size:1rem}header strong a{color:inherit;text-decoration:none}header .fin{margin-left:auto;display:flex;gap:4px}
header nav{display:flex;gap:2px}header nav a{display:inline-flex;align-items:center;gap:5px;padding:4px 9px;min-height:30px;border-radius:6px;color:var(--doux);text-decoration:none}header nav a[aria-current]{background:var(--carte);color:var(--texte);box-shadow:inset 0 0 0 1px var(--trait)}
.filtres{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0 0 8px}.filtres input[type=search]{flex:1 1 220px;min-width:0}.filtres select{max-width:11em}
.verif{color:var(--alerte)}.doux{color:var(--doux)}.point{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--alerte);margin-right:6px}
.tags{display:flex;flex-wrap:wrap;gap:4px;align-items:center}.ligne{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0}.ligne form{display:flex;gap:6px}
.tag{display:inline-flex;align-items:center;gap:5px;min-height:0;min-width:0;padding:1px 8px;border:1px solid var(--trait);border-radius:99px;background:var(--fond);color:var(--texte);font-size:.86rem;line-height:1.5;text-decoration:none;white-space:nowrap;max-width:15em;overflow:hidden;text-overflow:ellipsis}
.tag i{width:7px;height:7px;border-radius:50%;flex:none;background:hsl(var(--t) 60% 50%)}.tag .ico{width:12px;height:12px}
.tags.grands .tag{padding:3px 10px;background:var(--carte)}.tag:is([aria-pressed=true],.actif),.puce input:checked+span{background:var(--accent)!important;color:var(--fond);border-color:var(--accent)}
.puce{position:relative}.puce input{position:absolute;opacity:0;width:1px;height:1px}.puce span{cursor:pointer}.puce input:focus-visible+span{outline:2px solid var(--texte)}
table{width:100%;border-collapse:collapse;background:var(--carte);border:1px solid var(--trait)}th{text-align:left;font-weight:500;font-size:.82rem;color:var(--doux);background:var(--fond)}
th,td{padding:4px 8px;border-bottom:1px solid var(--trait)}tbody tr:hover{background:var(--survol)}tbody tr:has(.coche:checked){background:color-mix(in srgb,var(--accent) 14%,var(--carte))}
td.date,td.montant{white-space:nowrap;font-variant-numeric:tabular-nums}.montant{text-align:right}td.nom a{font-weight:500;color:inherit;text-decoration:none}td.nom a:hover{text-decoration:underline}
td.note{max-width:18em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--doux)}td.choix,th.choix{width:32px}
#selection{position:fixed;left:0;right:0;bottom:0;z-index:2;background:var(--carte);border-top:1px solid var(--trait);box-shadow:0 -4px 14px #0003;padding:8px 16px calc(8px + env(safe-area-inset-bottom))}
#selection>div{max-width:1368px;margin:auto}#selection .tags{max-height:92px;overflow:auto}body:has(#selection:not([hidden])) main{padding-bottom:190px}
.dossiers{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px;margin-top:10px}.dossiers a{display:block;padding:8px 10px;background:var(--carte);border:1px solid var(--trait);border-left:4px solid hsl(var(--t,0) var(--s,60%) 50%);border-radius:6px;color:inherit;text-decoration:none}
.dossiers a:hover{background:var(--survol)}.dossiers strong{display:flex;justify-content:space-between;gap:8px}.dossiers small{display:block;color:var(--doux);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fiche{display:grid;grid-template-columns:minmax(0,3fr) minmax(320px,2fr);gap:16px}.apercu img,.lecture img{aspect-ratio:auto 210/297}.apercu{display:block;max-height:82vh;overflow:auto}.apercu img{display:block;width:100%;border:1px solid var(--trait);border-radius:6px;background:#fff;margin-bottom:8px}
.membre{padding:5px 0;margin:0;border-top:1px solid var(--trait)}.membre input{width:11em}
.cat{border-top:1px solid var(--trait);padding:6px 0}.cat summary{cursor:pointer}.cat form{margin-top:8px}
form.champs{display:grid;grid-template-columns:1fr 1fr;gap:8px}form.champs label:not(.puce){display:block;font-size:.82rem;color:var(--doux)}form.champs label:not(.puce) :is(input,select,textarea){width:100%;color:var(--texte);font-size:14px;margin-top:2px;display:block}
form.champs :is(.large,fieldset){grid-column:1/-1}form.champs>button{justify-self:start}fieldset{border:0;padding:0;margin:0;min-width:0}legend{font-size:.82rem;color:var(--doux);padding:0;margin-bottom:3px}fieldset .tags{max-height:130px;overflow:auto;padding:2px}
.change{display:flex;gap:8px;align-items:flex-start;padding:3px 0}.change input{margin-top:2px}.change span{min-width:0;overflow-wrap:anywhere}
.barre{position:sticky;top:0;left:0;z-index:1;background:var(--fond);padding:8px 0;width:calc(100vw - 32px);max-width:1368px}.barre.bas{top:auto;bottom:0}
.lecture img{display:block;width:100%;margin-bottom:10px;background:#fff;cursor:zoom-in}.lecture.grand img{width:230%;cursor:zoom-out}
pre{white-space:pre-wrap;font-size:.8rem}
.pages{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}.pages img{height:120px;border-radius:6px;border:1px solid var(--trait);display:block}.pages button{width:100%;margin-top:4px}
tbody tr{cursor:pointer}tbody tr.vu{background:color-mix(in srgb,var(--accent) 9%,var(--carte))}tr.vu td.choix{box-shadow:inset 4px 0 var(--accent)}
#apercu{background:var(--carte);border:1px solid var(--trait);overflow:auto;overscroll-behavior:contain}#apercu .tete{position:sticky;top:0;left:0;z-index:1;display:flex;gap:6px;align-items:center;padding:6px 8px;background:var(--carte);border-bottom:1px solid var(--trait)}
#apercu .tete div{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#apercu img{display:block;width:100%;aspect-ratio:210/297;object-fit:contain;object-position:top;background:#fff;border-bottom:6px solid var(--fond);cursor:zoom-in}#apercu.grand img{width:200%;cursor:zoom-out}
@media(min-width:1000px){body:has(#apercu:not([hidden])) :is(main,header){max-width:none}.vue:has(#apercu:not([hidden])){display:grid;grid-template-columns:minmax(0,1fr) minmax(380px,40%);gap:12px;align-items:start}
#apercu{position:sticky;top:8px;height:calc(100vh - 16px);border-radius:6px}body:has(#selection:not([hidden])) #apercu{height:calc(100vh - 120px)}}
@media(min-width:1000px) and (max-width:1700px){.vue:has(#apercu:not([hidden])) :is(.categorie,.note){display:none}}
@media(max-width:999px){#apercu{position:fixed;inset:0;z-index:3;border:0;padding-bottom:env(safe-area-inset-bottom)}#apercu .tete{padding-top:calc(6px + env(safe-area-inset-top))}body:has(#apercu:not([hidden])){overflow:hidden}}
@media(pointer:coarse){input,select,textarea,form.champs label:not(.puce) :is(input,select,textarea){font-size:16px}input[type=checkbox]{width:20px;height:20px}button:not(.tag),.bouton,header nav a{min-height:36px;min-width:36px}.tags.grands .tag{padding:6px 12px}select{min-height:36px}}
@media(max-width:760px){main{padding:8px 10px 24px}header{padding:8px 10px 0}.barre{width:calc(100vw - 20px)}.fiche{grid-template-columns:1fr}.apercu{max-height:45vh}.filtres select{flex:1 1 28%;min-width:0;padding:4px}.dossiers{grid-template-columns:1fr 1fr}
.defile{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;margin-right:-10px;padding-right:10px}.defile .tag{flex:none}#selection{padding-left:10px;padding-right:10px}#nouveau{flex:1 1 0}#reunir:disabled{display:none}#nouveau input{width:100%}#selection .tags{flex-wrap:nowrap;max-height:none}#selection .tag{flex:none}body:has(#selection:not([hidden])) main{padding-bottom:150px}
table,thead,tbody{display:block}thead tr{display:flex;align-items:center;background:var(--fond);border-bottom:1px solid var(--trait)}thead th{display:none;border:0}thead th.choix{display:flex;width:auto;gap:8px}thead th.choix::after{content:"Tout sélectionner"}
tbody tr{display:flex;flex-wrap:wrap;align-items:center;gap:1px 8px;position:relative;padding:6px 8px 6px 40px;border-bottom:1px solid var(--trait)}tbody td{padding:0;border:0;font-size:.86rem;color:var(--doux)}td:empty,td.categorie,td:has(.tags:empty){display:none}
td.choix{position:absolute;left:0;top:0;width:40px;height:100%}td.choix label{display:flex;height:100%;padding:8px 0 0 10px}td.nom{order:-2;flex:0 1 calc(100% - 7em);min-width:0;font-size:.95rem;color:var(--texte)}td.montant{order:-1;flex:1;color:var(--texte)}td.note{max-width:100%}}
"""
# Tracés dessinés sur une grille de 24.
TRACES = {
    "plus": "M12 5v14M5 12h14", "tag": "M3 11V3h8l10 10-8 8zM7.5 7.5h.01", "liste": "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
    "reglages": "M4 7h9M19 7h1M4 17h1M11 17h9M13 7a3 3 0 1 0 6 0 3 3 0 1 0-6 0M5 17a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
    "chercher": "M4 11a7 7 0 1 0 14 0 7 7 0 1 0-14 0M16 16l5 5", "retour": "M19 12H5M11 6l-6 6 6 6", "haut": "M6 15l6-6 6 6", "bas": "M6 9l6 6 6-6", "croix": "M6 6l12 12M18 6L6 18",
    "coche": "M4 12l6 6L20 6", "telecharger": "M12 3v12M7 10l5 5 5-5M4 20h16", "corbeille": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
    "relire": "M20 11a8 8 0 1 0-2 6M20 5v6h-6", "crayon": "M4 20l1-5L16 4l4 4L9 19z", "reunir": "M4 4h9v9H4zM11 16v4h9v-9h-4",
    "separer": "M4 4h6v16H4zM14 4h6v16h-6z", "photo": "M3 7h4l2-3h6l2 3h4v13H3zM8.5 13a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0",
    "images": "M3 4h18v16H3zM3 17l6-6 5 5 3-3 4 4M15 8h.01", "fichier": "M6 2h8l5 5v15H6zM14 2v5h5M12 18v-6M9.5 14.5L12 12l2.5 2.5",
}


def ico(nom: str) -> str:
    return f'<svg class=ico viewBox="0 0 24 24" aria-hidden=true><path d="{TRACES[nom]}"/></svg>'


e = lambda v: html.escape("" if v is None else str(v))
RETOUR = f"<a class='bouton retour' href=/>{ico('retour')}Liste</a>"
# La liste retient son adresse (tag, filtres) ; les autres pages y ramènent.
SCRIPT_RETOUR = """<script>try{const v=sessionStorage.getItem('liste');if(v){document.querySelectorAll('a.retour').forEach(a=>a.href=v);document.querySelectorAll('input[name=retour]').forEach(i=>i.value=v)}}catch(x){}</script>"""


def page(titre: str, corps: str, actif: str = "", menu: bool = True) -> bytes:
    lien = lambda ou, nom, icone: f"<a href={ou}{' aria-current=page' if actif == ou else ''}>{ico(icone)}{nom}</a>"
    navigation = (f"<nav>{lien('/', 'Documents', 'liste')}{lien('/tags', 'Tags', 'tag')}</nav><span class=fin>"
                  f"<a class='bouton fort' href=/ajouter title='Ajouter un document' aria-label='Ajouter un document'>{ico('plus')}</a>"
                  f"<a class=bouton href=/parametres title='Paramètres' aria-label='Paramètres'>{ico('reglages')}</a></span>") if menu else ""
    return (f'<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Zéro papier">'
            f"<title>{e(titre)}</title><style>{CSS}</style><header><strong><a href='/'>Zéro papier</a></strong>{navigation}</header>"
            f"<main>{corps}</main>{'' if actif == '/' else SCRIPT_RETOUR}</html>").encode()


def euros(m) -> str:
    return "" if m is None else f"{m:,.2f} €".replace(",", " ").replace(".", ",")


def options(valeurs, choisi) -> str:
    return "".join(f"<option{' selected' if v == choisi else ''}>{e(v)}</option>" for v in valeurs)


def connexion(message="") -> bytes:
    return page("Connexion", f"""{f"<p class=verif>{e(message)}</p>" if message else ""}
<form method=post action=/connexion><label>Mot de passe<br><input type=password name=mot autocomplete=current-password autofocus required></label>
<button class=fort>Entrer</button></form>""", menu=False)


AJOUTER = RETOUR + f"""
<h2 id=titre>Nouveau document</h2>
<p class=doux id=aide>Photographie la première page. Tu pourras en ajouter d'autres avant d'envoyer.</p>
<div class=pages id=pages></div>
<div class=ligne><label class="bouton fort">{ico('photo')}<span id=prendre>Prendre une photo</span><input id=photo type=file accept="image/*" capture=environment></label>
<label class=bouton>{ico('images')}Choisir des photos<input id=choix type=file accept="image/*" multiple></label>
<label class=bouton id=zonepdf>{ico('fichier')}Importer des PDF<input id=pdf type=file accept="application/pdf,.pdf" multiple></label>
<button class=fort id=envoyer hidden></button></div><p id=etat role=status></p><ul id=recus></ul>
<a class="bouton fort" id=suite href=/ hidden>{ico('tag')}<span></span></a>
""" + """<script>
const $=i=>document.getElementById(i);let pages=[],lot=nouveau(),occupe=false;const ajoutes=new Set();
// Tout ce qui vient d'être ajouté, déjà coché dans la liste : un tag s'y met en un clic.
function suite(){const n=ajoutes.size,u='/?ids='+[...ajoutes].join(',');$('suite').hidden=!n;$('suite').href=u;$('suite').lastChild.textContent=n>1?'Voir et taguer les '+n+' documents':'Voir et taguer le document';return u}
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
$('pdf').onchange=async ev=>{const fichiers=[...ev.target.files];ev.target.value='';if(occupe||!fichiers.length)return;occupe=true;montrer();$('recus').replaceChildren();let ok=0,soucis=0;
 for(const [i,f] of fichiers.entries()){$('etat').textContent='Import du PDF '+(i+1)+' sur '+fichiers.length+'…';const li=document.createElement('li');li.textContent=f.name+' : ';
  try{const l=nouveau(),j=await poster('/envoi/'+l+'/0',f),fin=j.nouvelle?await poster('/envoi/'+l+'/fin'):{};
   const doc=fin.doc||j.doc;if(doc){const a=document.createElement('a');a.href='/doc/'+doc;a.textContent=fin.doc?'classé, voir':'déjà là, voir';li.append(a);ajoutes.add(doc)}
   if(fin.doc)ok++;else{soucis++;if(!doc)li.append(j.nouvelle?'reçu, mais non classé ('+(fin.erreur||'erreur')+')':'déjà reçu auparavant')}}
  catch(x){soucis++;li.append('refusé. '+x.message)}$('recus').append(li)}
 $('etat').textContent=ok+' PDF classé(s) sur '+fichiers.length+'.';occupe=false;montrer();const u=suite();if(!soucis)location=u};
$('envoyer').onclick=async()=>{occupe=true;montrer();try{let deja=0;
 for(const [i,p] of pages.entries()){if(!p.recue){$('etat').textContent='Envoi de la page '+(i+1)+' sur '+pages.length+'…';const j=await poster('/envoi/'+lot+'/'+i,p.f);p.recue=true;p.deja=!j.nouvelle}deja+=p.deja?1:0}
 $('etat').textContent='Classement en cours…';const fin=await poster('/envoi/'+lot+'/fin');
 const a=document.createElement('a');if(fin.doc){a.href='/doc/'+fin.doc;a.textContent='Voir le document';ajoutes.add(fin.doc);suite()}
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
    corbeille = f"<button title=Retirer aria-label=Retirer>{ico('corbeille')}</button>"
    blocs = ""
    for c in base.categories(b):
        titre = f"<summary>{e(c['nom'])} <span class=doux>· {c['nb']} document(s)</span></summary>"
        if c["cle"] == "Autre":
            blocs += f"<details class=cat>{titre}<p class=doux>Reçoit ce qui n'entre nulle part ailleurs. Ne se modifie pas.</p></details>"
            continue
        blocs += f"""<details class=cat>{titre}<form class=champs method=post action=/categories/{c['id']}>{champs(c)}<button class=fort>Enregistrer</button></form>
<form method=post action=/categories/{c['id']}/retirer onsubmit="return confirm('Retirer cette catégorie ? Ses documents passent dans Autre.')">{corbeille}</form></details>"""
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
    return "<fieldset><legend>Pour</legend><div class='tags grands'>" + "".join(
        f"<label class=puce><input type=radio name=membre_id value='{i}'{' checked' if i == (choisi or '') else ''}><span class=tag>{e(nom)}</span></label>"
        for i, nom in choix) + "</div></fieldset>"


def parametres(b, message="") -> bytes:
    lignes = "".join(f"""<div class="ligne membre"><form method=post action=/parametres/{m['id']}><input name=nom value="{e(m['nom'])}" maxlength=40 required aria-label="Prénom">
<button title=Renommer aria-label=Renommer>{ico('coche')}</button></form><form method=post action=/parametres/{m['id']}/retirer onsubmit="return confirm('Retirer ce membre ? Ses documents reviennent au foyer.')"><button title=Retirer aria-label=Retirer>{ico('corbeille')}</button></form>
<span class=doux>{m['nb']} document(s)</span></div>""" for m in base.membres(b))
    return page("Paramètres", f"""{RETOUR}{f"<p class=verif role=status>{e(message)}</p>" if message else ""}<h2>Détection automatique</h2>
<p class=doux>Relit tous les documents avec les règles, les membres et les mots-clés actuels. Tu verras les changements avant de les accepter.</p>
<a class=bouton href=/detection>{ico('relire')}Relancer sur tous les documents</a>
<h2>Membres de la famille</h2>
<p class=doux>Écris le prénom comme sur les documents : il sert à reconnaître à qui est une ordonnance ou un papier d'école. Sans membre, un document est au Foyer.</p>
{lignes or "<p>Aucun membre pour l'instant.</p>"}
<form class="ligne membre" method=post action=/parametres><input name=nom maxlength=40 required placeholder="Prénom" aria-label="Nouveau membre"><button class=fort title=Ajouter aria-label=Ajouter>{ico('plus')}</button></form>
{reglage_categories(b)}""")


def puce(t, plus="", icone="", href="") -> str:
    """Un tag, toujours de la même couleur."""
    return f"<a class='tag{plus}' style='--t:{t['id'] * 137 % 360}' href='{e(href or '/?tag=' + str(t['id']))}'><i></i>{e(t['nom'])}{icone}</a>"


SCRIPT_LISTE = """<script>
(()=>{const $=i=>document.getElementById(i),cases=[...document.querySelectorAll('.coche')],puces=$('puces');
try{const u=new URL(location);u.searchParams.delete('ok');u.searchParams.delete('maj');u.searchParams.delete('supprimes');document.querySelectorAll('input[name=retour]').forEach(i=>i.value=u.pathname+u.search);sessionStorage.setItem('liste',u.pathname+u.search)}catch(x){}
document.querySelectorAll('.filtres select').forEach(s=>s.onchange=()=>s.form.submit());
const choisies=()=>cases.filter(c=>c.checked).map(c=>c.closest('tr')),a=(tr,t)=>!!tr.querySelector('.tag[data-tag="'+t+'"]');
function maj(){const l=choisies(),n=l.length;$('selection').hidden=!n;$('nombre').textContent=n+(n>1?' documents':' document');$('reunir').disabled=n<2;
 if($('tout')){$('tout').checked=n===cases.length;$('tout').indeterminate=n>0&&n<cases.length}
 for(const p of puces.children)p.setAttribute('aria-pressed',n>0&&l.every(tr=>a(tr,p.dataset.tag)))}
function creer(genre,t){const p=document.createElement(genre);p.className='tag';p.dataset.tag=t.id;p.style.setProperty('--t',t.id*137%360);p.append(document.createElement('i'),t.nom);return p}
async function appliquer(corps,mettre){const l=choisies();if(!l.length)return;const q=new URLSearchParams(corps);q.set('mettre',mettre?1:0);l.forEach(tr=>q.append('id',tr.dataset.id));
 $('selection').inert=true;$('dit').textContent='';
 try{const r=await fetch('/tags/appliquer',{method:'POST',body:q});if(r.status===401){location.reload();return}const t=await r.json();if(!r.ok)throw Error(t.erreur);
  for(const tr of l){const c=tr.querySelector('.tags'),v=c.querySelector('[data-tag="'+t.id+'"]');if(mettre&&!v){const p=creer('a',t);p.href='/?tag='+t.id;c.append(p)}if(!mettre&&v)v.remove()}
  if(![...puces.children].some(p=>p.dataset.tag==t.id)){const p=creer('button',t);p.type='button';puces.prepend(p)}
  $('dit').textContent=(mettre?'✓ « '+t.nom+' » ajouté':'« '+t.nom+' » enlevé')}
 catch(x){$('dit').textContent='Échec : '+x.message}
 $('selection').inert=false;maj()}
puces.onclick=ev=>{const p=ev.target.closest('.tag');if(p)appliquer({tag:p.dataset.tag},p.getAttribute('aria-pressed')!=='true')};
$('nouveau').onsubmit=ev=>{ev.preventDefault();const i=ev.target.nom;if(i.value.trim())appliquer({nom:i.value},true).then(()=>{if(!$('dit').textContent.startsWith('Échec'))i.value=''})};
cases.forEach(c=>c.onchange=()=>{$('dit').textContent='';maj()});if($('tout'))$('tout').onchange=ev=>{cases.forEach(c=>c.checked=ev.target.checked);maj()};
$('vider').onclick=()=>{cases.forEach(c=>c.checked=false);maj()};
const jeter=quoi=>confirm('Supprimer définitivement '+quoi+' ? Le PDF et le fichier d’origine seront effacés du Mac.');
$('sel').onsubmit=ev=>{const n=choisies().length;if(ev.submitter&&ev.submitter.id!=='reunir'){if(!jeter(n>1?'ces '+n+' documents':'ce document'))ev.preventDefault();return}
 if(!confirm('Réunir ces '+choisies().length+' documents en un seul, page après page ?'))ev.preventDefault()};
addEventListener('pageshow',maj);maj();
// L'aperçu : à côté du tableau sur ordinateur, par-dessus sur téléphone.
const large=matchMedia('(min-width:1000px)'),lignes=[...document.querySelectorAll('tbody tr')],cote=$('apercu');let vu=null,attente;
const garder=v=>{try{v?sessionStorage.setItem('apercu',v):sessionStorage.removeItem('apercu')}catch(x){}};
function voir(tr){if(!tr)return;vu?.classList.remove('vu');vu=tr;tr.classList.add('vu');cote.hidden=false;garder(tr.dataset.id);tr.scrollIntoView({block:'nearest'});
 const i=lignes.indexOf(tr),n=+tr.dataset.pages;$('avant').disabled=!i;$('apres').disabled=i===lignes.length-1;$('ouvrir').href='/doc/'+tr.dataset.id;
 $('quoi').textContent=tr.querySelector('.nom a').textContent+(n>1?' · '+n+' pages':'');
 // Flèche gardée enfoncée : seule la dernière ligne charge ses pages.
 $('feuilles').replaceChildren();clearTimeout(attente);attente=setTimeout(()=>{cote.classList.remove('grand');cote.scrollTo(0,0);
  $('feuilles').replaceChildren(...Array.from({length:n},(_,k)=>{const im=new Image();im.loading='lazy';im.alt='Page '+(k+1);im.src='/page/'+tr.dataset.id+'/'+(k+1);return im}))},90)}
function fermer(){clearTimeout(attente);cote.hidden=true;$('feuilles').replaceChildren();vu?.classList.remove('vu');vu=null;garder()}
// Après une suppression, l'aperçu passe au document voisin.
$('jeter').onsubmit=ev=>{if(!jeter('« '+vu.querySelector('.nom a').textContent+' »'))return ev.preventDefault();ev.target.elements.id.value=vu.dataset.id;const i=lignes.indexOf(vu);garder((lignes[i+1]||lignes[i-1])?.dataset.id)};
const bouger=d=>voir(lignes[lignes.indexOf(vu)+d]);
$('avant').onclick=()=>bouger(-1);$('apres').onclick=()=>bouger(1);$('fermer').onclick=fermer;
$('sel').onclick=ev=>{const tr=ev.target.closest('tbody tr');if(!tr||ev.target.closest('.choix,.tag')||ev.metaKey||ev.ctrlKey||ev.shiftKey||String(getSelection()))return;
 if(ev.target.closest('a')){if(!large.matches)return;ev.preventDefault()}tr===vu?fermer():voir(tr)};
$('feuilles').onclick=ev=>{const im=ev.target;if(im.tagName!=='IMG')return;const r=im.getBoundingClientRect(),x=(ev.clientX-r.left)/r.width,y=(ev.clientY-r.top)/r.height;
 cote.classList.toggle('grand');const n=im.getBoundingClientRect(),c=cote.getBoundingClientRect();cote.scrollBy(n.left+x*n.width-c.left-c.width/2,n.top+y*n.height-c.top-c.height/2)};
addEventListener('keydown',ev=>{if(!vu||ev.metaKey||ev.ctrlKey||ev.altKey||ev.target.matches('input:not([type=checkbox]),select,textarea'))return;
 if(ev.key==='Escape')fermer();else if(ev.key==='ArrowDown'||ev.key==='ArrowUp'){ev.preventDefault();bouger(ev.key==='ArrowDown'?1:-1)}});
// Au retour de la fiche, l'aperçu est là où on l'avait laissé.
let dernier;try{dernier=sessionStorage.getItem('apercu')}catch(x){}
if(dernier&&large.matches)voir(lignes.find(tr=>tr.dataset.id===dernier))})();</script>"""
POINT = "<span class=point role=img aria-label='À vérifier' title='À vérifier'></span>"
FILTRES = ("q", "categorie", "membre", "annee", "verifier", "tag", "ids")


def accueil(b, q) -> bytes:
    un = lambda c: q.get(c, [""])[0]
    actuels = {c: q[c] for c in FILTRES if q.get(c)}
    adresse = lambda **change: "/?" + urlencode({c: v for c, v in {**actuels, **change}.items() if v}, doseq=True)
    tous = base.tags(b)
    par_id = {t["id"]: t for t in tous}
    choisis = [t for t in dict.fromkeys(int(v) for v in q.get("tag", []) if v.isdigit()) if t in par_id]
    sans_tag = "aucun" in q.get("tag", [])
    ids = [int(i) for i in un("ids").split(",")][:500] if re.fullmatch(r"\d{1,9}(,\d{1,9})*", un("ids")) else None
    docs = base.chercher(b, un("q"), un("categorie"), un("annee"), bool(un("verifier")), un("membre"), tags=choisis, sans_tag=sans_tag, ids=ids)
    leurs_tags = base.tags_des(b, [d["id"] for d in docs])
    annees = [r[0] for r in b.execute("SELECT DISTINCT substr(date_doc,1,4) a FROM documents WHERE a IS NOT NULL ORDER BY a DESC")]
    reste = b.execute("SELECT count(*) FROM documents WHERE a_verifier=1").fetchone()[0]
    rates = b.execute("SELECT count(*) FROM photos WHERE statut='recue' AND essais>0").fetchone()[0]

    dit = ""
    if un("maj").isdigit():
        dit += f"<p role=status>✓ {int(un('maj'))} document(s) mis à jour.</p>"
    if un("supprimes").isdigit():
        dit += f"<p role=status>✓ {int(un('supprimes'))} document(s) supprimé(s).</p>"
    if un("ok").isdigit() and (d := b.execute("SELECT * FROM documents WHERE id=?", (int(un("ok")),)).fetchone()):
        suivant = b.execute("SELECT id FROM documents WHERE a_verifier=1 ORDER BY id LIMIT 1").fetchone()
        dit += (f"<p class=ligne role=status><span>✓ Enregistré : <a href='/doc/{d['id']}'>{e(d['emetteur'] or 'Émetteur inconnu')} · {e(d['type'])}</a></span>"
                + (f"<a class=bouton href=/doc/{suivant['id']}>Vérifier le suivant ({reste})</a>" if suivant else "") + "</p>")
    if ids is not None:
        dit += "<p>Documents que tu viens d'ajouter, déjà cochés : touche un tag en bas pour le mettre sur tous.</p>"

    # Le chemin de tags : ceux qui filtrent, puis ceux qu'on trouve encore dans le résultat.
    compte: dict[int, int] = {}
    for liste in leurs_tags.values():
        for t in liste:
            compte[t["id"]] = compte.get(t["id"], 0) + 1
    rangee = [puce(par_id[t], " actif", ico("croix"), adresse(tag=[x for x in choisis if x != t])) for t in choisis]
    if sans_tag:
        rangee = [f"<a class='tag actif' href='{e(adresse(tag=[]))}'>Sans tag{ico('croix')}</a>"]
    rangee += [puce(par_id[t], "", f"<span class=doux>{n}</span>", adresse(tag=[*choisis, t]))
               for t, n in sorted(compte.items(), key=lambda x: -x[1]) if t not in choisis][:30]
    gerer = ""
    if len(choisis) == 1:
        t = par_id[choisis[0]]
        gerer = f"""<details><summary class=doux>{ico('crayon')} Modifier ce tag</summary><div class=ligne><form method=post action=/tags/{t['id']}><input name=nom value="{e(t['nom'])}" maxlength=40 required aria-label="Nom du tag"><button title=Renommer aria-label=Renommer>{ico('coche')}</button></form>
<form method=post action=/tags/{t['id']}/retirer onsubmit="return confirm('Supprimer ce tag ? Les documents restent.')"><button title="Supprimer le tag" aria-label="Supprimer le tag">{ico('corbeille')}</button></form></div></details>"""

    nb_pages = dict(b.execute("SELECT d.id, coalesce(d.pages, (SELECT count(*) FROM photos p WHERE p.doc_id=d.id)) FROM documents d").fetchall())
    lignes = "".join(
        f"<tr data-id={d['id']} data-pages={nb_pages.get(d['id'], 1)}><td class=choix><label><input type=checkbox class=coche name=id value={d['id']} autocomplete=off{' checked' if ids is not None else ''} aria-label='Sélectionner'></label></td>"
        f"<td class=date>{'/'.join(reversed(d['date_doc'].split('-'))) if d['date_doc'] else ''}</td>"
        f"<td class=nom>{POINT if d['a_verifier'] else ''}"
        f"<a href='/doc/{d['id']}'>{e(d['emetteur'] or 'Émetteur inconnu')}</a> <span class=doux>{e(d['type'])}</span></td>"
        f"<td class=categorie>{e(d['categorie'])}</td><td class=pour>{e(d['membre'] or 'Foyer')}</td>"
        f"<td><div class=tags>{''.join(puce(t).replace('<a ', '<a data-tag=' + str(t['id']) + ' ', 1) for t in leurs_tags.get(d['id'], []))}</div></td>"
        f"<td class=note title='{e(d['notes'])}'>{e(d['notes'])}</td><td class=montant>{euros(d['montant'])}</td></tr>" for d in docs)
    tableau = f"""<table><thead><tr><th class=choix><input type=checkbox id=tout autocomplete=off aria-label="Tout sélectionner"></th><th>Date</th><th>Document</th><th class=categorie>Catégorie</th><th>Pour</th><th>Tags</th><th class=note>Commentaire</th><th class=montant>Montant</th></tr></thead><tbody>{lignes}</tbody></table>""" if docs else "<p>Aucun document.</p>"
    membre = un("membre")
    caches = "".join(f"<input type=hidden name=tag value='{t}'>" for t in (["aucun"] if sans_tag else choisis)) + (f"<input type=hidden name=ids value='{un('ids')}'>" if ids is not None else "")
    return page("Zéro papier", f"""{dit}
<form class=filtres><input type=search name=q value="{e(un('q'))}" placeholder="Chercher un mot, un émetteur, une référence…" aria-label="Recherche"><button title=Chercher aria-label=Chercher>{ico('chercher')}</button>
<select name=categorie aria-label="Catégorie"><option value="">Catégorie</option>{options([c['nom'] for c in base.categories(b)], un('categorie'))}</select>
<select name=membre aria-label="Pour"><option value="">Pour</option><option value=foyer{' selected' if membre == 'foyer' else ''}>Foyer</option>{choix_membre(b, int(membre) if membre.isdigit() else None).split('</option>', 1)[1]}</select>
<select name=annee aria-label="Année"><option value="">Année</option>{options(annees, un('annee'))}</select>{caches}{'<input type=hidden name=verifier value=1>' if un('verifier') else ''}
<a class="tag{' actif' if un('verifier') else ''}" href="{e(adresse(verifier=[] if un('verifier') else ['1']))}"><span class=point style="margin:0"></span>À vérifier {reste}</a>
{f"<a class=tag href=/>{ico('croix')}Tout effacer</a>" if actuels else ""}<span class=doux>{len(docs)} document(s)</span></form>
<div class="tags grands defile" style="margin-bottom:8px">{''.join(rangee)}</div>{gerer}
{f"<p class=verif>{rates} photo(s) en échec : voir <code>./zp etat</code>.</p>" if rates else ""}
<div class=vue><form method=post action=/fusionner id=sel><input type=hidden name=retour value=/>{tableau}</form>
<aside id=apercu aria-label="Aperçu du document" hidden><div class=tete><button type=button id=avant title="Document précédent (↑)" aria-label="Document précédent">{ico('haut')}</button><button type=button id=apres title="Document suivant (↓)" aria-label="Document suivant">{ico('bas')}</button>
<div id=quoi role=status></div><a class=bouton id=ouvrir href=/>{ico('crayon')}Fiche</a><form method=post action=/supprimer id=jeter><input type=hidden name=retour value=/><input type=hidden name=id><button title="Supprimer ce document" aria-label="Supprimer ce document">{ico('corbeille')}</button></form><button type=button id=fermer title="Fermer (Échap)" aria-label="Fermer l'aperçu">{ico('croix')}</button></div><div id=feuilles></div></aside></div>
<section id=selection aria-label="Documents sélectionnés" hidden><div><div class=ligne style="margin-top:0"><button type=button id=vider title="Tout décocher" aria-label="Tout décocher">{ico('croix')}</button><strong id=nombre></strong>
<form id=nouveau><input name=nom maxlength=40 placeholder="Nouveau tag" aria-label="Nouveau tag" autocomplete=off size=12><button title="Créer et appliquer" aria-label="Créer et appliquer">{ico('plus')}</button></form>
<button id=reunir form=sel title="Réunir en un seul document">{ico('reunir')}Réunir</button><button form=sel formaction=/supprimer title="Supprimer les documents cochés" aria-label="Supprimer les documents cochés">{ico('corbeille')}</button><span id=dit role=status class=doux></span></div>
<div class="tags grands" id=puces>{''.join(f"<button type=button class=tag data-tag={t['id']} style='--t:{t['id'] * 137 % 360}'><i></i>{e(t['nom'])}</button>" for t in tous)}</div></div></section>{SCRIPT_LISTE}""", actif="/")


def page_tags(b, message="") -> bytes:
    """Les tags comme des dossiers ; un document peut être dans plusieurs."""
    emetteurs: dict[int, list[str]] = {}
    for r in b.execute("SELECT l.tag_id, d.emetteur, count(*) n FROM documents_tags l JOIN documents d ON d.id=l.doc_id "
                       "WHERE d.emetteur IS NOT NULL GROUP BY 1, 2 ORDER BY n DESC"):
        emetteurs.setdefault(r["tag_id"], []).append(r["emetteur"])
    sans = b.execute("SELECT count(*) FROM documents d WHERE NOT EXISTS(SELECT 1 FROM documents_tags l WHERE l.doc_id=d.id)").fetchone()[0]
    tuiles = "".join(f"<a href='/?tag={t['id']}' style='--t:{t['id'] * 137 % 360}'><strong><span>{e(t['nom'])}</span><span class=doux>{t['nb']}</span></strong>"
                     f"<small>{e(', '.join(emetteurs.get(t['id'], [])[:3])) or '&nbsp;'}</small></a>" for t in base.tags(b))
    return page("Tags", f"""{f"<p class=verif role=status>{e(message)}</p>" if message else ""}
<form class=ligne method=post action=/tags><input name=nom maxlength=40 required placeholder="Nouveau tag" aria-label="Nouveau tag"><button class=fort title=Créer aria-label=Créer>{ico('plus')}</button>
<span class=doux>Ouvre un tag pour voir ses documents, puis touche d'autres tags pour affiner.</span></form>
<div class=dossiers>{tuiles}<a href='/?tag=aucun' style='--s:0%'><strong><span>Sans tag</span><span class=doux>{sans}</span></strong><small>À ranger, si tu veux</small></a></div>""", actif="/tags")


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
    return page("Lecture", f"""<div class=barre><a class=bouton href=/doc/{doc_id}>{ico('retour')}Retour à la fiche</a></div>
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
    originaux = "".join(f"<a class=bouton href='/original/{doc_id}/{p['page']}' download>{ico('telecharger')}PDF reçu</a>" for p in recus)
    if len(recus) < len(photos):
        originaux += f"<a class=bouton href=/doc/{doc_id}/photos>{ico('photo')}Photo d'origine</a>"
    champ = lambda nom, lib, val, genre="text", plus="", classe="": f"<label class='{classe}'>{lib}<input type={genre} name={nom} value=\"{e(val)}\" {plus}></label>"
    connus = [r[0] for r in b.execute("SELECT DISTINCT emetteur FROM documents WHERE emetteur IS NOT NULL ORDER BY 1")]
    retour = "<input type=hidden name=retour value=/>"
    separer = f"<form method=post action=/doc/{doc_id}/separer>{retour}<button>{ico('separer')}Séparer les fichiers réunis</button></form>" if len(photos) > 1 else ""
    siens = {t["id"] for t in base.tags_des(b, [doc_id]).get(doc_id, [])}
    puces = "".join(f"<label class=puce><input type=checkbox name=tag value={t['id']}{' checked' if t['id'] in siens else ''}><span class=tag style='--t:{t['id'] * 137 % 360}'><i></i>{e(t['nom'])}</span></label>"
                    for t in sorted(base.tags(b), key=lambda t: t["id"] not in siens))
    return page(d["emetteur"] or "Document", f"""<div class=ligne style="margin-top:0">{RETOUR}
<a class=bouton href='/pdf/{doc_id}' download>{ico('telecharger')}PDF</a>{originaux}
<a class=bouton href="/detection?doc={doc_id}" title="Relancer la détection automatique">{ico('relire')}Relire</a>{separer}
<form method=post action=/supprimer onsubmit="return confirm('Supprimer définitivement ce document ? Le PDF et le fichier d’origine seront effacés du Mac.')">{retour}<input type=hidden name=id value={doc_id}><button title="Supprimer ce document" aria-label="Supprimer ce document">{ico('corbeille')}</button></form></div>
<div class=fiche><div><a class=apercu href=/doc/{doc_id}/lire aria-label="Lire le document en grand">{apercu}</a>
<p class=doux>{apercu.count('<img')} page(s) · touche le document pour le lire en grand</p></div><div>
{"<p class=verif>À vérifier : certaines informations n'ont pas été trouvées.</p>" if d['a_verifier'] else ""}
<form class=champs method=post action=/doc/{doc_id}>{retour}
{champ('emetteur', 'Émetteur', d['emetteur'], plus='list=connus', classe='large')}<datalist id=connus>{''.join(f'<option value="{e(c)}">' for c in connus)}</datalist>
<label>Type<select name=type>{options(extraction.TYPES, d['type'])}</select></label>
<label>Catégorie<select name=categorie>{options([c['nom'] for c in base.categories(b)], d['categorie'])}</select></label>
{boutons_membre(b, d['membre_id'])}
<fieldset><legend>Tags</legend><div class="tags grands">{puces}<input name=nouveaux maxlength=200 placeholder="Nouveau tag" aria-label="Nouveaux tags, séparés par des virgules" autocomplete=off size=12></div></fieldset>
{champ('date_doc', 'Date', d['date_doc'], 'date')}
{champ('montant', 'Montant (€)', '' if d['montant'] is None else f"{d['montant']:.2f}", 'number', 'step=0.01')}
{champ('reference', 'Référence', d['reference'], classe='large')}
<label class=large>Commentaire<textarea name=notes rows=2>{e(d['notes'])}</textarea></label>
<button class=fort>{ico('coche')}Enregistrer</button></form>
<details style="margin-top:12px"><summary class=doux>Texte reconnu</summary><pre>{e(d['texte'])}</pre></details></div></div>""")


def adresse_liste(retour: str, **plus) -> str:
    """La liste d'où l'on vient. Jamais une adresse extérieure."""
    m = re.fullmatch(r"/(?:\?([\w=&%.,+*~-]*))?", retour, re.ASCII)
    valeurs = {c: v for c, v in parse_qs(m[1] or "").items() if c in FILTRES} if m else {}
    suite = urlencode({**valeurs, **plus}, doseq=True)
    return "/?" + suite if suite else "/"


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
            nouvelle = traitement.recevoir_envoi(b, lot, int(suite), contenu)
            self._json({"nouvelle": nouvelle, "doc": None if nouvelle else traitement.deja_classe(b, contenu)})
        except (traitement.DejaEnCours, ValueError, OSError) as err:
            self._json({"erreur": str(err)}, 409)
        finally:
            b.close()

    def _taguer(self, b, q):
        """Un tag sur toute la sélection ; la page se met à jour sans se recharger."""
        try:
            ids = [int(i) for i in q.get("id", []) if i.isdigit()]
            with traitement.verrou(attente_s=20):
                tag = q.get("tag", [""])[0]
                tag_id = int(tag) if tag.isdigit() else base.creer_tag(b, q.get("nom", [""])[0])
                t = b.execute("SELECT id, nom FROM tags WHERE id=?", (tag_id,)).fetchone()
                if not t:
                    raise ValueError("Ce tag n'existe plus.")
                base.taguer(b, ids, tag_id, q.get("mettre", ["1"])[0] == "1")
            self._json(dict(t))
        except (traitement.DejaEnCours, ValueError) as err:
            self._json({"erreur": str(err)}, 409)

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
        try:
            self.end_headers()
            self.wfile.write(corps)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True       # page quittée avant la fin du chargement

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
            if u.path == "/tags":
                return self._repondre(page_tags(b))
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
            if self.path == "/tags/appliquer":
                return self._taguer(b, q)
            retour = q.get("retour", ["/"])[0]
            with traitement.verrou(attente_s=20):
                existe = lambda i: b.execute("SELECT 1 FROM documents WHERE id=?", (i,)).fetchone()
                if self.path == "/fusionner":
                    ids = [int(i) for i in q.get("id", []) if i.isdigit() and existe(int(i))]
                    if len(ids) < 2:
                        return self._aller("/")
                    # Dans l'ordre des prises de vue, pas celui de l'affichage.
                    ids.sort(key=lambda i: min(p["prise_le"] for p in traitement.photos_du(b, i)))
                    return self._aller(f"/doc/{traitement.fusionner(b, ids)}")
                if self.path == "/supprimer":
                    n = traitement.supprimer(b, [int(i) for i in q.get("id", []) if i.isdigit()])
                    return self._aller(adresse_liste(retour, supprimes=n))
                if m := re.fullmatch(r"/parametres(?:/(\d+)(/retirer)?)?", self.path):
                    try:
                        if m[2]:
                            base.retirer_membre(b, int(m[1]))
                        else:
                            base.nommer_membre(b, q.get("nom", [""])[0], int(m[1]) if m[1] else None)
                    except ValueError as err:
                        return self._repondre(parametres(b, str(err)), code=409)
                    return self._aller("/parametres")
                if m := re.fullmatch(r"/tags(?:/(\d+)(/retirer)?)?", self.path):
                    try:
                        if m[2]:
                            base.retirer_tag(b, int(m[1]))
                            return self._aller("/tags")
                        if m[1]:
                            base.renommer_tag(b, int(m[1]), q.get("nom", [""])[0])
                            return self._aller(f"/?tag={m[1]}")
                        base.creer_tag(b, q.get("nom", [""])[0])
                        b.commit()
                    except ValueError as err:
                        return self._repondre(page_tags(b, str(err)), code=409)
                    return self._aller("/tags")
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
                m = re.fullmatch(r"/doc/(\d+)(?:/(separer))?", self.path)
                if not m or not existe(int(m[1])):
                    return self._repondre(None)
                doc_id = int(m[1])
                if m[2] == "separer":
                    traitement.separer(b, doc_id)
                    return self._aller(adresse_liste(retour))
                valeurs = self._valeurs(q)
                if valeurs["categorie"] not in {c["nom"] for c in base.categories(b)}:
                    raise ValueError("Cette catégorie n'existe plus.")
                if valeurs["membre_id"] and not b.execute("SELECT 1 FROM membres WHERE id=?", (valeurs["membre_id"],)).fetchone():
                    raise ValueError("Ce membre n'existe plus.")
                nouveaux = {base.creer_tag(b, n) for n in q.get("nouveaux", [""])[0].split(",") if n.strip()}
                traitement.corriger(b, doc_id, valeurs)
                base.definir_tags(b, doc_id, nouveaux | {int(t) for t in q.get("tag", []) if t.isdigit()})
                self._aller(adresse_liste(retour, ok=doc_id))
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


def _effacer_partages() -> None:
    while True:
        try:
            with traitement.verrou(attente_s=60):
                partage.purger()
        except (traitement.DejaEnCours, OSError, ValueError) as err:
            print(f"Copies iCloud non effacées, nouvel essai plus tard : {type(err).__name__}")
        time.sleep(15 * 60)


def servir(port: int = PORT) -> None:
    serveur = ThreadingHTTPServer(("0.0.0.0", port), Serveur)
    serveur.nom_local = nom_local()
    print(f"Zéro papier : http://{serveur.nom_local}:{port}  (Ctrl-C pour arrêter)")
    threading.Thread(target=_effacer_partages, daemon=True).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass

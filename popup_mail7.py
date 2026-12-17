"""
popup_mail7.py — Pop-up de décembre 2026 : mise à jour du mail 7 (« Dernier jour ») le samedi soir

Demandé par Samuel le 17/12/2026 : le samedi 19 décembre à partir de 19h30, quand le pop-up a fermé,
le brouillon Klaviyo du mail 7 reçoit
  - la liste de ce qu'il reste : les modèles de l'offre (modèle : coloris, sans pointures) et la braderie
    (modèle et coloris, avec les pointures), d'après le stock total Shopify (les ventes du pop-up passent
    par Shopify POS et en sont déduites) ;
  - les mêmes précisions que les mails 4b, 5 et 6 (braderie hors remise et ceinture, ni échange ni
    retour ni retrait de commande en ligne, modèle équivalent et envoi gratuit).
Le mail reste en brouillon : ni destinataires, ni programmation ne changent. Samuel est prévenu par mail
(depuis hello@). Une seule exécution (fichier témoin à côté de la base) ; un passage introuvable n'est
jamais forcé, il est signalé dans le mail.
"""

import html
import json
import os
import re
from datetime import datetime

import pytz
import requests

import avoirs
import database
import gmail as gmail_helper

PARIS = pytz.timezone("Europe/Paris")
RUN_AT = PARIS.localize(datetime(2026, 12, 19, 19, 30))
CAMPAIGN_ID = "01M7N3GZST039DDF0SSF7WA2E6"
CAMPAIGN_URL = f"https://www.klaviyo.com/campaign/{CAMPAIGN_ID}/edit"
SAMUEL_EMAIL = "samuel@maxsauveur.com"
KLAVIYO = "https://a.klaviyo.com/api"
DONE_FILE = os.path.join(os.path.dirname(os.path.abspath(database.DB_PATH)), "popup_mail7.done")

# What left for the pop-up (« Préparation SSL », stock of 13/12/2026): Shopify product and sizes.
OFFER = [
    ('Blucher', [('cuir noir', 'Blucher - Chaussures Derby Cuir Noir', ['40', '41', '41.5', '42', '42.5', '43', '44', '44.5', '45']), ('cuir marron', 'Blucher - Chaussures Derby Cuir Marron', ['40', '41', '41.5', '42', '42.5', '43', '44', '45'])]),
    ('Brogues', [('cuir noir', 'Brogues - Chaussures Derby Cuir Noir', ['40', '41.5', '42', '43', '43.5', '44']), ('cuir marron', 'Brogues - Chaussures Derby Cuir Marron', ['40', '41', '41.5', '42', '42.5', '43', '43.5', '44', '45']), ('cuir bordeaux', 'Brogues - Chaussures Derby Cuir Bordeaux', ['40', '42', '42.5', '43', '44', '45']), ('grainé noir', 'Brogues - Chaussures Derby Cuir Grainé Noir', ['41', '41.5', '42', '43', '44', '45']), ('grainé bordeaux', 'Brogues - Chaussures Derby Cuir Grainé Bordeaux', ['40', '41', '41.5', '42', '42.5', '43', '44', '45'])]),
    ('Chelsea Chapman', [('cuir noir', 'Chelsea Chapman - Chaussures Boots Cuir Noir', ['43', '44'])]),
    ('Deck', [('cuir marron', 'Deck - Chaussures Bateau Cuir Marron', ['40', '41', '42', '42.5', '43', '44', '45']), ('cuir bordeaux', 'Deck - Chaussures Bateau Cuir Bordeaux', ['40', '41', '41.5', '42', '43', '44', '45']), ('grainé noir', 'Deck - Chaussures Bateau Cuir Grainé Noir', ['42', '43', '44'])]),
    ('Paul', [('cuir noir', 'Paul - Chaussures Mocassin Cuir Noir', ['39', '40', '41', '41.5', '42', '42.5', '43', '43.5', '44', '45']), ('cuir marron', 'Paul - Chaussures Mocassin Cuir Marron', ['40', '41', '41.5', '42', '42.5', '43', '44', '45']), ('cuir bordeaux', 'Paul - Chaussures Mocassin Cuir Bordeaux', ['41', '41.5', '42', '43', '44']), ('grainé noir', 'Paul - Chaussures Mocassin Cuir Grainé Noir', ['41', '41.5', '42', '42.5', '43', '44', '45']), ('grainé marron', 'Paul - Chaussures Mocassin Cuir Grainé Marron', ['40', '41', '41.5', '42', '42.5', '43', '44', '45'])]),
    ('Penny Loafer', [('cuir noir', 'Penny Loafer - Chaussures Mocassin Cuir Noir', ['40', '41', '41.5', '42', '42.5', '43', '44', '45']), ('cuir marron', 'Penny Loafer - Chaussures Mocassin Cuir Marron', ['40', '41', '41.5', '42', '42.5', '43', '44', '45']), ('cuir bordeaux', 'Penny Loafer - Chaussures Mocassin Cuir Bordeaux', ['40', '41', '41.5', '42', '42.5', '43', '44', '45'])]),
    ('Powell', [('cuir noir', 'Powell - Chaussures Boots Cuir Noir', ['40', '41', '43', '43.5']), ('grainé marron', 'Powell - Chaussures Boots Cuir Grainé Marron', ['42', '43', '44', '45']), ('daim suède taupe', 'Powell - Chaussures Boots Daim Suede Taupe', ['41', '42', '43', '43.5', '44', '45'])]),
    ('Springsteen', [('daim beige', 'Springsteen - Chaussures Boots Daim Beige', ['40', '41', '41.5', '42.5', '43', '44'])]),
    ('Wayne', [('cuir noir', 'Wayne - Chaussures Boots Cuir Noir', ['40', '41', '41.5', '42', '42.5', '43', '44', '45']), ('cuir bordeaux', 'Wayne - Chaussures Boots Cuir Bordeaux', ['40', '41', '42', '43', '44'])]),
    ('Wico', [('grainé noir', 'Wico - Chaussures Boots Mocassin Cuir Grainé Noir', ['42', '43', '44', '45']), ('veau velours chocolat', 'Wico - Chaussures Boots Mocassin Veau Velours Chocolat', ['40', '41', '42', '43', '44', '45'])]),
    ('Wood', [('cuir noir', 'Wood - Chaussures Derby Golf Cuir Noir', ['42', '43', '44', '44.5']), ('cuir marron', 'Wood - Chaussures Derby Golf Cuir Marron', ['44'])]),
]
CLEARANCE = [
    ('Brogues cuir gras marron', 'Brogues - Chaussures Derby Cuir Gras Marron', ['41', '42', '42.5', '43', '44', '45']),
    ('Brogues daim marron noisette', 'Brogues - Chaussures Derby Daim Marron Noisette', ['43', '44']),
    ('Deck pony vache marron et crème', 'Deck - Chaussures Bateau Cuir Pony Vache Marron et Crème', ['40', '41', '46']),
    ('Horsebit Loafer cuir noir', 'Horsebit Loafer - Chaussures Mocassin à Mors Cuir Noir', ['45']),
    ('Logger Boots cuir bordeaux/taupe', 'Logger Boots - Chaussures Work Boots Cuir Bordeaux/Taupe', ['42']),
    ('Miller grainé marron et suède taupe', 'Miller - Chaussures Boots Cuir Grainé Marron et Suede Taupe', ['41', '43']),
    ('Moc Jagger cuir noir', 'Le Moc Jagger - Chaussures Mocassin Cuir Noir', ['37']),
    ('Moc Jagger pony marron', 'Le Moc Jagger - Chaussures Mocassin Cuir Pony Marron', ['39', '40', '41', '43']),
    ('Paul daim léopard', 'Paul - Chaussures Mocassin Daim Léopard', ['40']),
    ('Paul pony vache marron noir', 'Paul - Chaussures Mocassin Cuir Pony Vache Marron Noir', ['42.5', '43']),
    ('Penny Loafer noir et blanc', 'Penny Loafer - Chaussures Mocassin Cuir Noir et Blanc', ['44']),
    ('Plain Toe daim cognac', 'Plain Toe - Chaussures Boots Daim Cognac', ['43', '44']),
    ('Slipper grainé bordeaux', 'Slipper - Chaussures Cuir Grainé Bordeaux', ['43']),
    ('Springsteen cuir gras marron', 'Springsteen - Chaussures Boots Cuir Gras Marron', ['42', '43']),
    ('Springsteen cuir marron', 'Springsteen - Chaussures Boots Cuir Marron', ['43']),
]

RED = '<span style="color: rgb(250, 0, 0);"><strong style="font-weight: 700;">{}</strong></span>'
BOLD = '<strong style="font-weight: 700;">{}</strong>'
SP = r"(?:\s|&nbsp;|\xa0)+"   # Klaviyo's editor writes some spaces as &nbsp;

# (description, pattern in the mail as Samuel left it, replacement)
EDITS = [
    ("ta phrase « une paire/ceinture » réécrite",
     r"<p>(?:<span[^>]*>)?(?:<strong[^>]*>)?C'est peut-être votre dernière chance pour venir essayer une paire/ceinture"
     + SP + r"Max Sauveur\.(?:</strong>)?(?:</span>)?</p>",
     "<p>C'est peut-être votre dernière chance de venir essayer une paire ou une ceinture Max Sauveur.</p>"),
    ("la braderie hors remise et ceinture",
     r"(150 €" + SP + r"de remise sur n'importe quelle autre ceinture\.(?:</p>)?</li></ul>)",
     r"\1<p>La remise et la ceinture ne s'appliquent pas aux paires en braderie, dont le prix est déjà cassé.</p>"),
    ("le rappel sur les échanges, retours et retraits",
     r"(</ul>)(<p>À tout à l'heure,</p>)",
     r"\1<p>Et pour rappel : on ne pourra ni échanger ni reprendre une paire commandée en ligne, ni vous remettre "
     r"une commande sur place (les stocks du site et ceux du pop-up sont séparés).</p>\2"),
    ("le P.S. (modèle équivalent, envoi gratuit)",
     r"P\.S\." + SP + r":" + SP + r"Votre pointure n'est plus là \?" + SP
     + r"On passe la commande ensemble sur place, avec la remise et votre ceinture\.",
     "P.S. : Votre pointure n'est plus là ? Vous essayez un modèle équivalent, on passe la commande ensemble sur "
     "place, avec la remise et votre ceinture... et on vous envoie la paire gratuitement."),
]
PLACEHOLDER = (r"<p>(?:<span[^>]*>)?(?:<strong[^>]*>)?\[Sam" + SP + r":" + SP
               + r"ce qu'il reste dans les cartons\.\](?:</strong>)?(?:</span>)?</p>")


def _headers():
    return {"Authorization": f"Klaviyo-API-Key {os.getenv('KLAVIYO_API_KEY', '')}", "revision": "2026-04-15",
            "accept": "application/json", "content-type": "application/json"}


def _template():
    h = _headers()
    campaign = requests.get(f"{KLAVIYO}/campaigns/{CAMPAIGN_ID}", headers=h, timeout=30).json()["data"]["attributes"]
    msg = requests.get(f"{KLAVIYO}/campaigns/{CAMPAIGN_ID}/campaign-messages/", headers=h, timeout=30).json()["data"][0]
    tid = requests.get(f"{KLAVIYO}/campaign-messages/{msg['id']}/relationships/template/", headers=h, timeout=30).json()["data"]["id"]
    tpl = requests.get(f"{KLAVIYO}/templates/{tid}/?additional-fields[template]=definition", headers=h, timeout=30).json()["data"]["attributes"]
    return campaign, tid, tpl


def _stock():
    """Units available per « Titre - pointure », all locations (the pop-up sells through Shopify POS)."""
    stock, after = {}, None
    while True:
        page = avoirs._gql("""query($a: String) { products(first: 100, after: $a) {
            pageInfo { hasNextPage endCursor } nodes { title variants(first: 50) { nodes { title inventoryQuantity } } } } }""",
                           {"a": after})["products"]
        for p in page["nodes"]:
            for v in p["variants"]["nodes"]:
                stock[f"{p['title']} - {v['title'].replace(',', '.')}"] = v["inventoryQuantity"] or 0
        if not page["pageInfo"]["hasNextPage"]:
            return stock
        after = page["pageInfo"]["endCursor"]


def _size(s):
    return s.replace(".", ",")


def build_list(stock):
    """The list that replaces « [Sam : ce qu'il reste dans les cartons.] », and its counts."""
    offer = []
    for model, colours in OFFER:
        left = [c for c, title, sizes in colours if any(stock.get(f"{title} - {s}", 0) > 0 for s in sizes)]
        if left:
            offer.append((model, ", ".join(left)))
    clearance = []
    for label, title, sizes in CLEARANCE:
        left = [s for s in sizes if stock.get(f"{title} - {s}", 0) > 0]
        if left:
            clearance.append((label, ", ".join(_size(s) for s in left)))
    parts = [f"<p>{RED.format('Ce qu’il reste dans les cartons pour aujourd’hui :'.replace('’', chr(39)))}</p>"]
    if offer:
        parts.append(f"<p>{BOLD.format('Avec la remise et la ceinture :')}</p>")
        parts.append("<ul>" + "".join(f"<li><p>{BOLD.format(m)} : {c}</p></li>" for m, c in offer) + "</ul>")
    if clearance:
        parts.append(f"<p>{BOLD.format('En braderie, les dernières pointures :')}</p>")
        parts.append("<ul>" + "".join(f"<li><p>{BOLD.format(l)} : {s}</p></li>" for l, s in clearance) + "</ul>")
    else:
        parts.append("<p>En braderie, toutes les paires sont parties.</p>")
    return "".join(parts), offer, clearance


def prepare(stock=None):
    """Everything the run would write, without writing: (definition, notes, offer, clearance, campaign)."""
    campaign, tid, tpl = _template()
    definition = tpl["definition"]
    notes = []
    if campaign["status"] != "Draft":
        notes.append(f"le mail 7 n'est plus un brouillon ({campaign['status']}) : je n'y ai pas touché")
        return None, tid, notes, [], [], campaign
    blocks = [b for row in definition["body"]["sections"][0]["rows"] for col in row["columns"] for b in col["blocks"]
              if isinstance((b.get("data") or {}).get("content"), str)]
    html_list, offer, clearance = build_list(stock if stock is not None else _stock())
    done = {name: False for name, _, _ in EDITS}
    placed = False
    for b in blocks:
        content = b["data"]["content"]
        for name, pattern, repl in EDITS:
            if not done[name] and re.search(pattern, content):
                content, done[name] = re.sub(pattern, repl, content, count=1), True
        if not placed and re.search(PLACEHOLDER, content):
            content, placed = re.sub(PLACEHOLDER, lambda m: html_list, content, count=1), True
        b["data"]["content"] = content
    if not placed:
        notes.append("je n'ai pas trouvé « [Sam : ce qu'il reste dans les cartons.] » : la liste n'est PAS dans le mail")
    notes += [f"passage introuvable, non modifié : {name}" for name, ok in done.items() if not ok]
    return definition, tid, notes, offer, clearance, campaign


def _mail(subject, body):
    gmail_helper.send_email(gmail_helper.get_gmail_service(), SAMUEL_EMAIL, subject, body)


def run():
    """Scheduler job, Saturday 19 December 2026 at 19:30 (Paris), once."""
    if os.path.exists(DONE_FILE) or datetime.now(PARIS) < RUN_AT:
        return
    open(DONE_FILE, "w").write(datetime.now(PARIS).isoformat())
    try:
        definition, tid, notes, offer, clearance, campaign = prepare()
        if definition is not None:
            r = requests.patch(f"{KLAVIYO}/templates/{tid}/", headers=_headers(), timeout=30,
                               json={"data": {"type": "template", "id": tid, "attributes": {"definition": definition}}})
            r.raise_for_status()
            after = requests.get(f"{KLAVIYO}/campaigns/{CAMPAIGN_ID}", headers=_headers(), timeout=30).json()["data"]["attributes"]
            if after["status"] != "Draft":
                notes.append(f"statut inattendu après modification : {after['status']}")
        lines = [f"- {m} : {c}" for m, c in offer] or ["- (plus rien en stock)"]
        brad = [f"- {l} : {s}" for l, s in clearance] or ["- (toutes parties)"]
        body = f"""Bonjour Sam,

{"Le mail 7 « Dernier jour du pop-up » est à jour dans Klaviyo." if definition is not None else "Le mail 7 n'a PAS été modifié."}
Il reste en brouillon : ni destinataires ni programmation n'ont changé.

Stock lu dans Shopify à {datetime.now(PARIS).strftime('%H:%M')} :

Avec la remise et la ceinture ({len(offer)} modèles) :
{chr(10).join(lines)}

En braderie ({len(clearance)} lignes) :
{chr(10).join(brad)}

Ajouts : la braderie hors remise et ceinture, le rappel sur les échanges, retours et retraits, et le P.S. (modèle équivalent, envoi gratuit).
{chr(10).join("ATTENTION : " + n for n in notes) if notes else "Tout s'est passé sans souci."}

À faire : relire le mail, choisir l'audience et programmer l'envoi de dimanche matin.
{CAMPAIGN_URL}

L'assistant"""
        _mail("[Pop-up] Mail 7 mis à jour, toujours en brouillon" if definition is not None and not notes
              else "[Pop-up] Mail 7 : à vérifier", body)
        print(f"[Pop-up] Mail 7 : {len(offer)} modèles, {len(clearance)} lignes braderie, notes : {notes}", flush=True)
    except Exception as e:
        print(f"[Pop-up] Mail 7 failed: {e}", flush=True)
        try:
            _mail("[Pop-up] Mail 7 : la mise à jour a échoué",
                  f"Bonjour Sam,\n\nLa mise à jour automatique du mail 7 a échoué ({e}).\n"
                  f"Le brouillon est resté tel quel : {CAMPAIGN_URL}\n\nL'assistant")
        except Exception as e2:
            print(f"[Pop-up] Mail 7 alert failed: {e2}", flush=True)

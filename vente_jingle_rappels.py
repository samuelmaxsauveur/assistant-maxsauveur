"""Rappels de la vente en ligne « Jingle Belt » (26-30/12/2026), demandés par Sam le 23/12.

Lundi 28/12 à 7h30 (Paris) : mail à samuel@ avec les paires vendues depuis samedi 0h par modèle de la collection
jingle-belt, et une phrase proposée pour le bloc rouge du mail 2 (« les modèles qui partent le plus »).
Mercredi 30/12 à 7h30 : mail à samuel@ avec les pointures encore en stock en ligne par modèle, et quelques lignes
proposées pour le bloc rouge du mail 3 (« ce qu'il reste ce matin »).

Lecture seule dans Shopify. Klaviyo n'est modifié qu'après la réponse « ok » de Sam au mail de rappel (demande du 23/12) :
le bloc rouge est remplacé par le texte proposé, puis l'envoi est programmé (audiences et exclusions de Sam conservées ;
son heure si elle tombe pendant la vente, sinon 10h le jour prévu, sinon dans 10 min). Confirmation par mail dans le fil.
Un seul envoi par rappel, même si le serveur redémarre (marqueur sur le volume /data).
Simulation : python vente_jingle_rappels.py simulation ventes|stock [AAAA-MM-JJ début des ventes]
"""
import os, sys, json, re
from datetime import datetime, timedelta
import pytz
import requests

PARIS = pytz.timezone("Europe/Paris")
API_VERSION = "2025-10"
SAM = "samuel@maxsauveur.com"
COLLECTION = "gid://shopify/Collection/742164234580"   # « Jingle Belt » (handle jingle-belt)
DEBUT_VENTE = "2026-12-26"
RAPPELS = {"ventes": "2026-12-28 07:30", "stock": "2026-12-30 07:30"}
GRACE = 6 * 3600
MARQUEUR = os.path.join(os.path.dirname(os.path.abspath(os.getenv("DB_PATH", "assistant.db"))), "rappels_vente_jingle.json")
BROUILLONS = {"ventes": "https://www.klaviyo.com/campaign/01MAJ74FC266J5PBZZ65J8GZEP/edit",
              "stock": "https://www.klaviyo.com/campaign/01MAJ74QS6J756CPT2P8MAYBZ6/edit"}
CAMPAGNES = {   # brouillons créés le 23/12 ; heure par défaut si Sam n'en a pas réglé une dans la fenêtre de la vente
    "ventes": {"numero": 2, "campagne": "01MAJ74FC266J5PBZZ65J8GZEP", "repere": "[Claude, le 28/12", "jour": "2026-12-28", "heure": "10:00"},
    "stock": {"numero": 3, "campagne": "01MAJ74QS6J756CPT2P8MAYBZ6", "repere": "[Claude, le 30/12", "jour": "2026-12-30", "heure": "10:00"},
}
FIN_VENTE = "2026-12-30 22:00"   # plus aucun envoi programmé après
KLAVIYO = "https://a.klaviyo.com/api"
TYPES = ("Chaussures", "Work Boots", "Chelsea Boots", "Boots Mocassin", "Boots", "Derby Golf", "Derby", "Mocassin", "Bateau")


def _gql(query, variables=None):
    r = requests.post(f"https://{os.getenv('SHOPIFY_SHOP')}/admin/api/{API_VERSION}/graphql.json",
                      headers={"X-Shopify-Access-Token": os.getenv("SHOPIFY_TOKEN")},
                      json={"query": query, "variables": variables or {}}, timeout=30)
    r.raise_for_status()
    d = r.json()
    if d.get("errors"):
        raise RuntimeError(d["errors"])
    return d["data"]


def nom_court(titre):
    """« Wayne - Chaussures Boots Cuir Noir » -> « Wayne cuir noir »."""
    modele, _, reste = titre.partition(" - ")
    for t in TYPES:
        reste = reste.replace(t, " ")
    reste = " ".join(reste.split()).lower()
    modele = {"Brogues": "Brogue", "Le Moc Jagger": "Moc Jagger"}.get(modele, modele)
    return f"{modele} {reste}".strip()


def produits_collection():
    q = """query($id: ID!) { collection(id: $id) { products(first: 100) { edges { node { id title
           variants(first: 100) { edges { node { title inventoryQuantity } } } } } } } }"""
    return [e["node"] for e in _gql(q, {"id": COLLECTION})["collection"]["products"]["edges"]]


def ventes(debut=DEBUT_VENTE):
    prods = {p["id"]: nom_court(p["title"]) for p in produits_collection()}
    q = """query($c: String, $q: String) { orders(first: 100, after: $c, query: $q) { pageInfo { hasNextPage endCursor }
           edges { node { cancelledAt sourceName lineItems(first: 50) { edges { node { quantity product { id } } } } } } } }"""
    compte, c, canaux = {}, None, {"en ligne": 0, "boutique": 0}
    while True:
        d = _gql(q, {"c": c, "q": f"created_at:>={debut}"})["orders"]
        for e in d["edges"]:
            o = e["node"]
            if o["cancelledAt"]:
                continue
            for li in o["lineItems"]["edges"]:
                pid = (li["node"].get("product") or {}).get("id")
                if pid in prods:
                    compte[prods[pid]] = compte.get(prods[pid], 0) + li["node"]["quantity"]
                    canaux["boutique" if o["sourceName"] == "pos" else "en ligne"] += li["node"]["quantity"]
        if not d["pageInfo"]["hasNextPage"]:
            break
        c = d["pageInfo"]["endCursor"]
    classement = sorted(compte.items(), key=lambda x: (-x[1], x[0]))
    total = sum(compte.values())
    lignes = [f"- {n} : {q} paire(s)" for n, q in classement] or ["- aucune paire de la sélection vendue"]
    top = [n for n, q in classement if q >= 2][:3]
    if total >= 6 and len(top) >= 2:
        prop = (f"Depuis samedi, ce sont {', '.join('la ' + n for n in top[:-1])} et la {top[-1]} qui partent le plus.")
    elif total:
        prop = ("Depuis samedi, les premières paires sont parties, et certaines pointures commencent déjà à manquer. "
                "(Peu de ventes pour l'instant : je te conseille cette phrase plutôt qu'un classement.)")
    else:
        prop = "(Aucune vente de la sélection depuis samedi : je te conseille de retirer ce bloc du mail 2.)"
    corps = (f"Mail 2 de la vente Jingle Belt : les ventes depuis samedi 0h ({total} paire(s) de la sélection, "
             f"{canaux['en ligne']} en ligne, {canaux['boutique']} en boutique).\n\n" + "\n".join(lignes) +
             f"\n\nTexte proposé pour le bloc rouge du mail 2 :\n« {prop} »\n\n")
    return "Vente Jingle Belt : le texte du mail 2 est prêt (à valider)", corps


def _pointures(variantes):
    dispo = [v["title"].replace(".", ",") for v in variantes if (v["inventoryQuantity"] or 0) > 0]
    def cle(t):
        try:
            return float(t.split()[0].replace(",", "."))
        except ValueError:
            return 999
    return sorted(dispo, key=cle)


def stock():
    lignes, beaucoup, peu, dernier, epuise = [], [], [], [], []
    for p in produits_collection():
        n = nom_court(p["title"]); pts = _pointures([v["node"] for v in p["variants"]["edges"]])
        lignes.append(f"- {n} : {', '.join(pts) if pts else 'épuisé'}")
        (beaucoup if len(pts) >= 6 else peu if 2 <= len(pts) <= 3 else dernier if len(pts) == 1 else epuise if not pts else []).append((n, pts))
    prop = []
    if beaucoup:
        prop.append("Il reste encore presque toutes les pointures en " + ", ".join(n for n, _ in beaucoup[:4]) + ".")
    peu.sort(key=lambda x: len(x[1]))
    for n, pts in peu[:3]:
        prop.append(f"La {n} n'existe plus qu'en {', '.join(pts[:-1])} et {pts[-1]}.")
    for n, pts in dernier[:3]:
        prop.append(f"La {n} : dernière paire, en {pts[0]}.")
    corps = ("Mail 3 de la vente Jingle Belt : les pointures encore en stock en ligne ce matin.\n\n" + "\n".join(sorted(lignes)) +
             "\n\nTexte proposé pour le bloc rouge du mail 3 :\n« " + "\n".join(prop) + " »\n\n")
    return "Vente Jingle Belt : le texte du mail 3 est prêt (à valider)", corps


def _proposition(corps):
    m = re.search(r"Texte proposé pour le bloc rouge du mail \d :\n« (.*?) »", corps, re.S)
    return m.group(1).strip() if m else None


def envoyer(sorte, simulation=False):
    sujet, corps = (ventes() if sorte == "ventes" else stock())
    texte = _proposition(corps)
    c = CAMPAGNES[sorte]
    corps += ("POUR VALIDER : réponds simplement « ok » à ce mail.\n"
              f"Je mets alors ce texte dans le mail {c['numero']} à la place du bloc rouge, puis je programme l'envoi "
              f"(à l'heure que tu as réglée dans Klaviyo, sinon le {c['jour'][8:10]}/12 à {c['heure']}), en gardant ta liste "
              "d'envoi et tes exclusions telles quelles. Tu reçois une confirmation ici.\n"
              "Pour changer le texte, ne réponds pas « ok » : écris à Claude, ou modifie le bloc rouge toi-même dans Klaviyo.\n"
              f"Brouillon : {BROUILLONS[sorte]}\n\n"
              "Message automatique de ton assistant (vente Jingle Belt, demandé le 23/12).")
    if simulation:
        print(sujet + "\n\n" + corps)
        return
    deja = json.load(open(MARQUEUR)) if os.path.exists(MARQUEUR) else {}
    if deja.get(sorte):
        print(f"[jingle] rappel {sorte} déjà envoyé le {deja[sorte]}, pas de nouveau mail")
        return
    import gmail as gmail_helper
    envoye = gmail_helper.send_email(gmail_helper.get_gmail_service(), SAM, sujet, corps)
    deja[sorte] = {"envoye": datetime.now(PARIS).isoformat(timespec="minutes"), "thread": envoye.get("threadId"),
                   "message": envoye.get("id"), "texte": texte, "traite": None, "vus": []}
    json.dump(deja, open(MARQUEUR, "w"), ensure_ascii=False)
    print(f"[jingle] rappel {sorte} envoyé à {SAM}")


def _klaviyo(method, url, **kw):
    cle = os.getenv("KLAVIYO_NEWSLETTER_KEY") or os.getenv("KLAVIYO_API_KEY")
    h = {"Authorization": f"Klaviyo-API-Key {cle}", "revision": "2026-04-15",
         "accept": "application/vnd.api+json", "content-type": "application/vnd.api+json"}
    r = requests.request(method, KLAVIYO + url, headers=h, timeout=30, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f"Klaviyo {method} {url} : {r.status_code} {r.text[:300]}")
    return r.json() if r.text else {}


def _reponse_ok(texte):
    premiere = (texte or "").strip().split("\n")[0].strip().lower().rstrip(" .!")
    return premiere in ("ok", "oui", "valide", "validé", "go", "ok go", "c'est bon", "ok c'est bon")


def integrer_et_programmer(sorte, texte, simulation=False):
    """Remplace le bloc rouge par le texte validé, puis programme l'envoi en gardant audiences et réglages de Sam."""
    c = CAMPAGNES[sorte]
    camp = _klaviyo("GET", f"/campaigns/{c['campagne']}/")["data"]["attributes"]
    if camp["status"] != "Draft":
        return False, f"la campagne n'est plus en brouillon (statut : {camp['status']}), je n'y touche pas."
    aud = camp["audiences"]
    listes, url = {}, "/lists/"
    while url:   # toutes les pages
        page = _klaviyo("GET", url)
        listes.update({l["id"]: l["attributes"]["name"] for l in page["data"]})
        suivante = (page.get("links") or {}).get("next")
        url = suivante.replace(KLAVIYO, "") if suivante else None
    test = {i for i, n in listes.items() if n.strip().lower() == "test mail"}
    if not aud["included"] or set(aud["included"]) <= test:
        return False, "la liste d'envoi est encore « test mail » (ou vide) : règle tes destinataires dans le brouillon, puis réponds de nouveau « ok »."
    # heure d'envoi : celle de Sam si elle tombe dans la vente, sinon l'heure par défaut, sinon dans 10 minutes
    maintenant = datetime.now(PARIS)
    fin = PARIS.localize(datetime.strptime(FIN_VENTE, "%Y-%m-%d %H:%M"))
    defaut = PARIS.localize(datetime.strptime(f"{c['jour']} {c['heure']}", "%Y-%m-%d %H:%M"))
    st = camp.get("send_strategy") or {}
    sam = None
    if st.get("method") == "static" and st.get("datetime"):
        sam = datetime.fromisoformat(st["datetime"]).astimezone(PARIS)
    if sam and maintenant.timestamp() + 300 < sam.timestamp() <= fin.timestamp():
        quand, origine = sam, "l'heure que tu as réglée"
    elif maintenant.timestamp() + 300 < defaut.timestamp():
        quand, origine = defaut, "l'heure prévue"
    else:
        quand, origine = maintenant.replace(second=0, microsecond=0) + timedelta(minutes=10), "dans 10 minutes (l'heure prévue est passée)"
    if quand > fin:
        return False, "la vente est terminée, je ne programme plus rien."
    # contenu : le bloc rouge devient le texte validé (une phrase par ligne, style normal)
    msg = _klaviyo("GET", f"/campaigns/{c['campagne']}/campaign-messages/")["data"][0]["id"]
    tid = _klaviyo("GET", f"/campaign-messages/{msg}/template/")["data"]["id"]
    tpl = _klaviyo("GET", f"/templates/{tid}/", params={"additional-fields[template]": "definition"})["data"]["attributes"]
    d = tpl["definition"]; remplace = [0]
    nouveau = "".join(f"<p>{_echap(l.strip())}</p>" for l in texte.split("\n") if l.strip())
    def walk(x):
        if isinstance(x, dict):
            if x.get("content_type") == "block" and x.get("type") == "text" and c["repere"] in x["data"]["content"]:
                x["data"]["content"] = re.sub(r"<p>(?:(?!</p>).)*?" + re.escape(c["repere"]) + r".*?</p>", nouveau,
                                              x["data"]["content"], count=1, flags=re.S)
                remplace[0] += 1
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(d)
    deja_pose = remplace[0] == 0 and _echap(texte.split("\n")[0].strip()) in json.dumps(tpl["definition"], ensure_ascii=False)
    if remplace[0] != 1 and not deja_pose:
        return False, "je n'ai pas retrouvé le bloc rouge dans le brouillon (déjà modifié ?) : rien n'est changé."
    resume = (f"Mail {c['numero']} programmé le {quand:%d/%m à %H:%M} ({origine}).\n"
              f"Destinataires : {', '.join(listes.get(i, i) for i in aud['included'])}\n"
              f"Exclus : {', '.join(listes.get(i, i) for i in aud['excluded']) or 'aucune liste exclue'}\n"
              f"Texte intégré :\n{texte}")
    if simulation:
        return True, "[SIMULATION, rien n'est écrit]\n" + resume
    if not deja_pose:   # après une erreur à mi-chemin, le texte peut déjà être en place : on passe à la programmation
        _klaviyo("PATCH", f"/templates/{tid}/", json={"data": {"type": "template", "id": tid, "attributes": {"definition": d}}})
    _klaviyo("PATCH", f"/campaigns/{c['campagne']}/", json={"data": {"type": "campaign", "id": c["campagne"], "attributes": {
        "send_strategy": {"method": "static", "datetime": quand.astimezone(pytz.utc).isoformat(), "options": {"is_local": False}}}}})
    _klaviyo("POST", "/campaign-send-jobs/", json={"data": {"type": "campaign-send-job", "id": c["campagne"]}})
    statut = _klaviyo("GET", f"/campaigns/{c['campagne']}/")["data"]["attributes"]["status"]
    return True, resume + f"\n\nStatut dans Klaviyo : {statut}."


def _echap(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def verifier_reponses():
    """Toutes les 5 minutes : Sam a-t-il répondu « ok » à un rappel ? Si oui, intégration + programmation, une seule fois."""
    if not os.path.exists(MARQUEUR):
        return
    etat = json.load(open(MARQUEUR))
    import gmail as gmail_helper
    service = None
    for sorte, e in etat.items():
        if not isinstance(e, dict) or e.get("traite") or not e.get("thread"):
            continue
        service = service or gmail_helper.get_gmail_service()
        for m in gmail_helper.get_thread_messages(service, e["thread"]):
            if m.get("id") in e["vus"] or m.get("id") == e.get("message"):
                continue
            if SAM not in (m.get("sender") or "").lower():
                continue
            e["vus"].append(m.get("id"))
            try:
                gmail_helper.mark_as_read(service, m["id"])   # ne doit pas devenir un brouillon SAV
            except Exception:
                pass
            corps = gmail_helper._strip_quoted(m.get("body") or "")
            if _reponse_ok(corps):
                try:
                    ok, rapport = integrer_et_programmer(sorte, e["texte"])
                except Exception as err:
                    ok, rapport = False, f"erreur technique : {err}"
                if ok:
                    e["traite"] = datetime.now(PARIS).isoformat(timespec="minutes")
                titre = "C'est programmé" if ok else "Rien n'est programmé"
                gmail_helper.send_email(service, SAM, f"Re: vente Jingle Belt, mail {CAMPAGNES[sorte]['numero']} : {titre}",
                                        rapport + "\n\nMessage automatique de ton assistant.", thread_id=e["thread"])
            else:
                gmail_helper.send_email(service, SAM, f"Re: vente Jingle Belt, mail {CAMPAGNES[sorte]['numero']}",
                                        "Je n'ai rien fait : pour valider le texte tel quel, réponds juste « ok ». "
                                        "Pour le changer, écris à Claude ou modifie le bloc rouge dans Klaviyo.\n\n"
                                        "Message automatique de ton assistant.", thread_id=e["thread"])
            json.dump(etat, open(MARQUEUR, "w"), ensure_ascii=False)
            break


def programmer(scheduler, paris_tz=PARIS):
    from apscheduler.triggers.date import DateTrigger
    for sorte, quand in RAPPELS.items():
        moment = paris_tz.localize(datetime.strptime(quand, "%Y-%m-%d %H:%M"))
        if (datetime.now(paris_tz) - moment).total_seconds() > GRACE:
            continue
        scheduler.add_job(envoyer, DateTrigger(run_date=moment), args=[sorte], id=f"jingle_{sorte}",
                          misfire_grace_time=GRACE, replace_existing=True)
        print(f"[jingle] rappel {sorte} programmé le {moment:%d/%m/%Y %H:%M}")
    from apscheduler.triggers.interval import IntervalTrigger
    debut = paris_tz.localize(datetime.strptime(RAPPELS["ventes"], "%Y-%m-%d %H:%M"))
    fin = paris_tz.localize(datetime.strptime(FIN_VENTE, "%Y-%m-%d %H:%M"))
    if datetime.now(paris_tz) < fin:
        scheduler.add_job(verifier_reponses, IntervalTrigger(minutes=5, start_date=debut, end_date=fin, timezone=paris_tz),
                          id="jingle_reponses", replace_existing=True)
        print(f"[jingle] lecture des réponses « ok » toutes les 5 min du {debut:%d/%m %H:%M} au {fin:%d/%m %H:%M}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "simulation":
        if sys.argv[2] == "ventes" and len(sys.argv) > 3:
            DEBUT_VENTE = sys.argv[3]
            s, c = ventes(sys.argv[3]); print(s + "\n\n" + c)
        else:
            envoyer(sys.argv[2], simulation=True)
    else:
        print(__doc__)

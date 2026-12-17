"""Braderie programmée du pop-up (demande de Sam le 16/12/2026).

Jeudi 17/12 à 20h (Paris) : les 11 produits de braderie_plan.json passent au prix braderie (prix seul, sans prix
barré) et au statut « Non répertorié » (visibles seulement par lien direct).
Lundi 21/12 à 00h (= dimanche soir minuit) : retour aux prix et statuts d'origine sauvegardés dans le plan.

Sécurités :
- une pointure dont le prix a été changé entre-temps (ni le prix de départ attendu, ni le prix cible) n'est pas touchée
  et est signalée ;
- relancer l'opération ne fait rien de plus (idempotent) ;
- un mail récapitulatif part de hello@ vers samuel@ uniquement.
Simulation (aucune écriture) : python braderie_programmee.py simulation braderie|retour
"""
import os, sys, json
from datetime import datetime
import pytz
import requests

PLAN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "braderie_plan.json")
API_VERSION = "2025-10"
PARIS = pytz.timezone("Europe/Paris")
SAM = "samuel@maxsauveur.com"
GRACE = 6 * 3600   # si le serveur redémarre juste à l'heure prévue, l'opération part quand même dans les 6 h

Q_PRODUIT = """query($id: ID!) { product(id: $id) { id status variants(first: 100) { edges { node { id price } } } } }"""
M_PRIX = """mutation($pid: ID!, $v: [ProductVariantsBulkInput!]!) {
  productVariantsBulkUpdate(productId: $pid, variants: $v) { productVariants { id price } userErrors { field message } } }"""
M_STATUT = """mutation($p: ProductUpdateInput!) { productUpdate(product: $p) { product { id status } userErrors { field message } } }"""


def _gql(query, variables):
    shop, token = os.getenv("SHOPIFY_SHOP"), os.getenv("SHOPIFY_TOKEN")
    r = requests.post(f"https://{shop}/admin/api/{API_VERSION}/graphql.json",
                      headers={"X-Shopify-Access-Token": token, "Content-Type": "application/json"},
                      json={"query": query, "variables": variables}, timeout=30)
    r.raise_for_status()
    data = r.json()
    if data.get("errors"):
        raise RuntimeError(data["errors"])
    return data["data"]


def charger_plan():
    with open(PLAN_PATH, encoding="utf-8") as f:
        return json.load(f)


def executer(sens, simulation=False):
    """sens = 'braderie' (prix braderie + non répertorié) ou 'retour' (prix et statut d'origine)."""
    plan = charger_plan()
    lignes, ok, alertes, modifs = [], 0, 0, 0
    for p in plan["produits"]:
        actuel = _gql(Q_PRODUIT, {"id": p["id"]})["product"]
        prix_actuels = {e["node"]["id"]: e["node"]["price"] for e in actuel["variants"]["edges"]}
        a_changer, deja, touches = [], 0, []
        for v in p["variantes"]:
            depart, cible = (v["prix_origine"], p["prix_braderie"]) if sens == "braderie" else (p["prix_braderie"], v["prix_origine"])
            cour = prix_actuels.get(v["id"])
            if cour is None:
                touches.append(f"{v['pointure']} introuvable")
            elif float(cour) == float(cible):
                deja += 1
            elif float(cour) == float(depart):
                a_changer.append({"id": v["id"], "price": cible})
            else:
                touches.append(f"{v['pointure']} à {cour} € (modifié entre-temps, laissé tel quel)")
        statut_cible = "UNLISTED" if sens == "braderie" else p["statut_origine"]
        modifs += len(a_changer) + (actuel["status"] != statut_cible)
        erreurs = []
        if not simulation:
            if a_changer:
                res = _gql(M_PRIX, {"pid": p["id"], "v": a_changer})["productVariantsBulkUpdate"]
                erreurs += [e["message"] for e in res["userErrors"]]
            if actuel["status"] != statut_cible:
                res = _gql(M_STATUT, {"p": {"id": p["id"], "status": statut_cible}})["productUpdate"]
                erreurs += [e["message"] for e in res["userErrors"]]
        prix_aff = p["prix_braderie"] if sens == "braderie" else "/".join(sorted({v["prix_origine"] for v in p["variantes"]}))
        etat = "ERREUR : " + " ; ".join(erreurs) if erreurs else "ok"
        if erreurs or touches:
            alertes += 1
        else:
            ok += 1
        lignes.append(f"- {p['titre']} : {len(a_changer)} pointure(s) -> {prix_aff} €"
                      f"{f' ({deja} déjà à ce prix)' if deja else ''}, statut {actuel['status']} -> {statut_cible} : {etat}"
                      + (f"\n    À vérifier : {', '.join(touches)}" if touches else ""))
    titre = ("Braderie en ligne : prix braderie + non répertoriés" if sens == "braderie"
             else "Fin de la braderie : prix et statuts d'origine remis")
    corps = (f"{titre} ({datetime.now(PARIS):%d/%m/%Y %H:%M}).\n\n{ok} produit(s) ok, {alertes} à vérifier.\n\n"
             + "\n".join(lignes) + "\n\nMessage automatique de ton assistant (braderie programmée du 16/12).")
    print(("[SIMULATION] " if simulation else "") + corps)
    # 17/12 : un redémarrage du serveur (redéploiement) dans les 6 h relançait l'opération, déjà faite :
    # aucun prix ne changeait, mais un 2e mail partait. On n'écrit à Sam que s'il s'est passé quelque chose.
    if not simulation and not modifs and not alertes:
        print("[braderie] déjà fait, rien de changé : pas de mail")
        return corps
    if not simulation:
        try:
            import gmail as gmail_helper
            gmail_helper.send_email(gmail_helper.get_gmail_service(), SAM, titre, corps)
        except Exception as e:
            print(f"[braderie] mail récapitulatif non envoyé : {e}")
    return corps


def programmer(scheduler, paris_tz=PARIS):
    """Ajoute les deux opérations à l'horloge de l'assistant (seulement si leur heure n'est pas dépassée)."""
    from apscheduler.triggers.date import DateTrigger
    plan = charger_plan()
    for sens, quand in (("braderie", plan["debut"]), ("retour", plan["fin"])):
        moment = paris_tz.localize(datetime.strptime(quand, "%Y-%m-%d %H:%M"))
        if (datetime.now(paris_tz) - moment).total_seconds() > GRACE:
            continue
        scheduler.add_job(executer, DateTrigger(run_date=moment), args=[sens], id=f"braderie_{sens}",
                          misfire_grace_time=GRACE, replace_existing=True)
        print(f"[braderie] {sens} programmé le {moment:%d/%m/%Y %H:%M}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "simulation":
        executer(sys.argv[2], simulation=True)
    else:
        print(__doc__)

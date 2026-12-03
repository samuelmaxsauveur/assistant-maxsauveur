"""Credit codes created from the SAV discussion, when Samuel asks for one in his own words.

Samuel (19/11/2026): « je veux juste qu'il puisse créer un code avoir quand je lui
demande ». Haiku reads whether his message is an order (« crée-lui un avoir de
120 € ») and not a question (« peut-on lui faire un avoir ? »); the code is then
created with the avoirs module (customer only, one use, 6 months unless he says
otherwise, men's shoes and belts or one model) and handed to Claude for the mail.
An active credit of the same amount already on the order is reused, never doubled.
"""
import json
import re
from datetime import datetime, timedelta, timezone

import avoirs
import retours

PENDING = re.compile(r"avoir à valider : ([\d\s.,]+) € · commande #(\d+)(?: · modèle ([^)]+))?", re.I)
NEED_ORDER = re.compile(r"avoir en attente du numéro de commande · montant : ([^·)]+?)(?: · modèle ([^)]+))?\)", re.I)
ORDER_NUMBER = re.compile(r"(?<!\d)#?\s?(1\d{4})(?!\d)")

READ = """Samuel, le fondateur de Max Sauveur, écrit une consigne à l'assistant de son service client, à propos d'un client.
Nous sommes le {today}.
Ses messages précédents dans cette discussion (du plus ancien au plus récent) : {earlier}
Commandes du client : {orders}
Proposition d'avoir faite à Samuel et en attente de sa validation : {pending}
Demande d'avoir de Samuel en attente du numéro de commande : {need}
Consigne de Samuel :
---
{question}
---
Samuel DEMANDE-t-il de créer maintenant un code pour ce client : un avoir (montant en euros) ou un code de réduction en pourcentage ? « Génère-le », « crée-le », « fais-le » renvoient au code décrit dans ses messages précédents : reprends-en le pourcentage, le montant et la date. Une question (« peut-on lui faire un avoir ? »), une hypothèse, un avis ou une simple mention n'est pas une demande.
Réponds uniquement avec ce JSON :
{{"confirm": true s'il valide la proposition en attente telle quelle (« oui », « ok », « vas-y », « valide »), sinon false,
 "create": true ou false,
 "amount": montant de l'avoir en euros s'il le donne en chiffres, ou null,
 "basis": "order" s'il demande le montant de la commande ou ce que le client a payé, "item" s'il demande le montant d'un article précis, sinon null,
 "order": "numéro de la commande concernée (chiffres seulement), ou null",
 "model": "modèle de l'article concerné s'il le cite, ou null",
 "model_only": true si l'avoir doit être limité à ce modèle, sinon false,
 "months": durée de validité en mois s'il la précise, sinon null,
 "free_shipping": true s'il offre aussi la livraison de la prochaine commande, sinon false,
 "percent": pourcentage de réduction s'il demande un code en pourcentage (« 10 % » -> 10), sinon null. Un pourcentage n'est JAMAIS un montant en euros,
 "until": date de fin AAAA-MM-JJ s'il en donne une (« jusqu'à la fin de semaine » -> le dimanche de cette semaine, « jusqu'à dimanche », « valable 15 jours » -> la date correspondante), sinon null}}"""


def _read(question, orders, pending=None, need=None, earlier=None):
    import claude_ai
    days = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    now = datetime.now()
    today = f"{days[now.weekday()]} {now:%Y-%m-%d}"
    listing = "; ".join(f"{o.get('number')} ({', '.join(p.get('name', '') for p in o.get('products', []))})"
                        for o in orders or []) or "aucune"
    waiting = (f"{pending['amount']} € sur la commande #{pending['order']}" if pending else "aucune")
    needing = (f"oui (montant : {need['amount']})" if need else "aucune")
    previous = " | ".join(f"« {q[:400]} »" for q in (earlier or [])[-3:]) or "aucun"
    text = claude_ai._call_haiku([{"role": "user", "content": READ.format(orders=listing, question=question[:2000],
                                                                          pending=waiting, need=needing,
                                                                          today=today, earlier=previous)}], max_tokens=300)
    start = text.find("{")
    return json.loads(text[start:text.rfind("}") + 1]) if start >= 0 else {}


def _pending(previous):
    """The amount proposed in the last answer of the discussion, still waiting for Samuel's « oui »."""
    last = (previous or [{}])[-1].get("claude_answer") or "" if previous else ""
    found = PENDING.search(last)
    if not found:
        return None
    amount = float(found.group(1).replace(" ", "").replace("\u202f", "").replace(",", "."))
    return {"amount": amount, "order": found.group(2), "model": (found.group(3) or "").strip() or None}


def _need_order(previous):
    """A credit Samuel asked for, waiting for the order number (« c'est la commande 13672 »)."""
    last = (previous or [{}])[-1].get("claude_answer") or "" if previous else ""
    found = NEED_ORDER.search(last)
    if not found:
        return None
    return {"amount": found.group(1).strip(), "model": (found.group(2) or "").strip() or None}


def _order_number(info, question, orders, email_text, customer_name):
    """The order the credit is for: named by Samuel, the customer's, quoted in his email, or found by his name.
    Returns (number, None) or (None, the question to ask Samuel)."""
    named = re.sub(r"\D", "", str(info.get("order") or "")) or next(iter(ORDER_NUMBER.findall(question or "")), "")
    if named:
        return named, None
    known = [str(o.get("number") or "").lstrip("#") for o in orders or [] if o.get("number")]
    if len(known) == 1:
        return known[0], None
    try:
        import enquete
        quoted = list(dict.fromkeys(enquete.NUMBER_RE.findall(email_text or "")))
    except Exception:
        quoted = []
    if len(quoted) == 1:
        return quoted[0], None
    if not known and customer_name and "@" not in customer_name:
        try:
            found = retours.search_orders_by_name(customer_name)
        except Exception as e:
            print(f"[SAV credit] Name search failed: {e}")
            found = []
        if len(found) == 1:
            return found[0]["number"], None
        known = [o["number"] for o in found]
    choices = known or quoted
    if choices:
        return None, f"Pour quelle commande ? J'en vois plusieurs : {', '.join('#' + n for n in choices[:6])}."
    return None, "Je ne trouve pas sa commande : donne-moi son numéro."


def _stem(word):
    """noire -> noir, marrons -> marron: Samuel writes like he speaks, Shopify titles are masculine singular."""
    word = word.rstrip("s")
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def _matches(model, line):
    wanted = {_stem(w) for w in avoirs._norm(model).split() if len(w) > 2}
    label = {_stem(w) for w in avoirs._norm(f"{line['title']} {line['variant']}").split()}
    return bool(wanted) and wanted <= label


def _proposal(number, model):
    """What the customer paid for his order (or for the model named), shipping excluded, line by line,
    and the exact item label when the model points at one line."""
    order = retours.fetch_order(number)
    if not order:
        raise RuntimeError(f"Commande #{number} introuvable dans Shopify")
    lines = order["lines"]
    if model:
        picked = [l for l in lines if _matches(model, l)]
        lines = picked or lines
    amount = round(sum(l["paid"] * l["quantity"] for l in lines), 2)
    detail = ", ".join(f"{l['title']}" + (f" {l['variant']}" if l["variant"] else "")
                       + f" : {retours.euros(l['paid'] * l['quantity'])}" for l in lines)
    exact = f"{lines[0]['title']} {lines[0]['variant']}".strip() if len(lines) == 1 else None
    return amount, detail, exact


PERCENT = re.compile(r"(\d{1,2}(?:[.,]\d)?)\s?%")
COMMAND = re.compile(r"g[ée]n[èée]re|cr[ée]{1,2}[- ]?l|fais[- ]le|vas[- ]y|\bgo\b", re.I)


def _percent(info, question, earlier):
    """Le pourcentage demandé : lu par Haiku, ou écrit par Samuel ici ou juste avant (« génère-le »)."""
    try:
        p = float(info.get("percent") or 0)
    except (TypeError, ValueError):
        p = 0
    if not 0 < p <= 100:
        sources = [question] + (list(reversed(earlier[-3:])) if COMMAND.search(question or "") else [])
        found = next((PERCENT.search(s) for s in sources if s and PERCENT.search(s)), None)
        p = float(found.group(1).replace(",", ".")) if found else 0
    return p if 0 < p <= 100 else 0


WEEK_END = re.compile(r"fin de (la )?semaine|jusqu.(à|a) dimanche", re.I)


def _until(info, texts=()):
    """Fin de validité donnée par Samuel (fin de journée, heure de Paris), ou 7 jours par défaut.
    « Fin de semaine » écrit ici ou dans un message précédent = le dimanche qui vient."""
    from zoneinfo import ZoneInfo
    paris = ZoneInfo("Europe/Paris")
    now = datetime.now(paris)
    if not info.get("until") and any(WEEK_END.search(t or "") for t in texts):
        info["until"] = (now + timedelta(days=6 - now.weekday())).strftime("%Y-%m-%d")
    try:
        day = datetime.strptime(str(info.get("until") or ""), "%Y-%m-%d")
        ends = day.replace(hour=23, minute=59, second=59, tzinfo=paris)
        if now <= ends <= now.replace(year=now.year + 2):
            return ends, True
    except ValueError:
        pass
    return (now + timedelta(days=7)).replace(hour=23, minute=59, second=59), False


def _existing_percent(order_name, percent):
    """Un code du même pourcentage déjà créé pour cette commande et encore actif : on le reprend."""
    nodes = avoirs._gql("""{ codeDiscountNodes(first: 50, sortKey: CREATED_AT, reverse: true) { nodes { codeDiscount {
                             ... on DiscountCodeBasic { title status endsAt codes(first: 1) { nodes { code } } } } } } }""")
    prefix = f"Code SAV -{percent:g} % {order_name} "
    for n in nodes["codeDiscountNodes"]["nodes"]:
        d = n["codeDiscount"]
        if (d.get("title") or "").startswith(prefix) and d.get("status") == "ACTIVE" and d["codes"]["nodes"]:
            return d["codes"]["nodes"][0]["code"], d.get("endsAt")
    return None, None


def _create_percent(info, percent, question, orders, email_text, customer_name, earlier=()):
    number, ask = _order_number(info, question, orders, email_text, customer_name)
    if not number:
        return "", (f"Code -{percent:g} % pas encore créé. {ask} Redonne-moi la consigne avec le numéro de commande."), True
    order = avoirs.get_order(number)
    items = order["lineItems"]["nodes"]
    model = info.get("model") or (items[0]["title"] if items else "")
    av = avoirs.prepare(number, model, model_only=bool(info.get("model_only")))
    ends, given = _until(info, [question] + list(earlier[-3:]))
    code, existing_end = _existing_percent(av["order"], percent)
    reused = bool(code)
    if not code:
        code = avoirs.create_percent_code(av, percent, ends)
        print(f"[SAV credit] {code} created for {av['order']} (-{percent:g} %) on Samuel's request")
    else:
        ends = datetime.fromisoformat(existing_end.replace("Z", "+00:00")) if existing_end else ends
    where = (f"uniquement sur le modèle {av['item']}" if av["model_only"] else "sur nos chaussures et ceintures homme")
    block = (f"\n\n--- CODE DE RÉDUCTION CRÉÉ DANS SHOPIFY À LA DEMANDE DE SAMUEL (à mettre dans le mail tel quel) ---\n"
             f"Code : {code}\nRéduction : {percent:g} %\n"
             f"Valable jusqu'au {ends.strftime('%d/%m/%Y')} inclus, {where}, en une seule commande.\n"
             f"Réservé à l'adresse {av['email']} (il doit commander avec cette adresse), non cumulable avec d'autres codes ou promotions.\n"
             f"C'est un code de réduction de {percent:g} %, pas un avoir : ne jamais l'appeler avoir ni parler d'un montant en euros.\n")
    note = (f"Code -{percent:g} % {'déjà existant, repris' if reused else 'créé dans Shopify'} : {code}, commande {av['order']}, "
            f"{where}, jusqu'au {ends.strftime('%d/%m/%Y')}"
            + ("" if given or reused else " (7 jours par défaut, tu n'avais pas donné de date)") + ".")
    return block, note, False


def maybe_create(question, orders, previous=None, email_text="", customer_name=""):
    """(context block for Claude, note for Samuel, waiting): waiting is True when Samuel must answer first
    (validate an amount, or give the order number)."""
    pending, need = _pending(previous), _need_order(previous)
    earlier = [ex.get("question") or "" for ex in previous or []]
    # « génère-le » juste après avoir parlé d'un code ou d'un avoir : c'est la même demande.
    follow_up = COMMAND.search(question or "") and any(re.search(r"\bavoir|\bcode\b|%", q, re.I) for q in earlier[-3:])
    if not pending and not need and not follow_up and not re.search(r"\bavoir|\bcode\b|%", question or "", re.I):
        return "", None, False
    info = _read(question, orders, pending, need, earlier)
    percent = _percent(info, question, earlier)
    if percent and (info.get("create") or follow_up):
        # Un pourcentage n'est jamais transformé en avoir en euros.
        return _create_percent(info, percent, question, orders, email_text, customer_name, earlier)
    try:
        amount = float(info.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    if pending and info.get("confirm") and (amount <= 0 or abs(amount - pending["amount"]) < 0.01):
        # Samuel's « oui » takes the proposal as it stands: amount, order and exact item.
        amount, info["order"], info["model"] = pending["amount"], pending["order"], pending["model"]
        info["create"] = True
    elif pending and info.get("create") and amount > 0:
        # « non, mets plutôt 150 € » : his amount, on the order and item of the proposal unless he names others.
        info["order"] = info.get("order") or pending["order"]
        info["model"] = info.get("model") or pending["model"]
    elif need:
        # « c'est la commande 13672 » completes the request that was waiting for it.
        info["create"] = True
        info["model"] = info.get("model") or need["model"]
        if amount <= 0:
            figure = re.sub(r"[^\d,.]", "", need["amount"]).replace(",", ".")
            if figure:
                amount = float(figure)
            elif need["amount"] in ("order", "item"):
                info["basis"] = need["amount"]
    if not info.get("create"):
        return "", None, False
    number, ask = _order_number(info, question, orders, email_text, customer_name)
    if not number:
        spec = (f"{amount:.2f} €" if amount > 0 else info.get("basis") or "à valider")
        model = f" · modèle {info['model']}" if info.get("model") else ""
        return "", f"Avoir pas encore créé. {ask} (avoir en attente du numéro de commande · montant : {spec}{model})", True
    if amount <= 0 and info.get("basis") in ("order", "item"):
        # Samuel said what to take: what the customer paid, created without asking again.
        amount, _, exact = _proposal(number, info.get("model"))
        info["model"] = exact or info.get("model")
    if amount <= 0:
        # No amount given: propose what he paid, and wait for Samuel's « oui » (or another amount).
        proposed, detail, exact = _proposal(number, info.get("model"))
        model = f" · modèle {exact or info['model']}" if info.get("model") else ""
        return "", (f"Avant de créer l'avoir, je te propose {retours.euros(proposed)} : le montant payé pour la commande "
                    f"#{number}, frais de port non compris ({detail}). Je le crée ? Réponds « oui », ou donne-moi un "
                    f"autre montant. (avoir à valider : {retours.euros(proposed)} · commande #{number}{model})"), True
    order = avoirs.get_order(number)
    items = order["lineItems"]["nodes"]
    model = info.get("model") or (items[0]["title"] if items else "")
    if info.get("model") and items:
        # Shopify's matcher does not know « noire » is « Noir »: give it the exact line when ours finds one.
        lines = [{"title": i["title"], "variant": i["variantTitle"] or ""} for i in items]
        hit = [l for l in lines if _matches(info["model"], l)]
        if len(hit) == 1:
            model = f"{hit[0]['title']} {hit[0]['variant']}".strip()
    av = avoirs.prepare(number, model, amount=round(amount, 2), model_only=bool(info.get("model_only")))
    if isinstance(info.get("months"), int) and 0 < info["months"] <= 24:
        av["ends_at"] = avoirs._add_months(datetime.now(timezone.utc), info["months"])
    same = next((a for a in av["already"] if a["status"] == "ACTIVE" and abs(a["amount"] - av["amount"]) < 0.01), None)
    if same:
        code, ends, reused = same["code"], same["ends_at"] or av["ends_at"], True
    else:
        code, ends, reused = avoirs.create_code(av), av["ends_at"], False
        print(f"[SAV credit] {code} created for {av['order']} ({av['amount']} €) on Samuel's request")
    shipping = avoirs.create_shipping_code(av) if info.get("free_shipping") and not reused else None
    where = (f"uniquement sur le modèle {av['item']}" if av["model_only"]
             else "sur nos chaussures et ceintures homme")
    block = (f"\n\n--- AVOIR CRÉÉ DANS SHOPIFY À LA DEMANDE DE SAMUEL (à mettre dans le mail tel quel) ---\n"
             f"Code : {code}\nMontant : {avoirs._euros(av['amount'])}\n"
             f"Valable jusqu'au {ends.strftime('%d/%m/%Y')}, {where}, en une seule commande.\n"
             f"Réservé à l'adresse {av['email']} (il doit commander avec cette adresse), non cumulable avec d'autres codes ou promotions."
             + (f"\nCode livraison offerte, à saisir en plus dans le même panier : {shipping}" if shipping else "") + "\n")
    note = (f"Avoir {'déjà existant, repris' if reused else 'créé dans Shopify'} : {code}, {avoirs._euros(av['amount'])}, "
            f"commande {av['order']}, {where}, jusqu'au {ends.strftime('%d/%m/%Y')}"
            + (f", livraison offerte {shipping}" if shipping else "") + ".")
    return block, note, False

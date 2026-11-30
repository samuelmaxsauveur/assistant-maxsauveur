"""The email conversation with a customer, shown on the Erreurs, Retours and Réparations files.

Samuel (30/11/2026): « sur tout ce qui est échange, retour et réparation, comme sur les
réponses clients du SAV, avoir un historique des conversations. Par exemple pour Florian
(13998), il me répond quelque chose mais je ne me souviens plus de la discussion. »

A file knows its Gmail thread and its customer's address(es). The history is that
thread plus every other thread with those addresses in the hello@ mailbox (customers
often answer from a new email), each message cut to its own words. It is read by
file id, never by an address typed in the page: the app has no login.
"""
import re
from datetime import datetime, timezone

import pytz

import database
import gmail as gmail_helper

PARIS = pytz.timezone("Europe/Paris")
MAX_THREADS = 12
MAX_MESSAGES = 40
QUOTE_START = re.compile(r"^\s*(>|De ?:|From ?:|Envoyé ?:|Sent ?:|-{2,}\s*(Original|Message)|_{5,}|Le .+ a écrit|"
                         r"On .+ wrote|Envoyé à partir de|Envoyé de mon|Sent from my|Obtenir Outlook|Get Outlook)", re.I)
# Our automatic acknowledgement: one short line in the history, not its whole text.
AUTO_REPLY = re.compile(r"^(re\s*:\s*)?merci pour votre message - quelques informations utiles", re.I)
_DAYS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")


def _own_words(body):
    """The message without the earlier ones quoted below it."""
    kept = []
    for line in (body or "").splitlines():
        if QUOTE_START.match(line):
            break
        kept.append(line)
    text = "\n".join(kept).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _attachments(payload):
    names = []

    def walk(part):
        if part.get("filename"):
            names.append(part["filename"])
        for p in part.get("parts") or []:
            walk(p)
    walk(payload or {})
    return names


def _addresses(*values):
    out = []
    for v in values:
        v = (v or "").strip().lower()
        if "@" in v and "maxsauveur" not in v and v not in out:
            out.append(v)
    return out


def file_contacts(kind, case_id):
    """(addresses, thread ids, label) of a file, or None when it does not exist."""
    if kind == "erreur":
        c = database.get_logistics_error(case_id)
        return c and (_addresses(c.get("customer_email")), [c.get("thread_id")], f"Erreur #{c.get('order_number')}")
    if kind == "retour":
        c = database.get_client_return(case_id)
        if not c:
            return None
        order = c["data"].get("order") or {}
        return (_addresses(c.get("customer_email"), order.get("email")), [c.get("thread_id")],
                f"Retour #{c.get('order_number')}")
    if kind == "reparation":
        c = database.get_repair_case(case_id)
        return c and (_addresses(c.get("customer_email")), [c.get("thread_id")], c.get("wing_ref"))
    return None


def history(addresses, thread_ids):
    """The messages, oldest first: [{date, direction, who, subject, text, attachments, thread_id}]."""
    service = gmail_helper.get_gmail_service()
    threads = [t for t in thread_ids if t and not str(t).startswith("manual")]
    if addresses:
        q = "{" + " ".join(f"from:{a} to:{a} cc:{a}" for a in addresses) + "}"
        found = service.users().threads().list(userId="me", q=q, maxResults=MAX_THREADS).execute()
        threads += [t["id"] for t in found.get("threads", [])]
    messages = {}
    for tid in list(dict.fromkeys(threads))[:MAX_THREADS + 2]:
        try:
            thread = service.users().threads().get(userId="me", id=tid, format="full").execute()
        except Exception as e:
            print(f"[Conversation] Thread {tid} unreadable: {e}")
            continue
        for m in thread.get("messages", []):
            if "DRAFT" in (m.get("labelIds") or []) or m["id"] in messages:
                continue
            p = gmail_helper.parse_email(m)
            sender = p.get("sender") or ""
            ours = "maxsauveur.com" in sender.lower()
            when = datetime.fromtimestamp((p.get("internal_date") or 0) / 1000, timezone.utc).astimezone(PARIS)
            text = _own_words(p.get("body")) or (m.get("snippet") or "")
            messages[m["id"]] = {
                "ts": p.get("internal_date") or 0,
                "date": f"{_DAYS[when.weekday()]} {when.strftime('%d/%m/%Y %H:%M')}",
                "direction": "sent" if ours else "received",
                "who": "Nous" if ours else (sender.split("<")[0].strip().strip('"') or sender),
                "subject": p.get("subject") or "",
                "text": text[:6000],
                "attachments": _attachments(m.get("payload")),
                "auto": ours and bool(AUTO_REPLY.match(p.get("subject") or "")),
                "thread_id": m.get("threadId"),
            }
    ordered = sorted(messages.values(), key=lambda x: x["ts"])
    return ordered[-MAX_MESSAGES:], len(ordered)

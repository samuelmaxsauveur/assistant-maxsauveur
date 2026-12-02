"""
form_autoreply.py — Réponse automatique aux messages du formulaire de contact Shogun

Gmail répond automatiquement à l'expéditeur technique d'un message. Pour le
formulaire du site, c'est l'adresse de Shogun (bounces+…@getshogun.com) : le
client ne reçoit jamais la réponse automatique de hello@. Ici, on lui envoie
la même, à son adresse réelle (en-tête Reply-To, ou champ « E-mail » du
formulaire).

Le texte est lu à chaque passage dans les réglages Gmail de hello@ : il suffit
de modifier la réponse automatique dans Gmail. Rien ne part quand elle est
désactivée, ni en dehors de ses dates.
"""

import base64
import email.mime.multipart
import email.mime.text
import email.utils
import html
import os
import re
import time
from datetime import datetime, timedelta

import database
import gmail as gmail_helper

QUERY = "from:no-reply@getshogun.com newer_than:2d"

# Heure d'activation décidée par Sam (millisecondes, variable Railway) : aucun
# message du formulaire reçu avant n'est jamais traité. Sans elle, rien ne part.
def _since_ms():
    try:
        return int(os.getenv("FORM_AUTOREPLY_SINCE", "0"))
    except ValueError:
        return 0
ONCE_PER_DAYS = 4          # comme Gmail : une réponse par client tous les 4 jours
OWN_DOMAINS = ("maxsauveur.com", "maxsauveur.fr")


def _init():
    conn = database.get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS form_autoreplies (
                message_id TEXT PRIMARY KEY,
                email      TEXT,
                status     TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()


def _known(message_id):
    conn = database.get_connection()
    try:
        return conn.execute("SELECT 1 FROM form_autoreplies WHERE message_id = ?", (message_id,)).fetchone() is not None
    finally:
        conn.close()


def _answered_recently(addr):
    since = (datetime.now() - timedelta(days=ONCE_PER_DAYS)).isoformat(timespec="seconds")
    conn = database.get_connection()
    try:
        return conn.execute("SELECT 1 FROM form_autoreplies WHERE email = ? AND status = 'sent' AND created_at > ?",
                            (addr, since)).fetchone() is not None
    finally:
        conn.close()


def _record(message_id, addr, status):
    conn = database.get_connection()
    try:
        conn.execute("INSERT OR IGNORE INTO form_autoreplies (message_id, email, status, created_at) VALUES (?, ?, ?, ?)",
                     (message_id, addr, status, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()


def _customer(service, message_id):
    msg = service.users().messages().get(userId="me", id=message_id, format="full").execute()
    headers = {h["name"].lower(): h["value"] for h in msg["payload"]["headers"]}
    addr = gmail_helper.extract_email_address(headers.get("reply-to", "")) if headers.get("reply-to") else ""
    if "@" not in addr or re.search(r"shogun|no-?reply", addr, re.I):
        body = gmail_helper.get_email_body(msg["payload"]) or ""
        addr, _ = gmail_helper.resolve_sender(headers.get("from", ""), body)
    addr = (addr or "").strip().lower()
    if "@" not in addr or re.search(r"shogun|no-?reply", addr) or addr.split("@")[-1] in OWN_DOMAINS:
        return None
    return addr


def _vacation_active(vac):
    if not vac.get("enableAutoReply"):
        return False
    now_ms = time.time() * 1000
    if vac.get("startTime") and now_ms < int(vac["startTime"]):
        return False
    if vac.get("endTime") and now_ms > int(vac["endTime"]):
        return False
    return True


def _send(service, to, vac):
    body_html = vac.get("responseBodyHtml") or ""
    body_text = vac.get("responseBodyPlainText") or ""
    if not body_text and body_html:
        body_text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br\s*/?>|</(p|div)>", "\n", body_html)))
    msg = email.mime.multipart.MIMEMultipart("alternative")
    msg.attach(email.mime.text.MIMEText(body_text, "plain", "utf-8"))
    if body_html:
        msg.attach(email.mime.text.MIMEText(body_html, "html", "utf-8"))
    sender = os.getenv("GMAIL_ADDRESS", "hello@maxsauveur.com")
    msg["From"] = email.utils.formataddr(("Service client de Max Sauveur", sender))
    msg["To"] = to
    msg["Subject"] = vac.get("responseSubject") or "Merci pour votre message"
    msg["Auto-Submitted"] = "auto-replied"      # évite les ping-pong avec d'autres répondeurs
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    service.users().messages().send(userId="me", body={"raw": raw}).execute()


def run():
    """Toutes les 5 minutes : répond aux nouveaux messages du formulaire."""
    try:
        since = _since_ms()
        if not since:
            return
        _init()
        service = gmail_helper.get_gmail_service()
        vac = service.users().settings().getVacation(userId="me").execute()
        found = service.users().messages().list(userId="me", q=QUERY, maxResults=50).execute().get("messages", [])
        new = [m["id"] for m in found if not _known(m["id"])]
        if not _vacation_active(vac):
            # Réponse automatique coupée : ces messages ne seront pas rattrapés plus tard.
            for mid in new:
                _record(mid, None, "autoreply_off")
            return
        for mid in new:
            received = int(service.users().messages().get(userId="me", id=mid, format="minimal").execute()["internalDate"])
            if received < since:
                _record(mid, None, "before_start")
                continue
            addr = _customer(service, mid)
            if not addr:
                _record(mid, None, "no_customer")
            elif _answered_recently(addr):
                _record(mid, addr, "already_answered")
            else:
                _send(service, addr, vac)
                _record(mid, addr, "sent")
                print(f"[Formulaire] Réponse automatique envoyée à {addr}", flush=True)
    except Exception as e:
        print(f"[Formulaire] Auto-reply failed: {e}", flush=True)

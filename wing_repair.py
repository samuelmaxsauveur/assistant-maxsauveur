"""Repair return labels, on the second Wing account (WING_REP_*).

Reproduces Samuel's manual routine: duplicate the template order
#10452_REPARATION (addressed to SSL, the logistics centre), rename it after the
customer's Shopify order, then generate the Colissimo label. The customer uses
that label to send the pair back to SSL.

This account is also synced with Shopify, but its Shopify orders are
incomplete: never look customer orders up here. The only orders read are the
template and our own *_REPARATION references.
"""
import os
import time
from datetime import datetime, timezone

import requests

WING_API_URL = "https://api-developer.wing.eu/v3"
TEMPLATE_REF = "#10452_REPARATION"
REF_SUFFIXES = ["_REPARATION", "_REPARATION_BIS", "_REPARATION_TER",
                "_REPARATION_QUATER", "_REPARATION_5", "_REPARATION_6"]
# Return labels for a preparation error by SSL (wrong pair sent): same
# template, same account, another name so SSL and the Errors page tell them apart.
ERROR_SUFFIXES = ["_ERREUR", "_ERREUR_BIS", "_ERREUR_TER"]


def _gql(query, variables=None, token=None):
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    resp = requests.post(WING_API_URL, json=payload, headers=headers, timeout=30)
    if not resp.ok:
        print(f"[WingRepair] HTTP {resp.status_code}: {resp.text[:500]}")
    resp.raise_for_status()
    return resp.json()


# "rep": the repair account (labels customers send pairs back with).
# "main": the Shopify-linked account, from which SSL ships repaired pairs.
ACCOUNT_ENV = {"rep": "WING_REP_", "main": "WING_"}
_token_cache = {}
TOKEN_TTL = 20 * 60


def _get_token(account="rep"):
    # Wing answers "too-many-attempts" when logins come close together, so one
    # token per account is reused for a while instead of logging in on every call.
    cached = _token_cache.get(account)
    if cached and time.time() - cached["at"] < TOKEN_TTL:
        return cached["value"]
    query = """
    mutation($email: EmailAddress!, $password: String!) {
      createAccessToken(email: $email, password: $password) { accessToken }
    }
    """
    prefix = ACCOUNT_ENV[account]
    variables = {"email": os.getenv(prefix + 'EMAIL'), "password": os.getenv(prefix + 'PASSWORD')}
    for attempt in range(3):
        data = _gql(query, variables)
        token = ((data.get('data') or {}).get('createAccessToken') or {}).get('accessToken')
        if token:
            _token_cache[account] = {"value": token, "at": time.time()}
            return token
        print(f"[WingRepair] Auth attempt {attempt + 1} failed: {data.get('errors')}")
        time.sleep(5)
    raise Exception("Connexion impossible au compte Wing " + ("réparation" if account == "rep" else "principal"))


ORDER_FIELDS = """
  id ref status service
  recipient { firstName lastName company phone email line1 line2 additional city zip countryCode }
  orderProducts { quantity product { designation price weight ean } }
  fulfillmentOrders {
    id status service carrierPickupId carrierPickupName
    parcels { id trackingId labelURL trackingURL status organizationExpeditorId }
  }
"""


def _find_order(token, ref):
    """Exact match on the reference; Wing's search is fuzzy."""
    query = """
    query($search: String!) {
      orders(input: { filter: { search: $search }, limit: 20 }) { """ + ORDER_FIELDS + """ }
    }
    """
    data = _gql(query, {"search": ref.lstrip('#')}, token)
    if 'errors' in data:
        raise Exception(f"Recherche Wing '{ref}' : {data['errors']}")
    orders = (data.get('data') or {}).get('orders') or []
    return next((o for o in orders if (o.get('ref') or '').upper() == ref.upper()), None)


def _pickup_id(token, expeditor_id):
    """The pickup address the template's label was issued from (SSL): the active
    one of its expeditor, the most recent if there are several. Wing removed the
    isLastVersion field in December 2026, which broke every repair label."""
    data = _gql("""
    { organizationPickups(input: { limit: 50 }) { id organizationExpeditorId deactivatedAt createdAt } }
    """, token=token)
    if 'errors' in data:
        raise Exception(f"Adresses d'enlèvement Wing illisibles : {data['errors']}")
    pickups = [p for p in (data.get('data') or {}).get('organizationPickups') or []
               if p['organizationExpeditorId'] == expeditor_id and not p['deactivatedAt']]
    if not pickups:
        raise Exception("Adresse d'enlèvement SSL introuvable sur le compte Wing réparation")
    return max(pickups, key=lambda p: p.get('createdAt') or '')['id']


def _unlabelled_order(order_number, token, suffixes):
    """A repair order already created for this number but left without a label
    (a failed attempt): it is reused instead of creating one more."""
    number = str(order_number).strip().lstrip('#')
    for suffix in suffixes:
        order = _find_order(token, f"#{number}{suffix}")
        if not order:
            return None
        fos = order.get('fulfillmentOrders') or []
        if order.get('status') == 'CREATED' and fos and not fos[0].get('parcels'):
            return order
    return None


def next_free_ref(order_number, token=None, suffixes=REF_SUFFIXES):
    """#13617_REPARATION, or _BIS, _TER... if that order already came back for repair."""
    token = token or _get_token()
    number = str(order_number).strip().lstrip('#')
    for suffix in suffixes:
        ref = f"#{number}{suffix}"
        if not _find_order(token, ref):
            return ref
    raise Exception(f"Trop d'étiquettes déjà créées sur la commande #{number}")


def cancel_label(ref, token=None):
    """Void the label of one of our repair orders; the order itself stays in Wing.

    Refuses anything but our own references, so a typo can never touch a
    customer's Shopify order on this account.
    """
    if not any(ref.upper().endswith(s) for s in REF_SUFFIXES + ERROR_SUFFIXES) and not ref.upper().endswith('_REP'):
        raise Exception(f"{ref} n'est pas une référence de réparation, annulation refusée")
    token = token or _get_token()
    order = _find_order(token, ref)
    if not order:
        raise Exception(f"Commande {ref} introuvable")
    result = _gql("""
    mutation($input: CancelFulfillmentOrderParcelsInput!) {
      cancelFulfillmentOrderParcels(input: $input) {
        fulfillmentOrders { id status parcels { trackingId } }
      }
    }
    """, {"input": {"fulfillmentOrderIds": [fo['id'] for fo in order['fulfillmentOrders']]}}, token)
    if 'errors' in result:
        raise Exception(f"Annulation de {ref} refusée : {result['errors']}")
    fos = result['data']['cancelFulfillmentOrderParcels']['fulfillmentOrders']
    return {"ref": ref, "remaining_parcels": sum(len(fo['parcels']) for fo in fos)}


def create_repair_label(order_number, weight_kg=None, designation=None, suffixes=REF_SUFFIXES):
    """Duplicate the template, rename it, generate the label.

    Returns {ref, order_id, tracking_id, label_url, tracking_url}.
    Every call creates a real, billed Colissimo label.
    """
    token = _get_token()
    template = _find_order(token, TEMPLATE_REF)
    if not template:
        raise Exception(f"Commande modèle {TEMPLATE_REF} introuvable sur le compte Wing réparation")
    service = template['fulfillmentOrders'][0]['service']
    expeditor_id = template['fulfillmentOrders'][0]['parcels'][0]['organizationExpeditorId']
    # Checked before anything is created in Wing: a failure leaves no empty order behind.
    pickup_id = _pickup_id(token, expeditor_id)

    leftover = _unlabelled_order(order_number, token, suffixes)
    if leftover and weight_kg is not None and any(
            abs(float(op['product']['weight'] or 0) - float(weight_kg)) > 0.01 for op in leftover['orderProducts']):
        leftover = None   # another parcel weight: a new order, not the old one
    if leftover:
        ref, order = leftover['ref'], leftover
        fo_id = leftover['fulfillmentOrders'][0]['id']
        print(f"[WingRepair] Reusing {ref}, created earlier without a label")
        return _label(token, ref, order['id'], fo_id, pickup_id)

    ref = next_free_ref(order_number, token, suffixes)

    r = template['recipient']
    recipient = {k: r[k] for k in ('firstName', 'lastName', 'company', 'phone', 'email',
                                   'line1', 'line2', 'additional', 'city', 'zip', 'countryCode') if r.get(k)}
    products = []
    for op in template['orderProducts']:
        p = op['product']
        products.append({
            "designation": designation or p['designation'],
            "price": p['price'],
            "quantity": op['quantity'],
            "weight": weight_kg if weight_kg is not None else p['weight'],
        })
    created = _gql("""
    mutation($input: OrderToCreateInput!) {
      createOrder(input: $input) { id ref fulfillmentOrders { id } }
    }
    """, {"input": {
        "ref": ref,
        "orderedAt": datetime.now(timezone.utc).isoformat(),
        "recipient": recipient,
        "fulfillmentOrders": [{"products": products, "service": service}],
    }}, token)
    if 'errors' in created:
        raise Exception(f"Création de la commande {ref} refusée : {created['errors']}")
    order = created['data']['createOrder']
    fo_id = order['fulfillmentOrders'][0]['id']
    print(f"[WingRepair] Order {ref} created ({order['id']})")
    return _label(token, ref, order['id'], fo_id, pickup_id)


def _label(token, ref, order_id, fo_id, pickup_id):
    """The billed Colissimo label of a repair order."""
    labelled = _gql("""
    mutation($input: CreateFulfillmentParcelInput!) {
      createFulfillmentParcel(input: $input) {
        id status parcels { trackingId labelURL trackingURL }
      }
    }
    """, {"input": {"fulfillmentOrderId": fo_id, "organizationPickupId": pickup_id}}, token)
    if 'errors' in labelled:
        # The order exists but has no label: Samuel can finish it by hand in Wing.
        raise Exception(f"Commande {ref} créée mais étiquette refusée : {labelled['errors']}")
    parcel = labelled['data']['createFulfillmentParcel']['parcels'][-1]
    print(f"[WingRepair] Label for {ref}: {parcel['trackingId']}")

    return {
        "ref": ref,
        "order_id": order_id,
        "tracking_id": parcel['trackingId'],
        "label_url": parcel['labelURL'],
        "tracking_url": parcel.get('trackingURL'),
    }

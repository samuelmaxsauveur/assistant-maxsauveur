import os

from flask import Blueprint, request, jsonify, render_template, send_file, abort

import database
import exchanges
import retours

retours_bp = Blueprint('retours', __name__)

SHOP_ADMIN = "https://admin.shopify.com/store/{shop}/orders/{id}"


def _admin_link(order):
    if not order:
        return None
    shop = (os.getenv('SHOPIFY_SHOP') or 'maxsauveur').split('.')[0]
    return SHOP_ADMIN.format(shop=shop, id=order['legacy_id'])


@retours_bp.route('/retours')
def retours_page():
    all_cases = database.get_client_returns()
    counts = {key: sum(1 for c in all_cases if c['status'] in statuses) for key, _, statuses in retours.STAGES}
    reminders = sum(1 for c in all_cases if c['status'] == 'waiting_client' and c['data'].get('reminder_due'))
    selected_id = request.args.get('id', type=int)
    selected = next((c for c in all_cases if c['id'] == selected_id), None)
    tab = request.args.get('onglet')
    if selected and tab is None:
        tab = next(k for k, _, s in retours.STAGES if selected['status'] in s)
    if tab not in counts:
        # Open on the first step that needs something from Samuel.
        tab = next((k for k in ('a-traiter', 'decision', 'reponse', 'avoir', 'rembourser', 'reexpedier', 'attente') if counts[k]), 'a-traiter')
    statuses = dict((k, s) for k, _, s in retours.STAGES)[tab]
    cases = [c for c in all_cases if c['status'] in statuses]
    if tab == 'attente':
        cases.sort(key=lambda c: not c['data'].get('reminder_due'))
    view = None
    if selected:
        data = selected['data']
        result = retours.analyse(data)
        ids = [c['id'] for c in cases]
        following = ids[ids.index(selected['id']) + 1:] if selected['id'] in ids else []
        view = {
            'case': selected, 'data': data, 'result': result, 'order': data.get('order'),
            'admin_link': _admin_link(data.get('order')),
            'refund_deadline': retours.refund_deadline(data),
            'offer_deadline': retours._offer_deadline(data) if data.get('offer_sent_at') else None,
            'next_id': following[0] if following else None,
            'credit_mismatch': retours.credit_mismatch(data),
            'credit_where': retours._where(bool(data.get('credit_model_only')), result),
            'models': " et ".join(l['title'] for l in result['returned']),
            'tab_of': next(k for k, _, s in retours.STAGES if selected['status'] in s),
            'exchange_items': exchanges.items_of(data.get('exchange')),
        }
    custom = sorted(database.get_all_outbound_templates(), key=lambda t: (t.get('label') or '').lower())
    return render_template('retours.html', tab=tab, stages=retours.STAGES, counts=counts, cases=cases,
                           reminders=reminders, view=view, updated=request.args.get('maj') == '1',
                           templates=retours.templates_for(selected['data'] if selected else {}), custom_templates=custom,
                           credit_templates=retours.CREDIT_TEMPLATES, status_labels=retours.STATUS_LABELS,
                           reasons=retours.REASONS, choices=retours.CHOICES, categories=retours.CATEGORY_LABELS,
                           answers=retours.UNCLAIMED_ANSWERS, reship_suffix=retours.RESHIP_SUFFIXES[0],
                           euros=retours.euros, short_date=retours.short_date, fr_date=retours.fr_date,
                           scheduled_label=retours.scheduled_label)


def _ok(case, **extra):
    return jsonify({'success': True, 'id': case['id'], 'status': case['status'], **extra})


def _fail(e, code=400):
    return jsonify({'success': False, 'error': str(e)}), code


@retours_bp.route('/retours/nouveau', methods=['POST'])
def new_return():
    f = request.files.get('photo')
    if not f:
        return _fail("Aucune photo ni PDF reçu")
    kind = request.form.get('kind') if request.form.get('kind') == retours.UNCLAIMED else None
    raw = f.read()
    if retours.is_pdf(raw):
        # Read in the background: the page follows /retours/pdf/<job> (a scan of 34 slips takes a minute or two).
        try:
            return jsonify({'success': True, 'job': retours.start_pdf(raw, kind)})
        except Exception as e:
            return _fail(f"PDF refusé : {e}")
    try:
        case = retours.create_from_photo(raw, kind)
    except Exception as e:
        print(f"[Retours] New file failed: {e}")
        return _fail(f"Photo illisible : {e}")
    return _ok(case, error=case['data'].get('error'))


@retours_bp.route('/retours/pdf/<job>')
def pdf_job(job):
    state = retours.pdf_job(job)
    if not state:
        return _fail("Lecture du PDF introuvable : le serveur a sans doute redémarré. Regarde l'onglet "
                     "« À traiter » avant de renvoyer le PDF, des fiches ont pu être ouvertes.", 404)
    return jsonify({'success': True, **state})


@retours_bp.route('/retours/<int:case_id>/photo/<name>')
def photo(case_id, name):
    path = retours.photo_path(case_id, name)
    if not path:
        abort(404)
    return send_file(path, mimetype='application/pdf' if name.endswith('.pdf') else 'image/jpeg')


@retours_bp.route('/retours/<int:case_id>/recalculer', methods=['POST'])
def recompute(case_id):
    try:
        case = retours.update(case_id, request.json or {})
    except Exception as e:
        print(f"[Retours] Recompute failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/mail', methods=['POST'])
def prepare_mail(case_id):
    data = request.json or {}
    try:
        case = retours.prepare_mail(case_id, data.get('template') or 'offer',
                                    (data.get('consignes') or '').strip(), data.get('amount'), data.get('scope'))
    except Exception as e:
        print(f"[Retours] Draft failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case, subject=case['data'].get('mail_subject'), body=case['data'].get('mail_body'),
               **retours.conditions_view(case, data.get('template')))


@retours_bp.route('/retours/<int:case_id>/conditions', methods=['POST'])
def conditions(case_id):
    """Reads the instructions and fields, so Samuel confirms the real terms before Shopify is touched."""
    data = request.json or {}
    try:
        case = retours.set_conditions(case_id, data.get('template') or 'credit', (data.get('consignes') or '').strip(),
                                      data.get('amount'), data.get('scope'))
    except Exception as e:
        print(f"[Retours] Conditions failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case, **retours.conditions_view(case, data.get('template')))


@retours_bp.route('/retours/<int:case_id>/avoir', methods=['POST'])
def create_credit(case_id):
    data = request.json or {}
    try:
        stored = database.get_client_return(case_id)['data']
        case = retours.create_credit(case_id, bonus=bool(data.get('bonus')), amount=stored.get('amount_override'))
    except Exception as e:
        print(f"[Retours] Credit failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/avoir/modifier', methods=['POST'])
def update_credit(case_id):
    try:
        case = retours.update_credit(case_id)
    except Exception as e:
        print(f"[Retours] Credit update failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/envoyer', methods=['POST'])
def send(case_id):
    data = request.json or {}
    subject, body = (data.get('subject') or '').strip(), (data.get('body') or '').strip()
    if not subject or not body:
        return _fail("Objet ou message vide")
    try:
        case = retours.send(case_id, data.get('template') or '', subject, body)
    except Exception as e:
        print(f"[Retours] Send failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/programmer', methods=['POST'])
def schedule(case_id):
    data = request.json or {}
    subject, body = (data.get('subject') or '').strip(), (data.get('body') or '').strip()
    if not subject or not body:
        return _fail("Objet ou message vide")
    try:
        case = retours.schedule_mail(case_id, data.get('template') or '', subject, body, data.get('send_at'))
    except Exception as e:
        print(f"[Retours] Scheduling failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/programmer/annuler', methods=['POST'])
def cancel_schedule(case_id):
    return _ok(retours.cancel_scheduled(case_id))


@retours_bp.route('/retours/<int:case_id>/statut', methods=['POST'])
def set_status(case_id):
    status = (request.json or {}).get('status')
    if status not in retours.STATUS_LABELS:
        return _fail("Statut inconnu")
    return _ok(retours.set_status(case_id, status, (request.json or {}).get('note')))


@retours_bp.route('/retours/<int:case_id>/client', methods=['POST'])
def customer_choice(case_id):
    """Samuel reads the answer: the customer takes the credit, the refund, or an exchange."""
    choice = (request.json or {}).get('choice')
    case = database.get_client_return(case_id)
    if not case:
        return _fail("Dossier introuvable", 404)
    try:
        if choice == 'credit':
            bonus = (case['data'].get('offer_kind') or 'bonus') == 'bonus'
            case = retours.create_credit(case_id, bonus=bonus, amount=(request.json or {}).get('amount'))
        elif choice == 'refund':
            case = retours.set_status(case_id, 'to_refund', "le client choisit le remboursement")
        elif choice == 'exchange':
            case = retours.set_status(case_id, 'to_decide', "le client demande un échange",
                                      extra={'reply_choice': 'exchange'})
        else:
            return _fail("Choix inconnu")
    except Exception as e:
        return _fail(e)
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/echange')
def exchange_info(case_id):
    """What the « Échange » section needs: the catalogue, what to preselect, where the order went, the collects."""
    case = database.get_client_return(case_id)
    if not case:
        return _fail("Dossier introuvable", 404)
    out = {'success': True, 'catalogue': [], 'suggestion': {}, 'delivery': {}, 'collects': [], 'warnings': []}
    for key, call in (('catalogue', exchanges.catalogue), ('suggestion', lambda: exchanges.suggestion(case)),
                      ('delivery', lambda: exchanges.delivery(case)), ('collects', exchanges.collects)):
        try:
            out[key] = call()
        except Exception as e:
            print(f"[Retours] Exchange {key} unavailable for file {case_id}: {e}")
            out['warnings'].append(f"{key} : {e}")
    return jsonify(out)


@retours_bp.route('/historique/<kind>/<int:case_id>')
def conversation_history(kind, case_id):
    """The emails with the customer of one file (Erreurs, Retours, Réparations): see conversation.py."""
    import conversation
    contacts = conversation.file_contacts(kind, case_id)
    if not contacts:
        return _fail("Dossier introuvable", 404)
    addresses, threads, label = contacts
    try:
        messages, total = conversation.history(addresses, threads)
    except Exception as e:
        print(f"[Conversation] {kind} {case_id}: {e}")
        return _fail(f"Gmail indisponible : {e}")
    return jsonify({'success': True, 'messages': messages, 'total': total, 'addresses': addresses, 'label': label})


@retours_bp.route('/retours/echange/produit')
def exchange_product():
    try:
        return jsonify({'success': True, 'product': exchanges.product(request.args.get('id', ''))})
    except Exception as e:
        return _fail(e)


@retours_bp.route('/retours/<int:case_id>/echange', methods=['POST'])
def exchange_create(case_id):
    data = request.json or {}
    items = data.get('items') or ([{'variant_id': data['variant_id'], 'quantity': data.get('quantity') or 1}]
                                  if data.get('variant_id') else [])
    if not any(i.get('variant_id') for i in items):
        return _fail("Choisis au moins un article et sa taille")
    try:
        case = exchanges.create(case_id, items, data.get('relay_id') or None, data.get('relay_name') or None,
                                data.get('collect_id') or None)
    except Exception as e:
        print(f"[Retours] Exchange failed for file {case_id}: {e}")
        return _fail(f"{e} · Vérifie dans Wing (compte principal) avant de réessayer.")
    return _ok(case)


@retours_bp.route('/retours/<int:case_id>/relais', methods=['POST'])
def relays(case_id):
    data = request.json or {}
    try:
        found, suggested, missing = retours.find_relays(case_id, data.get('address'), data.get('zip'), data.get('city'))
    except Exception as e:
        print(f"[Retours] Relay search failed for file {case_id}: {e}")
        return _fail(e)
    return jsonify({'success': True, 'relays': found, 'suggested': suggested, 'missing': missing})


@retours_bp.route('/retours/<int:case_id>/recreer', methods=['POST'])
def recreate(case_id):
    data = request.json or {}
    try:
        case = retours.recreate_order(case_id, data.get('relay_id'), data.get('relay_name'))
    except Exception as e:
        print(f"[Retours] Recreating the order failed for file {case_id}: {e}")
        return _fail(e)
    return _ok(case, ref=case['data'].get('reship_ref'))


@retours_bp.route('/retours/<int:case_id>/supprimer', methods=['POST'])
def delete(case_id):
    retours.delete(case_id)
    return jsonify({'success': True})


@retours_bp.route('/retours/verifier', methods=['POST'])
def check_now():
    try:
        retours.tick()
    except Exception as e:
        return _fail(e)
    return jsonify({'success': True})

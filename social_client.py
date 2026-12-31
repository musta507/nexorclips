"""El cliente conecta él mismo sus cuentas con un enlace, sin entrar en la web (31 dic, Mustapha: «cambia lo de la API de TikTok y YouTube y agrega la de publicar»).

Es lo que se les ha explicado a TikTok y a Google: el creador abre su enlace privado, conecta su cuenta en la pantalla de la propia red y la quita
cuando quiera. Quien la conecta es su dueño; el equipo no ve ninguna contraseña. Lo demás del cliente (visto bueno) está en social_posts.py.

- Solo TikTok y YouTube: en Instagram y Facebook hay que elegir entre varias páginas y eso lo hace el equipo desde la ficha.
- El enlace se crea en la ficha del cliente, se puede cambiar y se puede quitar. Quien lo tenga puede conectar y quitar cuentas de ese cliente, nada más.
- La conexión queda a nombre de quien creó el enlace o, si ya no está en el equipo, de un admin.
- Los permisos son los mismos que al conectar desde la ficha: el de publicar solo se pide si está encendido en Ajustes.
"""
import re
import secrets

from flask import abort, flash, jsonify, redirect, render_template, request, session, url_for

import app as A
import official
import social
from app import ApiToken, Campaign, CampaignAccount, ConnectLink, DIST_STATUS, User, admin_required, app, audit, db, test_panel_only

NETS = ("tiktok", "youtube")


def link_url(cid):
    k = ConnectLink.query.filter_by(campaign_id=cid or 0).first()
    return url_for("client_connect", token=k.token, _external=True) if k else ""


app.jinja_env.globals.update(client_connect_url=link_url)


@app.route("/admin/clientes/enlace-conectar", methods=["POST"])
@admin_required
@test_panel_only
def admin_client_connect():
    """Crear, cambiar o quitar el enlace de un cliente."""
    camp, act = social.plan_or_404(request.form.get("did", type=int)), request.form.get("act")
    if not A.plan_can_connect(camp):
        abort(403)
    k = ConnectLink.query.filter_by(campaign_id=camp.id).first()
    if act == "quitar":
        if k:
            db.session.delete(k)
    elif not k:
        db.session.add(ConnectLink(campaign_id=camp.id, token=secrets.token_hex(16), user_id=A.current_user.id))
    elif act == "cambiar":
        k.token, k.user_id = secrets.token_hex(16), A.current_user.id
    audit("enlace_conectar", f"{camp.artist} · {act}")
    db.session.commit()
    return jsonify(ok=True, url=link_url(camp.id))


def _linked(token):
    k = ConnectLink.query.filter_by(token=token).first() if re.fullmatch(r"[a-f0-9]{32}", token) else None
    camp = db.session.get(Campaign, k.campaign_id) if k else None
    if not camp or camp.status != DIST_STATUS:
        abort(404)
    return k, camp


def _tokens(camp):
    """Las cuentas de TikTok y YouTube del cliente que están conectadas: [conexión]."""
    mine = {(a.platform, (a.handle or "").lower()) for a in CampaignAccount.query.filter(CampaignAccount.campaign_id == camp.id, CampaignAccount.platform.in_(NETS))}
    return [t for t in ApiToken.query.filter(ApiToken.platform.in_(NETS)).order_by(ApiToken.id) if (t.platform, (t.handle or "").lower()) in mine]


def _owner(k):
    """A nombre de quién queda la conexión."""
    u = db.session.get(User, k.user_id or 0)
    if not u or not A.admin_can("admin_dist", u):
        u = User.query.filter_by(is_admin=True).order_by(User.id).first()
    return u.id


@app.route("/conecta/<token>")
def client_connect(token):
    k, camp = _linked(token)
    return render_template("conecta.html", camp=camp, token=token, toks=_tokens(camp), nets=[n for n in NETS if A.api_ready(n)], pub=social.publish_on(), NETS=official.LABELS)


@app.route("/conecta/<token>/<platform>")
def client_connect_go(token, platform):
    """A la pantalla de permisos de la red."""
    k, camp = _linked(token)
    if platform not in NETS:
        abort(404)
    state = secrets.token_urlsafe(16)
    session["api_state"] = {"s": state, "p": platform, "link": token, "sb": 1}
    more = social.connect_extra(platform, camp)
    return redirect(official.auth_url(platform, state, A.api_redirect(platform), **({"extra": more} if more else {})))


def came_back(platform, st):
    """La vuelta de la red cuando la cuenta la ha conectado el cliente con su enlace (app.api_callback)."""
    k, camp = _linked(st["link"])
    back = redirect(url_for("client_connect", token=k.token))
    try:
        tk, prof, _id, _handle = A.api_came_back(platform, st)
    except A.ConnectError as e:
        flash(e.msg, e.cat)
        return back
    f, name = A.api_found(prof, tk), official.LABELS[platform]
    conns, _busy = A.plan_join(camp, platform, [f], _owner(k))
    who = A.acc_title(f["name"], f["handle"])
    flash(f"{name} conectado: {who}." if conns else f"{who} ya la ha conectado otra persona. Díselo a tu equipo.", "ok" if conns else "error")
    return back


@app.route("/conecta/<token>/quitar", methods=["POST"])
def client_disconnect(token):
    k, camp = _linked(token)
    tok = next((t for t in _tokens(camp) if t.id == request.form.get("tid", type=int)), None)
    if not tok:
        abort(404)
    name = f"{official.LABELS[tok.platform]} @{tok.handle}"
    A.drop_token(tok, " · con su enlace")
    flash(f"{name} ya no está conectada. Hemos borrado su permiso.", "ok")
    return redirect(url_for("client_connect", token=token))

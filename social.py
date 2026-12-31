"""Lo común de las cuentas conectadas de los clientes cuando la web, además de leer, contesta en ellas (28 dic).

Aquí están los permisos que se piden al conectar, el estado de cada cuenta y el proceso de fondo. Lo que habla con las redes
está en social_api.py; las respuestas automáticas, en social_auto.py. Se carga al final de app.py.
"""
import json
import re
import time

import requests
from flask import abort, g, has_request_context
from flask_login import current_user

import app as A
import social_api
import social_publish
from app import ApiToken, Campaign, CampaignAccount, DIST_STATUS, app, db, get_setting, log

NETS = ("instagram", "facebook", "youtube", "tiktok")
ASK = ("instagram", "facebook")                     # donde se contesta (29 dic, Mustapha: «por ahora solo Instagram y Facebook»). TikTok no deja; YouTube está hecho pero sin usar


OWN_NETS = ("tiktok", "youtube")                    # donde cada clipper puede programar sus vídeos («Programar», clipper_posts.py)


def asks():
    """Redes a las que se les pide también permiso para contestar al conectar (Ajustes, solo el técnico)."""
    return [n for n in (get_setting("social_perms") or "").split(",") if n in ASK]


def publish_on():
    """Redes en las que se puede publicar desde el panel (Ajustes, solo el técnico). Nace sin ninguna: ni se pide el permiso ni sale nada."""
    return [n for n in (get_setting("social_publicar") or "").split(",") if n in NETS]


def connect_extra(platform, camp, own=False, trial=False):
    """Permisos de más al conectar una cuenta de un cliente. A los clippers solo se les pide el de publicar, y solo si van a usar «Programar» (own).
    trial: la cuenta de prueba, que lo ve encendido antes que nadie."""
    if camp is None:
        return tuple(social_publish.scopes(platform)) if own and (trial or platform in publish_on()) and platform in OWN_NETS else ()
    both = (social_api.extra_scopes(platform) if platform in asks() else []) + (list(social_publish.scopes(platform)) if platform in publish_on() else [])
    return tuple(dict.fromkeys(both))


def account_state(acc, what):
    """(¿se puede?, por qué no) de una cuenta para contestar comentarios («comment»), escribir por privado («message») o publicar («publish»)."""
    key = (acc.platform, (acc.handle or "").lower())
    if has_request_context():                          # una pantalla pregunta muchas veces: se leen todas las conexiones de una vez
        tok = next(iter(A.page_tokens().get(key, ())), None)
    else:
        tok = ApiToken.query.filter(ApiToken.platform == key[0], db.func.lower(ApiToken.handle) == key[1]).first()
    if not tok:
        return False, "Sin conectar"
    if tok.status != "ok":
        return False, "Hay que volver a conectarla"
    if not (social_publish.can(acc.platform, tok.scope_set) if what == "publish" else social_api.can(what, acc.platform, tok.scope_set)):
        return False, "Falta el permiso: vuelve a conectarla"
    return True, ""


def plan_or_404(cid):
    camp = db.session.get(Campaign, cid or 0)
    if not camp or camp.status != DIST_STATUS or (camp.private_to and camp.private_to != current_user.id):
        abort(404)
    return camp


def plan_accounts():
    """Las cuentas de cada cliente: [{plan, accs: [{a}]}]."""
    out = []
    plans = A.dist_plans_q().order_by(Campaign.artist).all()
    accs = CampaignAccount.query.filter(CampaignAccount.campaign_id.in_([p.id for p in plans] or [0])).order_by(
        CampaignAccount.platform, CampaignAccount.handle).all()
    for p in plans:
        rows = [{"a": a} for a in accs if a.campaign_id == p.id and a.platform in NETS]
        rows.sort(key=lambda r: NETS.index(r["a"].platform))
        out.append({"plan": p, "accs": rows})
    return out


def nice_error(e):
    """El fallo, en corto. Los de conexión no se copian tal cual: llevan la dirección entera, con la clave de la cuenta dentro."""
    if isinstance(e, requests.RequestException):
        return "La red ha tardado demasiado en responder." if isinstance(e, requests.Timeout) else "No se ha podido conectar con la red."
    s = str(e)
    m = re.search(r'"(?:error_user_msg|message)":\s*"((?:[^"\\]|\\.)*)"', s)
    if m:
        try:
            s = s.split(":", 1)[0] + ": " + json.loads(f'"{m[1]}"')
        except ValueError:
            pass
    return s[:380]


def _loop(name, lock_key, every, *jobs):
    """Proceso de fondo: solo lo lleva uno de los servidores (candado) y un fallo no lo para."""
    lock, leader = A.GlobalLock(lock_key), False
    time.sleep(20)
    while True:
        try:
            with app.app_context():
                leader = leader or lock.acquire()
                if leader:
                    for job in jobs:
                        job()
        except Exception:  # noqa: BLE001
            log.exception("Fallo en el proceso «%s»", name)
            with app.app_context():
                db.session.rollback()
        time.sleep(every if leader else 60)

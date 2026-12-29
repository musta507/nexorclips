"""Qué vídeo trae clientes (29 dic, Mustapha): seguir cada vídeo de un cliente hasta la reserva en la web del cliente, no solo las visitas.

En la web del cliente se pega una línea (/cw.js?c=<código>). Nace apagado: sin crear el código en la ficha del cliente no se mide nada.

De dónde viene cada persona se sabe por el enlace: el que manda el agente por privado y el «enlace que se puede medir» de una publicación dicen el
vídeo exacto; el de la bio, solo la cuenta; y si llega de una red sin enlace nuestro, solo la red. Lo que no se sabe se dice: no se reparte a ojo.

Privacidad (no quitar): sin cookies y sin guardar la IP; quien entra es un número que cambia cada día y es distinto en cada web (_person); solo se
apuntan las visitas que llegan desde las redes; y del contacto, solo de qué tipo fue, nunca lo que se escribe.
"""
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlparse

from flask import Response, abort, flash, redirect, request, url_for

import app as A
import social_plan as L
from app import (AutoEvent, Campaign, SocialPost, Submission, WebVisit, admin_required, app, audit, db, log, test_panel_only)
from social import plan_or_404

GOALS = {"reserva": ("reserva", "reservas"), "formulario": ("formulario", "formularios"), "whatsapp": ("WhatsApp", "WhatsApp"),
         "llamada": ("llamada", "llamadas"), "correo": ("correo", "correos")}      # de más a menos: de una persona se guarda lo mejor que hizo
NOT_WEBS = ("wa.me", "whatsapp.com", "t.me", "calendly.com", "cal.com", "linktr.ee", "beacons.ai", "instagram.com", "tiktok.com", "youtube.com", "facebook.com", "clipprofit.es")
NAMES = {"Instagram": "instagram", "TikTok": "tiktok", "YouTube": "youtube", "Facebook": "facebook"}
SAME_DAY = timedelta(hours=20)


def host(camp):
    """La web del cliente («suweb.com»), si es una web donde se puede pegar el código."""
    h = (urlparse(camp.go_url or "").hostname or "").lower().removeprefix("www.")
    return "" if not h or any(h == x or h.endswith("." + x) for x in NOT_WEBS) else h


def _from(camp, origin):
    h, mine = (urlparse(origin or "").hostname or "").lower(), host(camp)
    return bool(mine) and (h == mine or h.endswith("." + mine))


def _camp(key):
    return Campaign.query.filter_by(web_key=key, status=A.DIST_STATUS).first() if re.fullmatch(r"[a-f0-9]{16}", key or "") else None


def _person(camp, ip, ua):
    return hashlib.sha256(f"{camp.id}|{A._visitor_hash(ip, ua)}".encode()).hexdigest()[:16]


def snippet(camp):
    return f'<script src="{A.public_url("/cw.js")}?c={camp.web_key}" defer></script>' if camp.web_key else ""


@app.route("/cw.js")
def web_script():
    camp = _camp(request.args.get("c", ""))
    body = "/* Este código ya no está en uso. */"
    if camp:
        with open(f"{app.static_folder}/cp-web.js", encoding="utf-8") as f:
            body = f"window.CP_WEB={json.dumps({'c': camp.web_key, 'g': camp.web_thanks or ''})};\n{f.read()}"
    return Response(body, mimetype="application/javascript", headers={"Cache-Control": "public, max-age=300", "Access-Control-Allow-Origin": "*"})


def origin_of(camp, u, ref, ua):
    """De dónde viene: {how, platform, handle, media, url, post_id}, o None si no llega de una red (esas visitas no se guardan)."""
    g = lambda k: str(u.get(k) or "").strip()[:120]
    net = g("utm_source").lower()
    code = g("cp").lower() or g("utm_term").lower().removeprefix("cp-")
    ev = AutoEvent.query.filter_by(code=code[:12], campaign_id=camp.id).first() if code else None
    if ev:
        return {"how": "mensaje", "platform": ev.platform, "handle": ev.handle, "media": ev.media or "", "url": ev.url or ""}
    tag = re.fullmatch(r"cp-[a-z0-9]{8}", g("utm_content"))
    if tag and net in A.PLATFORMS:
        like = [c.contains(tag[0], autoescape=True) for c in (SocialPost.caption, SocialPost.texts_js, SocialPost.first_comment, SocialPost.link)]
        p = SocialPost.query.filter(SocialPost.campaign_id == camp.id, db.or_(*like)).order_by(SocialPost.id.desc()).first()
        return {"how": "enlace" if p else "red", "platform": net, "post_id": p.id if p else None}
    if net in A.PLATFORMS and g("utm_medium") == "bio":
        return {"how": "bio", "platform": net, "handle": g("utm_content")[:100]}
    net = net if net in A.PLATFORMS else NAMES.get(A.traffic_source(str(ref or "")[:300], "", ua)[0], "")
    return {"how": "red", "platform": net} if net else None


@app.route("/api/web", methods=["POST", "OPTIONS"])
def web_event():
    """Avisos de la web de un cliente: «entra» (llega desde sus redes), «logro» (contacta) y «prueba» (el botón «Comprobar»). Solo desde su web."""
    origin = (request.headers.get("Origin") or "").rstrip("/")

    def answer(code=204, ok=True):
        h = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Methods": "POST, OPTIONS", "Access-Control-Allow-Headers": "Content-Type", "Vary": "Origin"} if ok and origin else {}
        return Response(status=code, headers=h)

    if request.method == "OPTIONS":
        return answer()
    d = request.get_json(force=True, silent=True)
    d = d if isinstance(d, dict) else {}
    camp = _camp(str(d.get("c") or ""))
    if not camp or not _from(camp, origin):
        return answer(403, False)
    ua, ip, now = request.headers.get("User-Agent", "")[:400], (request.remote_addr or "")[:64], datetime.utcnow()
    if A._BOT_UA.search(ua) or not A._traffic_allowed("web:" + ip, 120):
        return answer()
    kind, token = d.get("t"), str(d.get("v") or "")
    if not re.fullmatch(r"[a-z0-9]{20}", token):
        return answer(400)
    try:
        if not camp.web_seen or now - camp.web_seen > timedelta(minutes=10) or kind == "prueba":
            camp.web_seen = now
        who = _person(camp, ip, ua)
        last = WebVisit.query.filter(WebVisit.campaign_id == camp.id, db.or_(WebVisit.token == token, db.and_(WebVisit.visitor == who, WebVisit.at > now - SAME_DAY))).order_by(
            (WebVisit.token == token).desc(), WebVisit.id.desc()).first()
        if kind == "entra":
            o = origin_of(camp, d["u"] if isinstance(d.get("u"), dict) else {}, d.get("r"), ua)
            same = lambda: (last.how, last.platform, last.handle, last.media, last.post_id) == (o["how"], o["platform"], o.get("handle", ""), o.get("media", ""), o.get("post_id"))
            # quien ya venía de un vídeo y sigue mirando la web no es una visita nueva, ni pierde su vídeo por recargar desde la misma red
            if o and not (last and (same() or o["how"] == "red" and o["platform"] == last.platform)):
                db.session.add(WebVisit(campaign_id=camp.id, token=token, visitor=who, at=now, **o))
        elif kind == "logro" and d.get("g") in GOALS and last:
            order = list(GOALS)
            if not last.goal or order.index(d["g"]) < order.index(last.goal):
                last.goal, last.goal_at = d["g"], last.goal_at or now
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()
        log.exception("No se pudo guardar un aviso de la web de un cliente")
    return answer()


def stats(camp, start, end):
    """Lo que ha traído cada vídeo entre dos días: {rows, visits, goals, by}. Los que no se sabe de qué vídeo vienen van aparte, dicho así."""
    vs = WebVisit.query.filter(WebVisit.campaign_id == camp.id, WebVisit.at >= L._utc(start), WebVisit.at < L._utc(end + timedelta(days=1))).all()
    posts = {p.id: p for p in SocialPost.query.filter(SocialPost.id.in_({v.post_id for v in vs if v.post_id} or {0}))}
    rows, by = {}, {}
    for v in vs:
        p, title, url = posts.get(v.post_id), "", v.url or ""
        if p:
            t = next((t for t in p.targets if t.platform == v.platform and t.url), None)
            title, url = " ".join((p.title or p.caption or "").split())[:90], t.url if t else ""
        vid = A.viewcounter.video_id(url) if url else ""
        key = (("video", f"{v.platform}:{vid}") if vid else ("post", f"{p.id}:{v.platform}") if p else ("video", f"{v.platform}:{v.media}") if v.how == "mensaje" and v.media else
               ("privado", v.platform) if v.how == "mensaje" else ("bio", f"{v.platform}:{v.handle.lower()}") if v.how == "bio" else ("red", v.platform))
        r = rows.setdefault(key, {"kind": key[0], "key": key[1], "platform": v.platform, "handle": v.handle or "", "title": title, "url": url, "cover": "", "views": None, "visits": 0, "goals": 0, "by": {}})
        r["visits"] += 1
        if v.goal:
            r["goals"] += 1
            r["by"][v.goal], by[v.goal] = r["by"].get(v.goal, 0) + 1, by.get(v.goal, 0) + 1
    keys = {r["key"]: r for r in rows.values() if r["kind"] == "video"}
    for s in Submission.query.filter(Submission.campaign_id == camp.id, Submission.video_key.in_([x for k in keys for x in (k, f"{k}#{camp.id}")] or [""])):
        r = keys[s.video_key.split("#")[0]]
        r.update(title=" ".join((s.caption or "").split())[:90] or r["title"], url=s.url or r["url"], views=s.views, cover=A.public_clip_cover(s) or "", handle=r["handle"] or s.author or "")
    label = A.official.LABELS
    for r in rows.values():
        n = label.get(r["platform"], r["platform"])
        r["what"] = {"video": r["title"] or f"Vídeo de {n}", "post": r["title"] or f"Publicación en {n}", "bio": f"Enlace de la bio de @{r['handle']}", "privado": f"Por privado, en {n}", "red": f"{n}, sin saber qué vídeo"}[r["kind"]]
        r["how"] = goals_text(r["by"])
    out = sorted(rows.values(), key=lambda r: (r["kind"] not in ("video", "post"), -r["goals"], -r["visits"]))
    return {"rows": out, "visits": sum(r["visits"] for r in out), "goals": sum(r["goals"] for r in out), "by": by, "text": goals_text(by)}


def goals_text(by):
    return " · ".join(f"{by[k]} {GOALS[k][by[k] != 1]}" for k in GOALS if by.get(k))


@app.route("/admin/distribucion/<int:did>/web", methods=["POST"])
@admin_required
@test_panel_only
def admin_client_web(did):
    camp, act = plan_or_404(did), request.form.get("act")
    if act == "crear":
        if not host(camp):
            flash("Pon antes la web del cliente en «Web a la que llevan los enlaces». Tiene que ser su página, no un enlace de WhatsApp o de Calendly.", "error")
        elif not camp.web_key:
            camp.web_key, camp.web_seen = secrets.token_hex(8), None
            flash("Código creado. Pégalo en la web del cliente.", "ok")
    elif act == "quitar":
        camp.web_key, camp.web_seen = "", None
        flash("Quitado: la web del cliente ya no se mide.", "ok")
    elif act == "gracias":
        v = (request.form.get("gracias") or "").strip()
        path = urlparse(v if "//" in v else "https://x/" + v.lstrip("/")).path.rstrip("/").lower()[:200] if v else ""
        camp.web_thanks = path
        flash("Guardado." if path or not v else "La página de inicio no puede ser la de gracias: contaría a todo el mundo.", "ok" if path or not v else "error")
    else:
        abort(400)
    audit("web_cliente", f"{camp.artist} · {act}")
    db.session.commit()
    return redirect(url_for("admin_dist", did=did, _anchor="web-cliente"))


def forget(now=None):
    """Las visitas se borran a los 13 meses, como las de la landing."""
    return WebVisit.query.filter(WebVisit.at < (now or datetime.utcnow()) - timedelta(days=A.LANDING_KEEP_DAYS)).delete(synchronize_session=False)

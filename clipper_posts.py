"""«Programar» de los clippers (31 dic, Mustapha: «vuelve a poner la parte de clippers y ahí una función para programar contenido, así es para el público»).

Cada persona conecta sus cuentas de TikTok y YouTube, sube un vídeo suyo, elige cómo sale y le pone día y hora. Sale solo.

Reglas:
- Cada uno ve y toca solo lo suyo: sus cuentas, sus vídeos y sus publicaciones. El equipo no los ve en su panel ni puede usar ese permiso.
- Es aparte de «Publicaciones» del equipo (social_posts.py), que es de los clientes. Solo comparten el motor que habla con las redes.
- Las redes son las mismas que se encienden en Ajustes → «Publicar desde el panel». Con una red apagada pone «Muy pronto» y no se pide su permiso.
- En TikTok, nada viene elegido de antemano: quién lo ve, comentarios, dúos, Stitch y si promociona algo lo marca su dueño cada vez. Lo exige TikTok.
- A los vídeos no se les añade ni marca de agua, ni texto, ni hashtags.
- Los archivos van a Bunny Storage y se borran a los días de publicarse (social_posts.clean_files).
"""
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

import app as A
import official
import social
import social_publish as SP
from app import ApiToken, ClipperPost, SocialFile, app, db

NETS = social.OWN_NETS
OPEN_MAX = 30                   # publicaciones esperando su hora, por persona
DAY_MAX = 40                    # vídeos que puede subir una persona en 24 horas
YT_DAY = 5                      # en YouTube, por persona y día: Google da 100 al día para toda la web
AHEAD = timedelta(days=60)
SOON = timedelta(minutes=2)
STATUS = {"pendiente": ("Programada", "contando"), "publicando": ("Publicando", "contando"), "publicada": ("Publicada", "aprobado"), "error": ("No ha salido", "rechazado")}
YT_PRIV = {"public": "Todo el mundo", "unlisted": "Solo quien tenga el enlace", "private": "Solo tú"}
LOST = "Vuelve a conectar esta cuenta y da permiso para publicar."
LONG = "Esta cuenta no admite vídeos tan largos: elige uno más corto."


# ---------------------------------------------------------------- cuentas y permisos
def trying(uid):
    """¿Es la cuenta de prueba? (Ajustes → «Publicar desde el panel»). Ve «Programar» encendido antes que nadie: TikTok y Google piden un vídeo
    con la función en marcha antes de dar el permiso, y Google dice que se grabe así, sin enseñárselo a los demás."""
    return bool(uid) and A.get_setting("programar_prueba", "") == str(uid)


def trial_mail():
    uid = A.get_setting("programar_prueba", "")
    u = db.session.get(A.User, int(uid)) if uid.isdigit() else None
    return u.email if u else ""


def nets_on():
    """Redes donde ya se puede programar."""
    on = NETS if trying(current_user.id) else social.publish_on()
    return [n for n in NETS if n in on and A.api_ready(n)]


def my_tokens(uid):
    return ApiToken.query.filter(ApiToken.user_id == uid, ApiToken.platform.in_(NETS)).order_by(ApiToken.platform, ApiToken.id).all()


def usable(tok):
    return bool(tok and tok.status == "ok" and SP.can(tok.platform, tok.scope_set))


def has_permit(uid, platform):
    """¿Ya dio permiso para publicar en esa red? Al volver a conectarla se le pide otra vez: si no, lo perdería sin querer."""
    return platform in NETS and any(SP.can(platform, t.scope_set) for t in ApiToken.query.filter_by(user_id=uid, platform=platform))


def only_theirs(tok):
    """¿Es la conexión de un clipper? Su permiso para publicar es solo para lo que programa él."""
    u = db.session.get(A.User, tok.user_id)
    return bool(u and not A.panel_user(u))


def forget(tok):
    """Al desconectar una cuenta, lo que tenía programado en ella ya no sale."""
    for p in ClipperPost.query.filter(ClipperPost.token_id == tok.id, ClipperPost.status.in_(("pendiente", "publicando"))):
        p.status, p.error, p.done_at = "error", "Desconectaste esta cuenta.", datetime.utcnow()
    ClipperPost.query.filter_by(token_id=tok.id).update({"token_id": None}, synchronize_session=False)


# ---------------------------------------------------------------- lo suyo y nada más
def own_file(fid):
    f = db.session.get(SocialFile, fid or 0)
    return f if f and f.clip and f.created_by == current_user.id and not f.gone_at else None


def own_post(pid):
    return ClipperPost.query.filter_by(id=pid, user_id=current_user.id).first() or abort(404)


def zone(name):
    """La zona horaria del navegador, si es una de verdad; si no, la de España."""
    try:
        return ZoneInfo(name).key if name and re.fullmatch(r"[A-Za-z0-9_+\-/]{1,60}", name) else A.APP_TZ
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return A.APP_TZ


def local(p):
    """Cuándo sale, en la hora de quien lo programó."""
    return p.publish_at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone(p.tz)))


app.jinja_env.globals["clip_at"] = local


def shown(f):
    return {"id": f.id, "seconds": round(f.seconds or 0, 1), "mb": round((f.size or 0) / 1048576, 1), "src": url_for("clip_post_video", fid=f.id),
            "mini": url_for("clip_post_mini", fid=f.id)}


@app.route("/programar/subir", methods=["POST"])
@login_required
def clip_post_upload():
    if not nets_on():
        return jsonify(ok=False, error="Todavía no se puede programar."), 400
    if request.form.get("desde") == "0" and SocialFile.query.filter(SocialFile.created_by == current_user.id, SocialFile.clip.is_(True),
                                                                    SocialFile.created_at > datetime.utcnow() - timedelta(days=1)).count() >= DAY_MAX:
        return jsonify(ok=False, error=f"Has subido {DAY_MAX} vídeos hoy. Sigue mañana."), 400
    return P.take_part(shown, clip=True)


@app.route("/programar/mini/<int:fid>", methods=["GET", "POST"])
@login_required
def clip_post_mini(fid):
    f = SocialFile.query.options(db.undefer(SocialFile.mini)).filter_by(id=fid, clip=True, created_by=current_user.id).first()
    return P.mini_of(f)


@app.route("/programar/video/<int:fid>")
@login_required
def clip_post_video(fid):
    return P._watch(own_file(fid))


# ---------------------------------------------------------------- pantallas
@app.route("/programar")
@login_required
def clip_posts():
    uid, on, toks = current_user.id, nets_on(), my_tokens(current_user.id)
    rows = ClipperPost.query.filter_by(user_id=uid)
    wait = rows.filter(ClipperPost.status.in_(("pendiente", "publicando"))).order_by(ClipperPost.publish_at).all()
    done = rows.filter(ClipperPost.status.in_(("publicada", "error"))).order_by(ClipperPost.publish_at.desc()).limit(40).all()
    ids = {p.file_id for p in wait + done}
    pics = {i for (i,) in db.session.query(SocialFile.id).filter(SocialFile.id.in_(ids or {0}), SocialFile.mini.isnot(None))}
    kept = {i for (i,) in db.session.query(SocialFile.id).filter(SocialFile.id.in_(ids or {0}), SocialFile.gone_at.is_(None))}
    return render_template("clip_posts.html", on=on, nets=NETS, toks=toks, usable=usable, ready=any(t.platform in on and usable(t) for t in toks), wait=wait, done=done, pics=pics, kept=kept, ST=STATUS)


def read_form(p, tok, x, form):
    """Pasa el formulario a la publicación. Devuelve qué falta, o nada."""
    f = own_file(form.get("video", type=int))
    if not f:
        return "Sube el vídeo."
    bad = SP.problems(tok.platform, "video", [{"kind": "video", "seconds": f.seconds or 0, "size": f.size or 0}])
    if bad:
        return bad[0]
    p.platform, p.handle, p.token_id, p.file_id, p.tz = tok.platform, tok.handle, tok.id, f.id, zone(form.get("tz", ""))
    p.opts = {k: True for k in ("ia",) + (("yt_kids", "pago") if tok.platform == "youtube" else ()) if form.get(k)}
    if tok.platform == "tiktok":
        got, no = P.tt_choose(x, form)
        if no:
            return no
        p.choice, p.caption, p.title = got, got["text"], ""
    else:
        p.title, p.caption, p.choice = " ".join(form.get("titulo", "").split())[:100], form.get("texto", "").strip().replace("\r\n", "\n")[:SP.CAPTION["youtube"]], {}
        if not p.title:
            return "Ponle un título al vídeo."
        if form.get("ver") not in YT_PRIV:
            return "Elige quién puede ver el vídeo."
        p.opts = {**p.opts, "yt_priv": form["ver"]}
    at, now = P.when_utc(form.get("dia", ""), form.get("hora", ""), p.tz), datetime.utcnow()
    if not at:
        return "Pon el día y la hora."
    if at < now + SOON:
        return "Esa hora ya ha pasado. Pon una más tarde."
    if at > now + AHEAD:
        return f"Como mucho se puede programar a {AHEAD.days} días."
    mine = ClipperPost.query.filter(ClipperPost.user_id == current_user.id, ClipperPost.id != (p.id or 0))
    if mine.filter(ClipperPost.status.in_(("pendiente", "publicando"))).count() >= OPEN_MAX:
        return f"Ya tienes {OPEN_MAX} vídeos esperando su hora."
    if tok.platform == "youtube" and mine.filter(ClipperPost.platform == "youtube", ClipperPost.status != "error", ClipperPost.publish_at > at - timedelta(days=1),
                                                 ClipperPost.publish_at < at + timedelta(days=1)).count() >= YT_DAY:
        return f"En YouTube se pueden programar {YT_DAY} vídeos al día."
    p.publish_at = p.next_at = at
    p.status, p.state, p.tries, p.error, p.started_at, p.done_at = "pendiente", "{}", 0, "", None, None
    return ""


@app.route("/programar/nueva", methods=["GET", "POST"])
@app.route("/programar/<int:pid>", methods=["GET", "POST"])
@login_required
def clip_post(pid=None):
    """Crear una o cambiarla. «cuenta»: en cuál sale; «de»: otra suya, para sacar el mismo vídeo en otra cuenta."""
    p = own_post(pid) if pid else None
    if p and p.status not in ("pendiente", "error"):
        flash("Esa publicación ya no se puede cambiar.", "error")
        return redirect(url_for("clip_posts"))
    on = nets_on()
    toks = [t for t in my_tokens(current_user.id) if t.platform in on and usable(t)]
    base = p or (own_post(request.args.get("de", type=int)) if request.args.get("de", type=int) else None)
    want = request.values.get("cuenta", type=int) or (p.token_id if p else None)
    tok = next((t for t in toks if t.id == want), None) or (toks[0] if toks and not want else None)
    if not tok:
        flash("Conecta antes la cuenta donde quieres publicar." if not toks else LOST, "info")
        return redirect(url_for("clip_posts"))
    form, posted = request.form, request.method == "POST"
    f = own_file(form.get("video", type=int) if posted else request.args.get("video", type=int) or (base.file_id if base else 0))
    x = P.tt_ask(tok, tok, f.seconds or 0 if f else 0, LOST, LONG) if tok.platform == "tiktok" else None
    if posted:
        row = p or ClipperPost(user_id=current_user.id)
        with db.session.no_autoflush:
            bad = read_form(row, tok, x, form)
        if not bad:
            db.session.add(row)
            db.session.commit()
            flash(f"Programado para el {local(row):%d/%m} a las {local(row):%H:%M}.", "ok")
            return redirect(url_for("clip_posts"))
        db.session.rollback()
        flash(bad, "error")
    if x and x["bad"] == LONG:                                  # el formulario se queda: basta con cambiar el vídeo
        x["bad"] = ""
        if not posted:
            flash(LONG, "error")
    k = f"tt{tok.id}_"
    if not posted and base:                                     # lo que ya había puesto, si es la misma cuenta; en otra, solo el vídeo y el texto
        c = base.choice if p and p.token_id == tok.id else {}
        form = {"titulo": base.title or "", "texto": base.caption or "", k + "text": base.caption or "", k + "priv": c.get("priv", ""),
                **{k + n: "1" for n in ("comment", "duet", "stitch", "mine", "paid") if c.get(n)}, **({k + "promo": "1"} if c.get("mine") or c.get("paid") else {}),
                **({"ver": p.opts.get("yt_priv", ""), **{n: "1" for n in ("ia", "yt_kids", "pago") if p.opts.get(n)}} if p and p.token_id == tok.id else {}),
                **({"dia": f"{local(p):%Y-%m-%d}", "hora": f"{local(p):%H:%M}", "tz": p.tz} if p else {})}
    return render_template("clip_post.html", p=p, tok=tok, toks=toks, x=x, f=form, file=shown(f) if f else None, priv=SP.TT_PRIV, yt_priv=YT_PRIV, cap=SP.CAPTION,
                           de=request.args.get("de", type=int), max_mb=P.MAX_MB, chunk=P.CHUNK, today=f"{datetime.utcnow() - timedelta(days=1):%Y-%m-%d}")


@app.route("/programar/<int:pid>/quitar", methods=["POST"])
@login_required
def clip_post_del(pid):
    p = own_post(pid)
    if p.status == "publicando":
        flash("Ya se está publicando: no se puede quitar.", "error")
    else:
        was = p.status
        db.session.delete(p)                                    # el archivo se borra solo en la limpieza del día
        db.session.commit()
        flash("Quitada: ya no se va a publicar." if was == "pendiente" else "Quitada de la lista.", "ok")
    return redirect(url_for("clip_posts"))


# ---------------------------------------------------------------- publicar a su hora
def step(p, now, files):
    """Da un paso en una publicación. Al terminar mal, se avisa a su dueño en la campanita."""
    user, tok = db.session.get(A.User, p.user_id), db.session.get(ApiToken, p.token_id or 0)
    bad = ("Tu cuenta está bloqueada." if not user or user.is_banned else f"Publicar en {official.LABELS[p.platform]} está parado ahora mismo."
           if not A.CLIPPERS_ON or p.platform not in social.publish_on() and not trying(p.user_id) else LOST if not usable(tok) or tok.user_id != p.user_id else "")
    if bad:
        p.status, p.error, p.done_at = "error", bad, now
    else:
        p.handle = tok.handle                                   # por si se ha cambiado el nombre
        P.run_target(p, now, files, tok)
    if p.status == "error":
        p.error = (p.error or "").replace("El cliente tiene que volver a dar el visto bueno", "Edítala y elígelo otra vez")
        A.notify_user(p.user_id, "publicacion", "Un vídeo programado no ha salido", f"{official.LABELS[p.platform]} · @{p.handle}: {p.error}", "/programar")
    db.session.commit()


def run_clips(now=None):
    """Una pasada: publica lo que ya toca. Va en su propio proceso: lo de los clippers no retrasa lo de los clientes."""
    now, files, n = now or datetime.utcnow(), {}, 0
    due = ClipperPost.query.filter(ClipperPost.status.in_(("pendiente", "publicando")), ClipperPost.next_at <= now).order_by(ClipperPost.next_at, ClipperPost.id).limit(10).all()
    try:
        for p in due:
            step(p, now, files)
            n += 1
    finally:
        for path in files.values():
            if os.path.exists(path):
                os.remove(path)
    return n


import social_posts as P  # noqa: E402 — los dos se usan entre sí

if A.PRODUCTION and not os.environ.get("PYTEST_CURRENT_TEST"):
    threading.Thread(target=social._loop, args=("programar", 731952, 20, run_clips), daemon=True, name="programar").start()

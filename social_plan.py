"""Publicaciones: el calendario y todo lo de alrededor (29 dic, Mustapha: «un calendario súper recto, muy feo, muy estático; investiga todas las funciones
que tenga Metricool, mira si encajan con la web y mételas»).

Aquí van el calendario (mes, semana y lista), el día abierto, las ideas, las etiquetas, las notas del equipo, los cambios de varias a la vez, el calendario que
ve el cliente y la música de Instagram. Crear una publicación y publicarla a su hora está en social_posts.py.

- Lo que ya ha salido por fuera del panel también se ve en el calendario: son los vídeos que la web lee de las cuentas (Submission), no se piden a nadie.
- Las mejores horas salen de los vídeos del cliente, cada uno comparado con los de su misma cuenta; si aún hay pocos, de los de todos los clientes, y se dice.
"""
import csv
import io
import math
import os
import re
import secrets
import threading
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from statistics import median
from urllib.parse import urlparse

import requests
from flask import Response, abort, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user
from sqlalchemy.orm import selectinload

import app as A
import official
import social
import social_posts as P
import social_publish as SP
from app import (Campaign, CampaignAccount, SocialFile, SocialLabel, SocialNote, SocialPost, SocialShare, SocialTarget, Submission, admin_required,
                 app, audit, db, log, test_panel_only)
from social import NETS, account_state, plan_or_404

VIEWS = (("mes", "Mes"), ("semana", "Semana"), ("lista", "Lista"))
MONTHS = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre")
WEEK = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
BOARD = (("", "Ideas"), ("haciendo", "En marcha"), ("lista", "Listas para programar"))
STATES = {"programada": "Programadas", "publicada": "Publicadas", "error": "No han salido", "borrador": "Borradores"}
NO_TEXT = {"historia": "Historia", "foto": "Foto sin texto", "carrusel": "Carrusel sin texto", "video": "Vídeo sin texto", "texto": "Sin texto"}
COLORS = 8                      # colores de etiqueta (planificar.css)
CLIPS = 1500                    # vídeos ya publicados que se miran como mucho para un mes


def _day(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def _utc(d):
    return P.when_utc(d.isoformat(), "00:00")


# ---------------------------------------------------------------- fechas señaladas de España
FIXED = {(1, 1): ("🎉", "Año Nuevo"), (1, 6): ("👑", "Reyes"), (1, 7): ("🛍️", "Rebajas de invierno"), (2, 14): ("❤️", "San Valentín"), (3, 8): ("💜", "Día de la Mujer"),
         (3, 19): ("👔", "Día del Padre"), (4, 22): ("🌍", "Día de la Tierra"), (4, 23): ("📚", "Día del Libro"), (5, 1): ("🛠️", "Día del Trabajo"),
         (5, 17): ("🌐", "Día de Internet"), (6, 5): ("🌱", "Medio Ambiente"), (6, 21): ("🎵", "Día de la Música"), (6, 24): ("🔥", "San Juan"),
         (6, 28): ("🏳️‍🌈", "Día del Orgullo"), (7, 1): ("🛍️", "Rebajas de verano"), (7, 17): ("😀", "Día del Emoji"), (8, 15): ("⛱️", "La Asunción"),
         (8, 19): ("📷", "Día de la Fotografía"), (10, 1): ("☕", "Día del Café"), (10, 4): ("🐶", "Día de los Animales"), (10, 10): ("🧠", "Salud Mental"),
         (10, 12): ("🇪🇸", "Día de la Hispanidad"), (10, 31): ("🎃", "Halloween"), (11, 1): ("🕯️", "Todos los Santos"), (11, 19): ("🧔", "Día del Hombre"),
         (12, 6): ("📜", "La Constitución"), (12, 8): ("🎄", "La Inmaculada"), (12, 22): ("🎱", "Lotería de Navidad"), (12, 24): ("🎅", "Nochebuena"), (12, 25): ("🎁", "Navidad"),
         (12, 28): ("🤡", "Los Inocentes"), (12, 31): ("🍇", "Nochevieja")}
TAXES = {(1, 30): "Fin del IVA del 4.º trimestre", (4, 20): "Fin del IVA del 1.er trimestre", (6, 30): "Fin de la Renta", (7, 20): "Fin del IVA del 2.º trimestre",
         (10, 20): "Fin del IVA del 3.er trimestre"}


def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(y, f // 31, f % 31 + 1)


def _nth(y, m, weekday, n):
    """El n-ésimo lunes, martes… de un mes; con n = -1, el último."""
    if n < 0:
        d = (date(y, m, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return d - timedelta(days=(d.weekday() - weekday) % 7)
    d = date(y, m, 1)
    return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))


def special(year):
    """{día: [(emoji, nombre)]} de un año."""
    out = {}

    def add(d, *x):
        out.setdefault(d, []).append(x)
    for (m, d), x in FIXED.items():
        add(date(year, m, d), *x)
    e, black = easter(year), _nth(year, 11, 3, 4) + timedelta(days=1)
    for d, *x in ((e - timedelta(days=47), "🎭", "Carnaval"), (e - timedelta(days=3), "✝️", "Jueves Santo"), (e - timedelta(days=2), "✝️", "Viernes Santo"),
                  (e, "🐣", "Domingo de Resurrección"), (_nth(year, 5, 6, 1), "💐", "Día de la Madre"), (_nth(year, 1, 0, 3), "😔", "Blue Monday"),
                  (black, "🏷️", "Black Friday"), (black + timedelta(days=3), "💻", "Cyber Monday"),
                  (_nth(year, 3, 6, -1), "🕒", "Cambio de hora"), (_nth(year, 10, 6, -1), "🕒", "Cambio de hora")):
        add(d, *x)
    for (m, d), name in TAXES.items():                       # si cae en fin de semana, el plazo acaba el lunes
        x = date(year, m, d)
        add(x + timedelta(days=(7 - x.weekday()) % 7 if x.weekday() > 4 else 0), "🧾", name)
    return out


def specials(a, b):
    return {d: x for y in {a.year, b.year} for d, x in special(y).items() if a <= d <= b}


# ---------------------------------------------------------------- lo que han hecho los vídeos ya publicados
def _norm(text):
    return re.sub(r"[#@]\S+|\W+", "", (text or "").lower())[:40]


def heat(ids, net=""):
    """Qué horas de la semana funcionan mejor. {"grid": 7 días × 24 horas de 0 a 1, "best": {día: hora}, "top": [(día, hora)], "own": si es del cliente}
    o None si aún no hay vídeos bastantes. Cada vídeo cuenta por el puesto en que quedó entre los de su cuenta, no por sus visitas: así una cuenta grande no manda."""
    def ask(which):
        q = db.session.query(Submission.posted_at, Submission.views, Submission.platform, Submission.author).filter(
            Submission.campaign_id.in_(which or [0]), Submission.posted_at.isnot(None), Submission.posted_at > datetime.utcnow() - timedelta(days=365), Submission.status != "rechazado")
        by, cells = {}, {}
        for at, v, p, who in (q.filter(Submission.platform == net) if net else q).order_by(Submission.posted_at.desc()).limit(5000):
            by.setdefault((p, (who or "").lower()), []).append((v or 0, at))
        for rows in by.values():
            order = sorted(v for v, _ in rows)
            if len(rows) < 5 or order[0] == order[-1]:
                continue
            for v, at in rows:
                loc, c = A._local(at), (bisect_left(order, v) + bisect_right(order, v) - 1) / 2 / (len(order) - 1)
                n, s = cells.get((loc.weekday(), loc.hour), (0, 0))
                cells[loc.weekday(), loc.hour] = (n + 1, s + c)
        return cells, sum(n for n, _ in cells.values())

    def work():
        (cells, n), own = ask(ids), True
        if n < 20:
            (cells, n), own = ask([p.id for p in A.dist_plans_q()]), False
        if n < 20:
            return None
        grid = []
        for d in range(7):
            row = []
            for h in range(24):
                w = s = 0
                for (d2, h2), (k, c) in cells.items():       # las horas de al lado y los otros días también dicen algo
                    dh = min(abs(h - h2), 24 - abs(h - h2))
                    if dh < 4:
                        x = math.exp(-dh * dh / 2) * (1 if d == d2 else .25)
                        w, s = w + x * k, s + x * c
                row.append((s + .5 * 2) / (w + 2) if w >= .8 else None)
            grid.append(row)
        vals = [v for r in grid for v in r if v is not None]
        lo, hi = min(vals), max(vals)
        grid = [[round(((v - lo) / (hi - lo or 1)) ** 1.6, 2) if v is not None else 0 for v in r] for r in grid]
        best = {d: max(range(7, 24), key=lambda h: (grid[d][h], -abs(h - 19))) for d in range(7) if max(grid[d][7:]) > 0}
        top = sorted(((d, h) for d in range(7) for h in range(7, 24) if grid[d][h] > 0), key=lambda x: -grid[x[0]][x[1]])
        return {"grid": grid, "best": best, "top": top[:3], "own": own}
    return A.ttl_cache(f"calor:{','.join(map(str, sorted(ids)))}:{net}", 900, work)


def top_tags(cid):
    """Los hashtags de los vídeos de un cliente, con las visitas normales de cada uno: [(hashtag, visitas, veces)]."""
    def work():
        by = {}
        for text, v in db.session.query(Submission.caption, Submission.views).filter(Submission.campaign_id == cid, Submission.status != "rechazado").order_by(Submission.posted_at.desc()).limit(600):
            for t in {x.lower() for x in re.findall(r"#\w{2,40}", text or "")}:
                by.setdefault(t, []).append(v or 0)
        return sorted(((t, int(median(v)), len(v)) for t, v in by.items() if len(v) > 1), key=lambda x: -x[1])[:16]
    return A.ttl_cache(f"tags:{cid}", 900, work)


def _key(t):
    """La clave con la que la web lee ese vídeo («instagram:Abc»), a partir del enlace de lo que publicamos."""
    v = A.viewcounter.video_id(t.url) if t.url else ""
    return f"{t.platform}:{v}" if v else ""


def results(posts):
    """Lo que llevan hecho las publicaciones que salieron del panel: {publicación: {"views", "likes", "comments", "by": {destino: vídeo}}}. Las lee la web con las demás."""
    keys = {k: (p, t) for p in posts for t in p.targets if t.status == "publicada" for k in [_key(t)] if k}
    out = {}
    for s in Submission.query.filter(Submission.video_key.in_([x for k, (p, _t) in keys.items() for x in (k, f"{k}#{p.campaign_id}")] or [""])):
        p, t = keys.get(s.video_key.split("#")[0], (None, None))
        if p:
            r = out.setdefault(p.id, {"views": 0, "likes": 0, "comments": 0, "by": {}})
            for k in ("views", "likes", "comments"):
                r[k] += getattr(s, k) or 0
            r["by"][t.id] = s
    return out


def clips(ids, a, b, net="", acc=None, skip=()):
    """Los vídeos que ya salieron por fuera del panel entre dos momentos, juntos los que son el mismo vídeo el mismo día en varias redes."""
    q = Submission.query.filter(Submission.campaign_id.in_(ids or [0]), Submission.posted_at >= a, Submission.posted_at < b, Submission.status != "rechazado")
    if net:
        q = q.filter(Submission.platform == net)
    if acc:
        q = q.filter(Submission.platform == acc.platform, db.func.lower(Submission.author) == acc.handle.lower())
    groups = {}
    for s in q.order_by(Submission.posted_at.desc()).limit(CLIPS):
        if s.video_key.split("#")[0] not in skip:
            groups.setdefault((s.campaign_id, A._local(s.posted_at).date(), _norm(s.caption) or s.id), []).append(s)
    names, out = dict(db.session.query(Campaign.id, Campaign.artist).filter(Campaign.id.in_(ids or [0]))), []
    for (cid, _d, _t), subs in groups.items():
        subs.sort(key=lambda s: -(s.views or 0))
        cover = next((s for s in subs if s.thumb_ok or s.platform == "youtube" or s.video_guid), subs[0])
        out.append({"what": "clip", "id": subs[0].id, "at": A._local(min(s.posted_at for s in subs)), "img": A.clip_thumb(cover), "text": subs[0].caption or "Vídeo sin texto", "kind": "video",
                    "nets": list(dict.fromkeys(s.platform for s in subs)), "st": "publicada", "ask": "", "views": sum(s.views or 0 for s in subs), "likes": sum(s.likes or 0 for s in subs),
                    "comments": sum(s.comments or 0 for s in subs), "cid": cid, "camp": names.get(cid, ""), "url": subs[0].url, "links": [(s.platform, s.url, s.views or 0) for s in subs],
                    "labels": [], "notes": 0, "drag": False})
    return out


# ---------------------------------------------------------------- lo que se pinta en el calendario
def covers(posts):
    """La imagen pequeña de cada publicación: su portada o la de su primer archivo."""
    firsts = {p.id: p.files[0] for p in posts if p.files}
    have = {i for (i,) in db.session.query(SocialFile.id).filter(SocialFile.id.in_(list(firsts.values()) or [0]), SocialFile.mini.isnot(None))}
    return {p.id: url_for("post_cover", token=p.token) if p.cover_ok else url_for("admin_post_mini", fid=firsts[p.id])
            for p in posts if p.cover_ok or firsts.get(p.id) in have}


def as_item(p, minis, res=None, notes=None, at=None):
    r = (res or {}).get(p.id) or {}
    return {"what": "post", "id": p.id, "at": A._local(at or p.publish_at) if at or p.publish_at else None, "img": minis.get(p.id, ""), "text": p.caption or p.title or NO_TEXT[p.kind], "kind": p.kind,
            "nets": list(dict.fromkeys(t.platform for t in p.targets)), "st": p.status, "ask": p.ask if p.status == "programada" else "", "views": r.get("views", 0), "likes": r.get("likes", 0),
            "comments": r.get("comments", 0), "cid": p.campaign_id, "camp": p.campaign.artist, "url": url_for("admin_post", pid=p.id), "links": [(t.platform, t.url, 0) for t in p.targets if t.url],
            "labels": p.labels, "notes": (notes or {}).get(p.id, 0), "drag": p.status in ("programada", "borrador"), "p": p}


def posts_q(ids, camps=True):
    """Las publicaciones de unos clientes con sus destinos. camps=False: los clientes ya están leídos en esta página."""
    return SocialPost.query.filter(SocialPost.campaign_id.in_(ids or [0])).options(selectinload(SocialPost.targets), *([selectinload(SocialPost.campaign)] if camps else []))


def gather(ids, a, b, net="", kind="", state="", label=0, clips_too=True, camps=True):
    """Todo lo que hay entre dos momentos, por orden de hora: publicaciones y vídeos que ya salieron por su cuenta."""
    q = posts_q(ids, camps).filter(SocialPost.publish_at >= a, SocialPost.publish_at < b)
    if net:
        q = q.filter(SocialPost.targets.any(SocialTarget.platform == net))
    if kind:
        q = q.filter(SocialPost.kind == kind)
    if state:
        q = q.filter(SocialPost.status.in_({"programada": ("programada", "publicando"), "error": ("error", "parcial")}.get(state, (state,))))
    posts = [p for p in q.order_by(SocialPost.publish_at, SocialPost.id) if not label or label in p.labels]
    done = [p for p in posts if p.status in ("publicada", "parcial")]
    res, notes = results(done) if done else {}, {}
    for (pid,) in db.session.query(SocialNote.post_id).filter(SocialNote.post_id.in_([p.id for p in posts] or [0])):
        notes[pid] = notes.get(pid, 0) + 1
    minis = covers(posts)
    out = [as_item(p, minis, res, notes) for p in posts]
    if clips_too and not label and state in ("", "publicada") and kind in ("", "video"):
        near = SocialTarget.query.join(SocialPost).filter(SocialPost.campaign_id.in_(ids or [0]), SocialTarget.url != "", SocialTarget.done_at >= a - timedelta(days=2), SocialTarget.done_at < b + timedelta(days=2))
        out += clips(ids, a, b, net, skip={_key(t) for t in near})
    return sorted(out, key=lambda x: (x["at"], x["what"] == "clip", x["id"]))


def lanes(items):
    """En la semana, las que coinciden de hora van una al lado de otra: a cada una se le pone su sitio («lane») y entre cuántas se reparten («of»)."""
    group, end = [], None

    def close():
        for x in group:
            x["of"] = max(y["lane"] for y in group) + 1
    for x in items:
        m = x["at"].hour * 60 + x["at"].minute
        if end is not None and m >= end:
            close()
            group, end = [], None
        busy = {y["lane"] for y in group if y["m"] + 60 > m}
        x["m"], x["lane"] = m, next(i for i in range(len(busy) + 1) if i not in busy)
        group.append(x)
        end = max(end or 0, m + 60)
    close() if group else None
    return items


def pack(items):
    """En la semana de quien publica mucho: si en un día coinciden más de dos, lo que ya salió por fuera del panel se junta por horas en una sola ficha."""
    lanes(items)
    if not any(x["of"] > 2 for x in items):
        return items
    hours, out = {}, [x for x in items if x["what"] != "clip"]
    for x in items:
        if x["what"] == "clip":
            hours.setdefault(x["at"].hour, []).append(x)
    for h, xs in hours.items():
        out.append({**max(xs, key=lambda x: x["views"]), "at": xs[0]["at"].replace(minute=0), "pack": len(xs), "views": sum(x["views"] for x in xs)})
    return lanes(sorted(out, key=lambda x: x["at"]))


def _plans():
    """(clientes que se ven, el elegido o None, sus números)."""
    plans = A.dist_plans_q().order_by(Campaign.artist).all()
    cli = request.args.get("cliente", type=int)
    cli = cli if any(p.id == cli for p in plans) else None
    return plans, cli, [cli] if cli else [p.id for p in plans]


def day_notes(ids, a, b):
    """{día: [nota]} de unos clientes. Las que no son de ningún cliente salen siempre."""
    out = {}
    for n in SocialNote.query.filter(SocialNote.post_id.is_(None), SocialNote.day >= a, SocialNote.day <= b, db.or_(SocialNote.campaign_id.is_(None), SocialNote.campaign_id.in_(ids or [0]))).order_by(SocialNote.id):
        out.setdefault(n.day, []).append(n)
    return out


def labels_all():
    return SocialLabel.query.order_by(SocialLabel.name).all()


@app.route("/admin/publicaciones")
@admin_required
@test_panel_only
def admin_posts():
    arg, today, now = request.args, A._local().date(), datetime.utcnow()
    plans, cli, ids = _plans()
    net, kind = arg.get("red") if arg.get("red") in NETS else "", arg.get("tipo") if arg.get("tipo") in SP.KINDS else ""
    state, tags = arg.get("estado") if arg.get("estado") in STATES else "", labels_all()
    label = next((t.id for t in tags if t.id == arg.get("etiqueta", type=int)), 0)
    out_ = arg.get("fuera") != "no"
    m = re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", arg.get("mes", ""))
    view = arg.get("ver") if arg.get("ver") in dict(VIEWS) else "mes" if m else "semana"      # se abre en la semana de hoy; un enlace a un mes abre ese mes
    if view == "semana":
        first = _day(arg.get("dia")) or today
        first -= timedelta(days=first.weekday())
        nxt, prev = first + timedelta(days=7), first - timedelta(days=7)
        last = nxt - timedelta(days=1)
        name = f"{first.day}{'' if first.month == last.month else ' ' + A.MESES_ES[first.month - 1]} – {last.day} {A.MESES_ES[last.month - 1]} {last.year}"
        start, end = first, nxt
    else:
        first = date(int(m[1]), int(m[2]), 1) if m else today.replace(day=1)
        nxt, prev = (first + timedelta(days=32)).replace(day=1), (first - timedelta(days=1)).replace(day=1)
        name = f"{MONTHS[first.month - 1]} {first.year}"
        start, end = (first, nxt) if view == "lista" else (first - timedelta(days=first.weekday()), nxt + timedelta(days=(7 - nxt.weekday()) % 7))
    items = gather(ids, _utc(start), _utc(end), net, kind, state, label, out_, camps=False)
    days = {}
    for x in items:
        days.setdefault(x["at"].date(), []).append(x)
    hot, low = heat(ids, net), 8                             # también en la lista: «Lo próximo» enseña las mismas horas en las tres vistas
    if view == "semana":
        days = {d: pack(x) for d, x in days.items()}
        low = min([8] + [x["at"].hour for x in items])
    inside = [x for x in items if first <= x["at"].date() < nxt]
    stats = {"wait": sum(x["st"] in ("programada", "publicando") for x in inside), "done": sum(x["st"] in ("publicada", "parcial") for x in inside), "views": sum(x["views"] for x in inside)}
    # «Lo próximo» y los siete días que vienen no dependen de los filtros
    soon = [x for x in gather(ids, now, _utc(today + timedelta(days=7)), clips_too=False, camps=False) if x["st"] in ("programada", "publicando")]
    ahead = soon[0] if soon else None
    if not ahead:
        p = posts_q(ids).filter(SocialPost.status == "programada", SocialPost.publish_at > now).order_by(SocialPost.publish_at).first()
        ahead = as_item(p, covers([p])) if p else None
    at_now = A._local().hour

    def best(d):                                             # la mejor hora de ese día, si aún no ha pasado
        h = (hot or {}).get("best", {}).get(d.weekday())
        return h if h is not None and (d > today or h > at_now) else None
    strip = [{"d": d, "its": [x for x in soon if x["at"].date() == d], "hour": best(d)} for d in (today + timedelta(days=i) for i in range(7))]
    accs = CampaignAccount.query.filter(CampaignAccount.campaign_id.in_(ids or [0])).all()
    on = social.publish_on()
    ready = any(a.platform in on and account_state(a, "publish")[0] for a in accs)

    def go(**k):
        now_ = {"cliente": cli, "ver": view if view != "semana" else None, "red": net, "tipo": kind, "estado": state, "etiqueta": label or None, "fuera": None if out_ else "no",
                **({"dia": first.isoformat()} if view == "semana" else {"mes": f"{first:%Y-%m}"} if first != today.replace(day=1) else {})}
        return url_for("admin_posts", **{a: b for a, b in {**now_, **k}.items() if b})
    move = (lambda d: go(dia=d.isoformat())) if view == "semana" else (lambda d: go(mes=f"{d:%Y-%m}"))
    return render_template("admin/posts.html", plans=plans, cli=cli, view=view, views=VIEWS, net=net, nets=[n for n in NETS if any(a.platform == n for a in accs)], kind=kind, kinds=SP.KINDS,
                           state=state, states=STATES, label=label, tags=tags, tag={t.id: t for t in tags}, out=out_, filters=sum(map(bool, (net, kind, state, label))) + (not out_),
                           first=first, last=nxt - timedelta(days=1), today=today, now=A._local(), name=name, go=go, back=move(prev), fwd=move(nxt),
                           grid=[start + timedelta(days=i) for i in range((end - start).days)], days=days, count=len(inside), stats=stats, ahead=ahead, strip=strip, best_of=best, hot=hot, low=low,
                           dates=specials(start, end), notes=day_notes(ids, start, end), todo=P.todo_items(ids), status=P.STATUS, wd=WEEK, share=share_url(cli),
                           no="almacen" if not P.storage_ok() else "apagado" if not on else "cuentas" if not ready else "")


@app.route("/admin/publicaciones/dia")
@admin_required
@test_panel_only
def admin_posts_day():
    """Un día abierto: lo que hay, sus notas y a qué hora conviene. Es un trozo de página que se mete en la ventana del calendario."""
    d = _day(request.args.get("dia")) or abort(404)
    _plans_, cli, ids = _plans()
    hot, now = heat(ids), A._local()
    ideas = posts_q(ids).filter(SocialPost.status == "borrador", SocialPost.publish_at.is_(None)).order_by((SocialPost.board == "lista").desc(), SocialPost.id.desc()).limit(8).all()
    minis = covers(ideas)
    hours = sorted(sorted(range(7, 24), key=lambda h: -hot["grid"][d.weekday()][h])[:3]) if hot and max(hot["grid"][d.weekday()]) > 0 else []
    return render_template("admin/posts_dia.html", d=d, today=now.date(), its=gather(ids, _utc(d), _utc(d + timedelta(days=1))), dates=specials(d, d).get(d, []), notes=day_notes(ids, d, d).get(d, []),
                           hours=[h for h in hours if d > now.date() or h > now.hour], own=hot and hot["own"], cli=cli, tag={t.id: t for t in labels_all()}, status=P.STATUS, wd=WEEK,
                           month=MONTHS[d.month - 1].lower(), many=len(ids) > 1, ideas=[as_item(p, minis) for p in ideas])


# ---------------------------------------------------------------- notas y etiquetas
@app.route("/admin/publicaciones/nota", methods=["POST"])
@admin_required
@test_panel_only
def admin_posts_note():
    form = request.form
    if form.get("act") == "borrar":
        n = db.session.get(SocialNote, form.get("id", type=int) or 0) or abort(404)
        if n.campaign_id:
            plan_or_404(n.campaign_id)
        db.session.delete(n)
        db.session.commit()
        return jsonify(ok=True)
    text, pid, day = form.get("texto", "").strip()[:1000], form.get("pid", type=int), _day(form.get("dia"))
    if not text:
        return jsonify(ok=False, error="Escribe la nota."), 400
    post = P.post_or_404(pid) if pid else None
    if not post and not day:
        abort(400)
    cid = post.campaign_id if post else plan_or_404(form.get("did", type=int)).id if form.get("did", type=int) else None
    n = SocialNote(campaign_id=cid, post_id=pid, day=None if post else day, text=text, user_id=current_user.id)
    db.session.add(n)
    db.session.commit()
    return jsonify(ok=True, id=n.id, text=n.text, who=current_user.name or "")


@app.route("/admin/publicaciones/etiquetas", methods=["POST"])
@admin_required
@test_panel_only
def admin_posts_label():
    """Crear, cambiar o borrar una etiqueta."""
    form, name = request.form, " ".join(request.form.get("nombre", "").split())[:40]
    t = db.session.get(SocialLabel, form.get("id", type=int) or 0)
    if form.get("act") == "borrar":
        t = t or abort(404)
        for p in SocialPost.query.filter(SocialPost.labels_js.like(f"%{t.id}%")):
            p.labels = [x for x in p.labels if x != t.id]
        db.session.delete(t)
        db.session.commit()
        return jsonify(ok=True)
    if not name:
        return jsonify(ok=False, error="Ponle un nombre."), 400
    if SocialLabel.query.filter(db.func.lower(SocialLabel.name) == name.lower(), SocialLabel.id != (t.id if t else 0)).first():
        return jsonify(ok=False, error="Ya hay una con ese nombre."), 400
    color = form.get("color", type=int) or 0
    if not t:
        t = SocialLabel(color=SocialLabel.query.count() % COLORS + 1)
        db.session.add(t)
    t.name, t.color = name, color if 1 <= color <= COLORS else t.color
    db.session.commit()
    return jsonify(ok=True, id=t.id, name=t.name, color=t.color)


# ---------------------------------------------------------------- ideas y borradores
@app.route("/admin/publicaciones/ideas", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_posts_ideas():
    """Los borradores, en tres columnas. Una idea es un borrador con solo el título."""
    form = request.form
    if request.method == "POST":
        col = form.get("col") if form.get("col") in dict(BOARD) else ""
        if form.get("act") == "mover":
            p = P.post_or_404(form.get("pid", type=int))
            if p.status != "borrador":
                return jsonify(ok=False, error="Esa ya no es un borrador."), 400
            p.board = col
            db.session.commit()
            return jsonify(ok=True)
        camp, name = plan_or_404(form.get("did", type=int)), " ".join(form.get("idea", "").split())[:100]
        if name:
            n = P.new_post(camp, current_user.id)
            n.title, n.board = name, col
            db.session.commit()
        return redirect(url_for("admin_posts_ideas", cliente=request.args.get("cliente", type=int)))
    plans, cli, ids = _plans()
    rows = posts_q(ids).filter(SocialPost.status == "borrador").order_by(SocialPost.id.desc()).limit(300).all()
    minis, notes, tags = covers(rows), {}, labels_all()
    for (pid,) in db.session.query(SocialNote.post_id).filter(SocialNote.post_id.in_([p.id for p in rows] or [0])):
        notes[pid] = notes.get(pid, 0) + 1
    cols = [{"k": k, "name": n, "its": [as_item(p, minis, None, notes) for p in rows if (p.board or "") == k]} for k, n in BOARD]
    return render_template("admin/posts_ideas.html", plans=plans, cli=cli, cols=cols, tag={t.id: t for t in tags}, total=len(rows))


# ---------------------------------------------------------------- varias a la vez, desde la lista
def _back(default):
    """A dónde volver: solo direcciones de «Publicaciones»."""
    u = request.form.get("volver", "")
    return u if re.match(r"/admin/publicaciones(?:[/?]|$)", u) else default


def copy_to(p, camp, usual):
    """Una copia en otro cliente, en borrador y con las cuentas que usa ese cliente."""
    n = P.clone(p)
    n.campaign_id, n.campaign, n.targets = camp.id, camp, []
    want = usual.get(camp.id, set())
    P.set_targets(n, [a for a in CampaignAccount.query.filter_by(campaign_id=camp.id) if (a.platform, a.handle.lower()) in want and p.kind in SP.WHERE.get(a.platform, ())])
    n.publish_at = p.publish_at if p.publish_at and p.publish_at > datetime.utcnow() else None
    return n


@app.route("/admin/publicaciones/a-la-vez", methods=["POST"])
@admin_required
@test_panel_only
def admin_posts_bulk():
    form, now, act = request.form, datetime.utcnow(), request.form.get("act")
    posts = [P.post_or_404(int(x)) for x in dict.fromkeys(form.get("ids", "").split(",")) if x.isdigit()][:200]
    back, n, bad = _back(url_for("admin_posts")), 0, []
    if not posts:
        flash("Elige alguna publicación.", "error")
        return redirect(back)
    if act == "borrar":
        for p in posts:
            if any(t.status == "publicando" for t in p.targets):
                bad.append("Alguna se está publicando ahora mismo y se ha quedado.")
            else:
                SocialNote.query.filter_by(post_id=p.id).delete(synchronize_session=False)
                db.session.delete(p)
                n += 1
        msg = f"{n} borradas." if n != 1 else "Borrada."
    elif act == "borrador":
        for p in posts:
            if p.status == "programada":
                p.status, p.ask, n = "borrador", "", n + 1
        msg = f"{n} vuelven a ser borradores: no se publicarán." if n != 1 else "Vuelve a ser un borrador: no se publicará."
    elif act == "mover":
        d = min(max(form.get("dias", type=int) or 0, -365), 365)
        for p in posts:
            at = P.same_hour(p.publish_at, d) if p.publish_at and p.status in ("programada", "borrador") else None
            if not at or at < now:
                bad.append("Alguna no se puede mover ahí." if at else "")
            elif p.status == "programada":
                P.schedule(p, at)
                n += 1
            else:
                p.publish_at, n = at, n + 1
        msg = f"{n} cambiadas de día." if n != 1 else "Cambiada de día."
    elif act == "etiqueta":
        t = db.session.get(SocialLabel, form.get("etiqueta", type=int) or 0) or abort(400)
        off = all(t.id in p.labels for p in posts)
        for p in posts:
            p.labels = [x for x in p.labels if x != t.id] + ([] if off else [t.id])
        msg = f"Etiqueta «{t.name}» {'quitada' if off else 'puesta'}."
    elif act == "copiar":
        camps, usual = [plan_or_404(int(x)) for x in form.getlist("clientes") if x.isdigit()], P.usual(P.groups())
        for c in camps:
            for p in posts:
                copy_to(p, c, usual)
                n += 1
        if not camps:
            bad.append("Elige a qué cliente.")
        msg = f"{n} copias hechas, en borrador. Las tienes en Ideas." if n != 1 else "Copia hecha, en borrador. La tienes en Ideas."
    else:
        abort(400)
    if act in ("borrar", "copiar", "mover"):
        audit("publicaciones_a_la_vez", f"{act} · {n}")
    db.session.commit()
    bad = [x for x in dict.fromkeys(bad) if x]
    flash(" ".join(([msg] if n or act == "etiqueta" else []) + bad) or "No había nada que cambiar.", "error" if bad else "ok")
    return redirect(back)


@app.route("/admin/publicaciones/calendario.csv")
@admin_required
@test_panel_only
def admin_posts_csv():
    """Las publicaciones de un mes, para abrirlas en Excel."""
    _p, _cli, ids = _plans()
    m = re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])", request.args.get("mes", ""))
    first = date(int(m[1]), int(m[2]), 1) if m else A._local().date().replace(day=1)
    tag, out = {t.id: t.name for t in labels_all()}, io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["Día", "Hora", "Cliente", "Tipo", "Redes", "Estado", "Texto", "Etiquetas", "Visitas", "Enlace"])
    for x in gather(ids, _utc(first), _utc((first + timedelta(days=32)).replace(day=1))):
        st = P.STATUS[x["st"]][0]
        w.writerow([A.csv_safe(v) for v in (f"{x['at']:%d/%m/%Y}", f"{x['at']:%H:%M}", x["camp"], SP.KINDS[x["kind"]], ", ".join(official.LABELS[n] for n in x["nets"]), st, x["text"],
                                            ", ".join(tag[i] for i in x["labels"] if i in tag), x["views"] or "", " ".join(u for _n, u, _v in x["links"]))])
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename=publicaciones-{first:%Y-%m}.csv"})


# ---------------------------------------------------------------- el calendario que ve el cliente
def share_url(cid):
    s = SocialShare.query.filter_by(campaign_id=cid).first() if cid else None
    return url_for("posts_shared", token=s.token, _external=True) if s else ""


@app.route("/admin/publicaciones/compartir", methods=["POST"])
@admin_required
@test_panel_only
def admin_posts_share():
    camp, act = plan_or_404(request.form.get("did", type=int)), request.form.get("act")
    s = SocialShare.query.filter_by(campaign_id=camp.id).first()
    if act == "quitar":
        if s:
            db.session.delete(s)
    elif not s:
        db.session.add(SocialShare(campaign_id=camp.id, token=secrets.token_hex(16)))
    elif act == "cambiar":
        s.token = secrets.token_hex(16)
    audit("calendario_compartido", f"{camp.artist} · {act}")
    db.session.commit()
    return jsonify(ok=True, url=share_url(camp.id))


def _shared(token):
    s = SocialShare.query.filter_by(token=token).first() if re.fullmatch(r"[a-f0-9]{32}", token) else None
    camp = db.session.get(Campaign, s.campaign_id) if s else None
    return camp or abort(404)


@app.route("/calendario/<token>")
def posts_shared(token):
    """Lo que ve el cliente con su enlace: sus publicaciones por días, y las que esperan su visto bueno. Sin borradores ni notas del equipo."""
    camp, now = _shared(token), datetime.utcnow()
    rows = posts_q([camp.id]).filter(SocialPost.status.in_(("programada", "publicando", "publicada", "parcial")), SocialPost.publish_at > now - timedelta(days=30)).order_by(SocialPost.publish_at).limit(200).all()
    have = {p.id for p in rows if p.cover_ok} | {p.id for p in rows for f in p.files[:1] if f in {i for (i,) in db.session.query(SocialFile.id).filter(SocialFile.id.in_([x.files[0] for x in rows if x.files] or [0]), SocialFile.mini.isnot(None))}}
    res = results([p for p in rows if p.status in ("publicada", "parcial")])
    its = [as_item(p, {p.id: url_for("posts_shared_cover", token=token, pid=p.id)} if p.id in have else {}, res) for p in rows]
    ahead, days = [x for x in its if x["st"] in ("programada", "publicando")], {}
    ask = [x for x in ahead if x["ask"] == "pedido" and x["p"].publish_at > now]
    for x in ahead:
        if x not in ask:
            days.setdefault(x["at"].date(), []).append(x)
    return render_template("calendario_cliente.html", camp=camp, days=days, ask=ask, past=[x for x in its if x["st"] in ("publicada", "parcial")][::-1],
                           today=A._local().date(), wd=WEEK, kinds=SP.KINDS)


@app.route("/calendario/<token>/<int:pid>.jpg")
def posts_shared_cover(token, pid):
    camp, p = _shared(token), db.session.get(SocialPost, pid)
    if not p or p.campaign_id != camp.id or p.status not in ("programada", "publicando", "publicada", "parcial"):
        abort(404)
    f = db.session.get(SocialFile, p.files[0], options=[db.undefer(SocialFile.mini)]) if p.files else None
    data = p.cover if p.cover_ok else f.mini if f else None
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=86400", "X-Robots-Tag": "noindex"}) if data else abort(404)


# ---------------------------------------------------------------- música de la biblioteca de Instagram
def music(access, q="", kind="music"):
    """Las canciones (o los sonidos de moda) que Instagram deja poner desde fuera. Sin buscar nada, las que están de moda."""
    base, node, token = official._ig(access)
    d = SP._get(f"{SP.GRAPH}/ig_audio", "Instagram", token, audio_type=kind, user_id=node, **({"search_query": q} if q else {}))
    out = []
    for x in d.get("audio") or []:
        if x.get("audio_id"):
            out.append({"id": str(x["audio_id"]), "title": (x.get("title") or "Sin título")[:90], "who": (x.get("display_artist") or x.get("ig_username") or "")[:90], "secs": round((x.get("duration_in_ms") or 0) / 1000),
                        "img": x.get("cover_artwork_thumbnail_uri") or x.get("profile_picture_url") or "", "src": x.get("download_url") or ""})
    return out[:40]


@app.route("/admin/publicaciones/musica")
@admin_required
@test_panel_only
def admin_post_music():
    """Buscar canciones de Instagram, u oír una. El sonido pasa por aquí porque la web no deja cargar audio de otros sitios."""
    src = request.args.get("oir", "")
    if src:
        host = urlparse(src).hostname or ""
        if not src.startswith("https://") or not host.endswith((".fbcdn.net", ".cdninstagram.com")):
            abort(400)
        try:
            r = requests.get(src, timeout=15, allow_redirects=False, stream=True)
            data = r.raw.read(6 * 1024 * 1024, decode_content=True) if r.status_code == 200 else b""
        except requests.RequestException:
            data = b""
        return send_file(io.BytesIO(data), mimetype="audio/mp4", conditional=True, max_age=3600) if data else abort(404)
    camp = plan_or_404(request.args.get("did", type=int))
    acc = next((a for a in CampaignAccount.query.filter_by(campaign_id=camp.id, platform="instagram") if account_state(a, "publish")[0]), None)
    if not acc or not official.ig_via_fb():
        return jsonify(ok=False, error="Hace falta un Instagram de este cliente conectado y con permiso para publicar."), 400
    try:
        got = music(A.api_access(A.api_token_for("instagram", acc.handle)), " ".join(request.args.get("q", "").split())[:60], "original_sound" if request.args.get("que") == "sonidos" else "music")
    except Exception as e:  # noqa: BLE001
        log.warning("Música de Instagram: %s", social.nice_error(e))
        return jsonify(ok=False, error="Instagram no ha dado las canciones. Prueba otra vez dentro de un rato o vuelve a conectar la cuenta."), 502
    return jsonify(ok=True, audio=got)


@app.route("/admin/publicaciones/hashtags")
@admin_required
@test_panel_only
def admin_post_tags():
    """Los hashtags que mejor le han ido a un cliente, para meterlos con un toque."""
    camp = plan_or_404(request.args.get("did", type=int))
    return jsonify(ok=True, tags=[{"t": t, "v": A.short(v), "n": n} for t, v, n in top_tags(camp.id)])


P.RESULTS = results
app.jinja_env.globals.update(POST_COLORS=COLORS)


if A.PRODUCTION and not os.environ.get("PYTEST_CURRENT_TEST"):
    threading.Thread(target=social._loop, args=("publicar", 731950, 20, P.run_posts, P._daily_clean), daemon=True, name="publicar").start()

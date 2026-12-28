"""Respuestas automáticas a comentarios y mensajes (28 dic, Felipe: «un ManyChat propio de ClipProfit, para todos los clientes,
donde todo el equipo pueda entrar y modificar»). Los modelos (AutoRule, AutoEvent) están en app.py y lo que habla con las
redes en social_api.py.

Cómo va: cada minuto se leen los comentarios nuevos de las cuentas que tienen una respuesta encendida (scan), se apunta a quién
hay que contestar, la IA escribe lo que haga falta (think, con social_ia.py) y se contesta al ritmo puesto (answer). Cada respuesta
usa textos fijos del equipo o la IA; con la IA, por defecto el equipo ve cada texto antes de que salga.

Reglas para no poner en riesgo las cuentas (no quitarlas):
- Todo nace apagado y solo se contesta lo escrito después de encenderlo.
- Respuestas públicas separadas (por defecto 10 minutos, con algo de azar), con tope al día y turnando textos distintos.
- Una respuesta por persona y vídeo; un privado por persona y vídeo. Nunca dos veces el mismo comentario.
- Si la red avisa de abuso, esa cuenta se para sola un día y el panel lo dice.
- No se pide seguir, dar me gusta ni comentar para recibir algo: las normas de Meta lo prohíben.
- La IA se calla en una conversación si ya ha escrito alguien del equipo, y su primer privado siempre dice que es automático.
"""
import re
import secrets
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

import requests
from flask import Response, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

import app as A
import official
import social
import social_api
import social_ia
from app import (AutoEvent, AutoRule, Campaign, CampaignAccount, DIST_STATUS, admin_required, app, audit, db, get_setting, log,
                 set_setting, test_panel_only)

NETS = ("instagram", "facebook", "youtube")
LOOK = {"instagram": 60, "facebook": 60, "youtube": 600}      # cada cuántos segundos se miran los comentarios
DM_HOUR = 60                                                  # privados por cuenta y hora (Meta deja más, pero corta antes a algunas)
STALE = timedelta(hours=24)                                   # pasado un día ya no se contesta
STALE_CHECK = timedelta(days=6)                               # lo que espera a que lo mire el equipo, si es un comentario
AI_PASS, AI_SECONDS = 10, 60                                  # respuestas que escribe la IA en cada vuelta, y lo que puede tardar
AI_QUEUE, AI_CHECKS = 10, 40                                  # con tantas en cola o por revisar en una cuenta, la IA no escribe más
AI_PERSON = 20                                                # privados de la IA a la misma persona en un día
SIGN = " 🤖"                                                  # marca de los comentarios que escribe la IA
KEEP_DAYS = 90                                                # días que se guarda quién comentó y qué dijo
PAUSE = {"spam": 24, "ritmo": 1, "permiso": 6}                # horas que se para una cuenta según el fallo
WHY = {"spam": "{red} ha avisado de que son demasiadas respuestas. La cuenta se para 24 horas; al volver, sube los minutos entre respuestas.",
       "ritmo": "{red} pide ir más despacio. La cuenta se para una hora.",
       "permiso": "{red} no deja hacerlo con esta cuenta: {error}"}
KINDS = {"comentario": "Cuando comentan un vídeo", "privado": "Cuando escriben por privado"}
ABC = "abcdefghjkmnpqrstuvwxyz23456789"
PRESETS = {
    "comentarios": {"name": "Comentarios con IA", "kind": "comentario", "ai": True},
    "privados": {"name": "Privados con IA", "kind": "privado", "ai": True},
    "enlace": {"name": "Mandar el enlace", "ai": False, "kind": "comentario", "words": "guía, info", "replies":
               "Te lo acabo de mandar por privado\n¡Hecho! Mira tus mensajes\nYa lo tienes en privado, {nombre}\nTe he escrito, échale un ojo",
               "dm": "¡Hola! Aquí tienes lo que pediste: {enlace}\nSi te queda alguna duda, contéstame por aquí."},
}
_looked = {}


# ---------------------------------------------------------------- textos y enlaces
def code_in(s):
    """El código de una respuesta automática dentro de una dirección o de los datos de una reserva; vacío si no hay."""
    m = re.search(r"(?:\b|%[0-9a-f]{2})cp(?:=|%3D|-)([a-z2-9]{10})(?![a-z0-9])", s or "", re.I)
    return m[1].lower() if m else ""


def _code():
    while True:
        c = "".join(secrets.choice(ABC) for _ in range(10))
        if not AutoEvent.query.filter_by(code=c).first():
            return c


def link_for(ev):
    return (A.BASE_URL or "http://127.0.0.1:5077") + "/r/" + ev.code


def _name(ev):
    if ev.platform == "facebook":
        return (ev.who or "").split(" ")[0]
    return "@" + ev.who if ev.who else ""


def fill(text, ev, link=""):
    """Pone el nombre y el enlace. Sin nombre no quedan comas sueltas."""
    n = _name(ev)
    out = text.replace("{nombre}", n) if n else re.sub(r"[ ,]*\{nombre\}", "", text)
    return out.replace("{enlace}", link).strip()


def variants(rule):
    return [" ".join(x.split()) for x in (rule.replies or "").splitlines() if x.strip()]


def public(rule):
    """¿Contesta en público?"""
    return rule.kind == "comentario" and bool(rule.ai or variants(rule))


def private(rule):
    """¿Escribe por privado?"""
    return rule.kind == "privado" or bool((rule.dm or "").strip())


def pick(rule, ev):
    """Una respuesta distinta de las últimas que ha usado la cuenta."""
    vs = variants(rule)
    last = [t for (t,) in db.session.query(AutoEvent.reply_text).filter(
        AutoEvent.platform == ev.platform, AutoEvent.handle == ev.handle, AutoEvent.reply_state == "hecho")
        .order_by(AutoEvent.reply_at.desc()).limit(max(1, len(vs) // 2))]
    free = [v for v in vs if fill(v, ev) not in last and v not in last] or vs
    return secrets.choice(free)


def _plain(s):
    return " " + re.sub(r"[^a-z0-9ñ]+", " ", A._plain(s or "")) + " "


def _words(s):
    return [w.strip() for w in re.split(r"[,\n]", s or "") if w.strip()]


def says(text, words):
    """¿Dice alguna de estas palabras (enteras, sin mirar tildes ni mayúsculas)?"""
    t = _plain(text)
    return any(_plain(w).strip() and _plain(w) in t for w in words)


def rule_accounts(rule):
    ids = [int(x) for x in (rule.accounts or "").split(",") if x.isdigit()]
    return CampaignAccount.query.filter(CampaignAccount.id.in_(ids or [0]), CampaignAccount.campaign_id == rule.campaign_id).all()


def _video_codes(rule):
    """Lo que identifica a cada vídeo elegido: el último trozo de su enlace."""
    out = set()
    for ln in (rule.videos or "").splitlines():
        p = urlparse(ln.strip())
        m = re.search(r"[?&]v=([\w-]{6,})", ln)
        code = m[1] if m else p.path.rstrip("/").rsplit("/", 1)[-1]
        if code:
            out.add(code)
    return out


def matches(rule, it, going=False):
    """¿Le toca a esta respuesta? «going»: ya está hablando con esa persona, así que no hace falta que repita la palabra."""
    if not rule.on_at or it["at"] < rule.on_at or it["done"] or says(it["text"], _words(rule.skip)):
        return False
    chosen = _video_codes(rule) if rule.kind == "comentario" else None
    if chosen and it["media"] not in chosen and it["url"].rstrip("/").rsplit("/", 1)[-1] not in chosen:
        return False
    ws = _words(rule.words)
    return going or not ws or says(it["text"], ws)


def going(rule, it, now):
    """¿La IA de esta respuesta ya está hablando por privado con esa persona?"""
    return bool(rule.ai and rule.kind == "privado" and it["person"] and AutoEvent.query.filter(
        AutoEvent.rule_id == rule.id, AutoEvent.person == it["person"][:120], AutoEvent.dm_state == "hecho",
        AutoEvent.dm_at > now - timedelta(days=7)).first())


def problems(rule):
    """Lo que falta para poder encenderla, en claro."""
    out, accs = [], rule_accounts(rule)
    if not accs:
        out.append("Elige al menos una cuenta.")
    for a in accs:
        name = f"@{a.display_name or a.handle} ({official.LABELS.get(a.platform, a.platform)})"
        if a.platform not in NETS:
            out.append(f"{name}: TikTok no deja contestar desde otras webs.")
            continue
        if a.platform == "youtube" and private(rule):
            ok, why = False, "YouTube no tiene mensajes privados"
        else:
            ok, why = social.account_state(a, "comment") if public(rule) else (True, "")
            if ok and private(rule):
                ok, why = social.account_state(a, "message")
        if not ok:
            out.append(f"{name}: {why if why.startswith('YouTube') else why.lower()}.")
    if rule.ai:
        if len((rule.ai_info or "").strip()) < 40:
            out.append("Escribe qué tiene que saber la IA: sin eso no puede contestar nada.")
        if not social_ia.ready():
            out.append("Falta la clave de la IA. La pone el técnico.")
    elif rule.kind == "comentario" and not variants(rule) and not private(rule):
        out.append("Escribe una respuesta pública o un mensaje privado.")
    if not rule.ai and rule.kind == "comentario" and variants(rule) and len(set(variants(rule))) < 3:
        out.append("Escribe al menos 3 respuestas públicas distintas: repetir siempre la misma es lo que las redes toman por spam.")
    if rule.kind == "privado" and not rule.ai and not (rule.dm or "").strip():
        out.append("Escribe el mensaje privado.")
    if "{enlace}" in (rule.dm or "") and not rule.link and not (rule.ai and rule.kind == "privado"):
        out.append("El mensaje lleva {enlace}: pon a dónde lleva.")
    return out


# ---------------------------------------------------------------- pausas por cuenta
def paused(platform, handle, what="", now=None):
    """Hasta cuándo está parada una cuenta (o solo sus privados), si lo está."""
    v = get_setting(f"auto_pausa:{platform}:{handle.lower()}{':' + what if what else ''}", "")
    try:
        d = datetime.fromisoformat(v) if v else None
    except ValueError:
        d = None
    return d if d and d > (now or datetime.utcnow()) else None


def pause(platform, handle, hours, what="", now=None):
    set_setting(f"auto_pausa:{platform}:{handle.lower()}{':' + what if what else ''}",
                ((now or datetime.utcnow()) + timedelta(hours=hours)).isoformat(timespec="seconds"))


def _fail(rule, ev, e, what, now):
    """Qué se hace con un fallo. Devuelve el estado en que queda esa respuesta."""
    kind = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
    txt = social.nice_error(e)
    red = official.LABELS[ev.platform]
    ev.note = txt[:300]
    log.warning("Respuesta automática en %s @%s (%s): %s", ev.platform, ev.handle, what, txt[:200])
    if kind == "cerrado":
        return "saltado"
    if kind in PAUSE:
        pause(ev.platform, ev.handle, PAUSE[kind], "" if kind == "spam" else what, now)
        rule.note = WHY[kind].format(red=red, error=txt)[:300]
        return "espera" if kind == "ritmo" else "error"
    return "error"


# ---------------------------------------------------------------- 1) mirar qué hay nuevo
def note(rule, acc, it, now):
    """Apunta a una persona a la que hay que contestar. None si ya se le contestó en ese vídeo."""
    chat = rule.ai and rule.kind == "privado"                  # la IA sigue la conversación: contesta a cada mensaje
    person = (it["person"] or "?" + it["id"])[:120]            # si la red no dice quién es, cada comentario cuenta como una persona
    same = AutoEvent.query.filter(AutoEvent.rule_id == rule.id, AutoEvent.person == person)
    if rule.kind == "comentario":
        same = same.filter(AutoEvent.media == it["media"][:120])
    else:
        same = same.filter(AutoEvent.created_at > now - timedelta(hours=24))
    if chat and same.count() >= AI_PERSON or not chat and same.first():
        return None
    if chat:                                                   # lo que aún no había salido ya no vale: ha escrito algo más
        same.filter(AutoEvent.dm_state.in_(("pensar", "revisar", "espera"))).update(
            {"dm_state": "saltado", "note": "Escribió algo más después."}, synchronize_session=False)
    ev = AutoEvent(rule_id=rule.id, campaign_id=rule.campaign_id, platform=acc.platform, handle=acc.handle, kind=rule.kind,
                   ext_id=it["id"][:190], media=it["media"][:120], url=it["url"][:500], person=person, who=it["who"][:120],
                   text=it["text"][:300], said_at=it["at"], created_at=now, code=_code(), ai=bool(rule.ai),
                   reply_state="" if not public(rule) else "pensar" if rule.ai else "espera",
                   dm_state="pensar" if chat else "espera" if private(rule) and not rule.ai and acc.platform != "youtube" else "")
    db.session.add(ev)
    db.session.flush()
    return ev


def scan(now=None, force=False):
    """Lee los comentarios y mensajes nuevos de las cuentas con una respuesta encendida."""
    now, n, work = now or datetime.utcnow(), 0, {}
    for r in AutoRule.query.filter_by(on=True).all():
        for a in rule_accounts(r):
            if a.platform in NETS:
                work.setdefault((a.platform, a.handle.lower()), (a, []))[1].append(r)
    for key, (acc, rules) in work.items():
        if paused(*key, now=now) or not force and time.time() - _looked.get(key, 0) < LOOK[acc.platform]:
            continue
        _looked[key] = time.time()
        tok = A.api_token_for(acc.platform, acc.handle)
        if not tok:
            for r in rules:
                r.note = f"@{acc.handle}: hay que volver a conectar la cuenta."
            db.session.commit()
            continue
        rules.sort(key=lambda r: (not _words(r.words), not r.videos, r.id))          # primero las que buscan algo concreto
        for kind, what in (("comentario", "comment"), ("privado", "message")):
            mine = [r for r in rules if r.kind == kind]
            if not mine or kind == "privado" and (acc.platform == "youtube" or paused(*key, "privados", now)):
                continue
            try:
                access = A.api_access(tok)
                items = (social_api.recent_comments if kind == "comentario" else social_api.inbox)(acc.platform, access, tok.ext_id, acc.handle)
            except Exception as e:  # noqa: BLE001 — una cuenta que falla no para las demás
                db.session.rollback()
                k = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
                if k in PAUSE:
                    pause(*key, PAUSE[k], "privados" if kind == "privado" else "", now)
                    for r in mine:
                        r.note = WHY[k].format(red=official.LABELS[acc.platform], error=social.nice_error(e))[:300]
                db.session.commit()
                log.warning("No se pudieron leer los %ss de %s @%s: %s", kind, acc.platform, acc.handle, social.nice_error(e)[:200])
                continue
            known = {x for (x,) in db.session.query(AutoEvent.ext_id).filter(AutoEvent.platform == acc.platform,
                                                                             AutoEvent.ext_id.in_([i["id"][:190] for i in items] or [""]))}
            for it in sorted(items, key=lambda i: i["at"]):
                if it["id"][:190] in known or now - it["at"] > STALE:
                    continue
                rule = next((r for r in mine if matches(r, it, going(r, it, now))), None)
                if rule and note(rule, acc, it, now):
                    n += 1
            db.session.commit()
    return n


# ---------------------------------------------------------------- 2) la IA escribe
def _drop(ev, why):
    """Ya no se contesta a esta persona."""
    for col in ("reply_state", "dm_state"):
        if getattr(ev, col) in ("pensar", "revisar", "espera"):
            setattr(ev, col, "saltado")
    ev.note = why[:300]


def _bare(s):
    return re.sub(r"[^a-z0-9ñ]+", "", A._plain(re.sub(r"https?://\S+", "", s or "")))[:80]


def left_to_team(ev, rows, now):
    """Por qué no tiene que contestar la IA en esta conversación; vacío si le toca. rows: la conversación, de vieja a nueva."""
    if not rows or rows[-1]["mine"]:
        return "Ya se le ha contestado."
    if rows[-1]["id"][:190] != ev.ext_id:
        return "Escribió algo más después."
    ours = {_bare(t) for (t,) in db.session.query(AutoEvent.dm_text).filter(
        AutoEvent.platform == ev.platform, AutoEvent.handle == ev.handle, AutoEvent.dm_state == "hecho", AutoEvent.rule_id.isnot(None),
        db.or_(AutoEvent.person == ev.person, db.and_(AutoEvent.who == ev.who, AutoEvent.who != "")))}
    if any(m["mine"] and m["at"] > now - timedelta(hours=24) and _bare(m["text"]) not in ours for m in rows):
        return "Ya está hablando con esta persona alguien del equipo."
    return ""


def caption_of(ev):
    """El texto del vídeo donde ha comentado, si el panel lo tiene."""
    keys = [f"{ev.platform}:{k}" for k in (ev.media, (ev.url or "").rstrip("/").rsplit("/", 1)[-1]) if k]
    row = db.session.query(A.Submission.caption).filter(A.Submission.video_key.in_(keys), A.Submission.caption != "").first() if keys else None
    return row[0] if row else ""


def _chat(ev):
    """La conversación entera con esa persona."""
    tok = A.api_token_for(ev.platform, ev.handle)
    return social_api.talk(ev.platform, A.api_access(tok), tok.ext_id, ev.handle, ev.person) if tok else []


def think(now=None):
    """La IA escribe lo pendiente. Después sale solo a su ritmo o espera a que lo mire el equipo, según la respuesta."""
    now, n, start = now or datetime.utcnow(), 0, time.time()
    for ev in AutoEvent.query.filter(db.or_(AutoEvent.reply_state == "revisar", AutoEvent.dm_state == "revisar"),
                                     AutoEvent.said_at < now - STALE):
        if ev.kind == "privado" or now - ev.said_at > STALE_CHECK:
            _drop(ev, "Nadie lo revisó a tiempo.")
    db.session.commit()
    todo = [e.id for e in AutoEvent.query.filter(db.or_(AutoEvent.reply_state == "pensar", AutoEvent.dm_state == "pensar"))
            .order_by(AutoEvent.kind.desc(), AutoEvent.id.desc())]                        # primero los privados y lo más nuevo
    for eid in todo:
        if n >= AI_PASS or time.time() - start > AI_SECONDS:
            break
        ev = db.session.get(AutoEvent, eid)
        r = db.session.get(AutoRule, ev.rule_id)
        if not r or not r.on or not r.ai or now - (ev.said_at or ev.created_at) > STALE:
            _drop(ev, "Ha pasado más de un día." if r and r.on and r.ai else "La respuesta se apagó.")
            db.session.commit()
            continue
        why = social_ia.blocked(now)
        if why:
            r.note = why
            db.session.commit()
            break
        if paused(ev.platform, ev.handle, now=now) or paused(ev.platform, ev.handle, "privados" if ev.kind == "privado" else "comentarios", now):
            continue
        if ev.kind == "comentario":
            queue = AutoEvent.query.filter_by(platform=ev.platform, handle=ev.handle, kind="comentario")
            if queue.filter_by(reply_state="espera").count() >= AI_QUEUE or queue.filter_by(reply_state="revisar").count() >= AI_CHECKS:
                continue                                                                  # no se paga por escribir lo que no va a salir
        rows = []
        if ev.kind == "privado":
            try:
                rows = _chat(ev)
            except Exception as e:  # noqa: BLE001 — se vuelve a probar en la próxima vuelta
                log.warning("No se pudo leer la conversación de %s @%s: %s", ev.platform, ev.handle, social.nice_error(e)[:200])
                continue
            why = left_to_team(ev, rows, now)
            if why:
                _drop(ev, why)
                db.session.commit()
                continue
            name = _name(ev)
            rows = [{**m, "text": m["text"].replace(name, "{nombre}") if name else m["text"]} for m in rows]
        last = [t for (t,) in db.session.query(AutoEvent.reply_text).filter(
            AutoEvent.platform == ev.platform, AutoEvent.handle == ev.handle, AutoEvent.reply_state == "hecho")
            .order_by(AutoEvent.reply_at.desc()).limit(5)] if ev.kind == "comentario" else []
        ask = dict(kind=ev.kind, platform=ev.platform, handle=ev.handle, client=r.campaign.artist, facts=r.ai_info or "", tone=r.ai_tone or "",
                   offer=(r.dm or "") if ev.kind == "comentario" and ev.platform != "youtube" else "", link=bool(r.link), text=ev.text,
                   talk=rows, caption=caption_of(ev) if ev.kind == "comentario" else "", last=last)
        db.session.commit()                                                               # la base de datos queda libre mientras escribe
        n += 1
        try:
            got = social_ia.write(**ask)
        except social_ia.IAError as e:
            r.note = str(e)[:300]
            social_ia.rest(e, now)
            break
        except Exception:  # noqa: BLE001 — un texto que hace fallar algo no puede parar a los demás
            db.session.rollback()
            log.exception("La IA de las respuestas ha fallado")
            _drop(ev, "La IA ha fallado con este mensaje.")
            db.session.commit()
            continue
        if "la ia" in (r.note or "").lower():
            r.note = ""
        if got["do"] == "callar":
            _drop(ev, got["why"] or "No hacía falta contestar.")
        else:
            state = "espera" if got["do"] == "contestar" and not r.ai_check else "revisar"
            ev.note = got["why"] if got["do"] == "equipo" else ""
            if ev.kind == "privado":
                ev.dm_state, ev.dm_text = state, got["text"][:900]
            else:
                ev.reply_state, ev.reply_text, ev.dm_state = state, got["text"][:290], state if got["dm"] else ""
        db.session.commit()
    return n


# ---------------------------------------------------------------- 3) contestar
def gap(rule, ev):
    """Segundos hasta la siguiente respuesta pública: lo puesto, con un 30 % arriba o abajo para que no sea siempre igual."""
    return max(1, rule.every_min or 10) * 60 * (0.7 + (ev.id * 7919 % 61) / 100)


def in_hours(rule, now):
    a, b, h = rule.hour_from or 0, rule.hour_to if rule.hour_to is not None else 24, A._local(now).hour
    return a <= h < b if a < b else (h >= a or h < b)


def _told(ev, now):
    """¿Ya se le ha dicho a esta persona que quien contesta es automático?"""
    return bool(AutoEvent.query.filter(AutoEvent.platform == ev.platform, AutoEvent.handle == ev.handle, AutoEvent.person == ev.person,
                                       AutoEvent.ai.is_(True), AutoEvent.kind == "privado", AutoEvent.dm_state == "hecho",
                                       AutoEvent.dm_at > now - timedelta(days=30)).first())


def _send_dm(rule, ev, access, now):
    link = link_for(ev) if rule.link else ""
    if ev.ai and ev.kind == "privado":
        try:
            why = left_to_team(ev, _chat(ev), now)                 # entre que se escribe y se manda puede haber contestado alguien
        except Exception:  # noqa: BLE001
            why = ""
        if why:
            return _drop(ev, why)
        text = fill(ev.dm_text or "", ev, link)[:880]
        if not _told(ev, now):                                     # lo pide la ley europea de IA: no se puede quitar
            text = f"🤖 Asistente automático de @{ev.handle}\n\n{text}"
    else:
        text = rule.dm if "{enlace}" in rule.dm or not link else rule.dm.rstrip() + "\n{enlace}"
        if rule.say_auto or rule.ai:
            text = text.rstrip() + f"\n\nMensaje automático de @{ev.handle}"
        text = fill(text, ev, link)[:950]
    try:
        social_api.message(ev.platform, access, text, *((ev.ext_id,) if ev.kind == "comentario" else ("", ev.person)))
        ev.dm_state, ev.dm_at, ev.dm_text = "hecho", now, text
    except Exception as e:  # noqa: BLE001
        ev.dm_state = "error" if isinstance(e, requests.Timeout) else _fail(rule, ev, e, "privados", now)


def _send_reply(rule, ev, access, now):
    text = fill(ev.reply_text, ev)[:295] + (SIGN if rule.say_auto else "") if ev.ai else fill(pick(rule, ev), ev)[:300]
    try:
        social_api.reply(ev.platform, access, ev.ext_id, text)
        ev.reply_state, ev.reply_at, ev.reply_text = "hecho", now, text
    except Exception as e:  # noqa: BLE001
        ev.reply_state = "error" if isinstance(e, requests.Timeout) else _fail(rule, ev, e, "comentarios", now)


def answer(now=None):
    """Contesta lo pendiente: los privados enseguida (la persona espera su enlace) y las respuestas públicas a su ritmo."""
    now, n = now or datetime.utcnow(), 0
    wait = AutoEvent.query.filter(db.or_(AutoEvent.reply_state == "espera", AutoEvent.dm_state == "espera")).order_by(AutoEvent.id.desc()).all()
    rules = {r.id: r for r in AutoRule.query.filter(AutoRule.id.in_({e.rule_id for e in wait} or {0}))}
    by = {}
    for e in wait:
        r = rules.get(e.rule_id)
        if not r or not r.on or now - (e.said_at or e.created_at) > (STALE_CHECK if e.ai and e.kind == "comentario" else STALE):
            e.reply_state = "saltado" if e.reply_state == "espera" else e.reply_state
            e.dm_state = "saltado" if e.dm_state == "espera" else e.dm_state
            e.note = e.note or ("Ha pasado más de un día." if r and r.on else "La respuesta se apagó.")
            continue
        by.setdefault((e.platform, e.handle), []).append(e)
    db.session.commit()
    for (platform, handle), evs in by.items():
        tok = A.api_token_for(platform, handle)
        if not tok or paused(platform, handle, now=now):
            continue
        try:
            access = A.api_access(tok)
        except Exception:  # noqa: BLE001
            db.session.rollback()
            continue
        mine = AutoEvent.query.filter_by(platform=platform, handle=handle)
        room = DM_HOUR - mine.filter(AutoEvent.dm_state == "hecho", AutoEvent.dm_at > now - timedelta(hours=1)).count()
        for e in [x for x in reversed(evs) if x.dm_state == "espera"][:max(0, min(room, 5))]:
            if paused(platform, handle, "privados", now) or paused(platform, handle, now=now):
                break
            _send_dm(rules[e.rule_id], e, access, now)
            db.session.commit()
            n += 1
        if paused(platform, handle, now=now) or paused(platform, handle, "comentarios", now):
            continue
        last = mine.filter(AutoEvent.reply_state == "hecho").order_by(AutoEvent.reply_at.desc()).first()
        today = mine.filter(AutoEvent.reply_state == "hecho", AutoEvent.reply_at > now - timedelta(hours=24)).count()
        for e in (x for x in evs if x.reply_state == "espera"):                     # el más nuevo primero
            r = rules[e.rule_id]
            if e.dm_state == "espera":
                continue                                                            # primero le llega el privado
            if e.dm_state in ("error", "saltado"):                                  # no se dice «te lo he mandado» si no le ha llegado
                e.reply_state = "saltado"
                db.session.commit()
                continue
            if not in_hours(r, now) or today >= (r.max_day or 60):
                continue
            if last and last.reply_at and (now - last.reply_at).total_seconds() < gap(r, last):
                break
            _send_reply(r, e, access, now)
            db.session.commit()
            n += 1
            break                                                                   # una por pasada y cuenta
    return n


def run_rules(now=None):
    if AutoRule.query.filter_by(on=True).first() or AutoEvent.query.filter(
            db.or_(AutoEvent.reply_state == "espera", AutoEvent.dm_state == "espera")).first():
        scan(now)
        think(now)
        answer(now)


def forget_people(now=None):
    """A los KEEP_DAYS días se borra quién comentó y qué dijo; se quedan los números de cada vídeo."""
    old = (now or datetime.utcnow()) - timedelta(days=KEEP_DAYS)
    return AutoEvent.query.filter(AutoEvent.created_at < old, AutoEvent.person != "").update(
        {"person": "", "who": "", "text": "", "reply_text": "", "dm_text": "", "note": ""}, synchronize_session=False)


# ---------------------------------------------------------------- 4) su enlace y la reserva
def target(rule, ev):
    """A dónde lleva el enlace de esa persona, diciendo de qué red, cuenta y vídeo viene."""
    base = rule.link if rule and rule.link else get_setting("go_default", "") or A.LANDING_URL
    if re.search(r"^https?://(wa\.me|api\.whatsapp\.com|t\.me)/", base):
        return base
    vid = (ev.url or "").rstrip("/").rsplit("/", 1)[-1].split("?")[0] or ev.media or "privado"
    base, _s, anchor = base.partition("#")
    return (f"{base}{'&' if '?' in base else '?'}utm_source={ev.platform}&utm_medium=mensaje&utm_campaign={A.quote(ev.handle)}"
            f"&utm_content={A.quote(vid)}&utm_term=cp-{ev.code}&cp={ev.code}" + (f"#{anchor}" if anchor else ""))


@app.route("/r/<code>")
def auto_link(code):
    """El enlace de una persona. Se apunta que lo ha abierto (sin guardar su IP) y se le lleva a la web del cliente."""
    ev = AutoEvent.query.filter_by(code=(code or "").lower()[:12]).first()
    if not ev:
        return redirect(get_setting("go_default", "") or A.LANDING_URL)
    ua = request.headers.get("User-Agent", "")
    if not A._BOT_UA.search(ua) and A._traffic_allowed("r:" + (request.remote_addr or "")[:64], 60):
        ev.clicks, ev.click_at = (ev.clicks or 0) + 1, ev.click_at or datetime.utcnow()
        db.session.commit()
    resp = redirect(target(db.session.get(AutoRule, ev.rule_id or 0), ev))
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


def booked(code, lead_id=None):
    """Esa persona ha reservado. Solo cuenta la primera vez."""
    ev = AutoEvent.query.filter_by(code=code).first() if code else None
    if not ev:
        return None
    ev.booked_at = ev.booked_at or datetime.utcnow()
    ev.lead_id = ev.lead_id or lead_id
    return ev


def lead_origin(lead):
    """De qué vídeo vino una reserva del panel, si llegó por un mensaje automático."""
    return AutoEvent.query.filter_by(lead_id=lead.id).first() if lead else None


@app.route("/api/reserva", methods=["POST", "OPTIONS"])
def auto_booked():
    """La web de un cliente avisa de que alguien ha reservado (lo manda static/reserva.js con el código de su enlace)."""
    resp = Response(status=204)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    if request.method == "POST" and (request.content_length or 0) < 500 and A._traffic_allowed("b:" + (request.remote_addr or "")[:64], 30):
        code = request.get_data(as_text=True).strip().lower()
        ev = AutoEvent.query.filter_by(code=code).first() if re.fullmatch(r"[a-z2-9]{10}", code) else None
        if ev and ev.clicks and ev.created_at > datetime.utcnow() - timedelta(days=60):       # sin haber abierto el enlace no vale
            booked(code)
            db.session.commit()
    return resp


# ---------------------------------------------------------------- pantallas
def numbers(ids, since=None, media=False):
    """Personas, respuestas, privados, clics y reservas (de los últimos 30 días), en total o por vídeo."""
    done = lambda col: db.func.sum(db.case((col == "hecho", 1), else_=0))
    cols = [db.func.count(AutoEvent.id), done(AutoEvent.reply_state), done(AutoEvent.dm_state),
            db.func.sum(db.case((AutoEvent.clicks > 0, 1), else_=0)), db.func.sum(db.case((AutoEvent.booked_at.isnot(None), 1), else_=0))]
    q = db.session.query(*([AutoEvent.platform, AutoEvent.handle, AutoEvent.media, db.func.max(AutoEvent.url)] if media else []), *cols).filter(
        AutoEvent.campaign_id.in_(ids or [0]), AutoEvent.created_at > (since or datetime.utcnow() - timedelta(days=30)))
    keys = ("people", "replies", "dms", "clicks", "booked")
    if not media:
        return dict(zip(keys, (int(x or 0) for x in q.one())))
    rows = q.filter(AutoEvent.media != "").group_by(AutoEvent.platform, AutoEvent.handle, AutoEvent.media).all()
    out = [{"platform": r[0], "handle": r[1], "media": r[2], "url": r[3], **dict(zip(keys, (int(x or 0) for x in r[4:])))} for r in rows]
    out.sort(key=lambda r: (-r["booked"], -r["clicks"], -r["dms"], -r["people"]))
    keys = {f"{r['platform']}:{k}": r for r in out for k in (r["media"], (r["url"] or "").rstrip("/").rsplit("/", 1)[-1])}
    for key, cap in db.session.query(A.Submission.video_key, A.Submission.caption).filter(        # el texto del vídeo, para reconocerlo
            A.Submission.campaign_id.in_(ids or [0]), A.Submission.video_key.in_(list(keys)[:900] or [""])):
        keys[key]["title"] = " ".join((cap or "").split())[:70]
    return out


def to_check(ids=None):
    """Lo que ha escrito la IA y espera a que lo mire el equipo, lo más antiguo primero."""
    q = AutoEvent.query.join(AutoRule, AutoRule.id == AutoEvent.rule_id).filter(
        AutoRule.on.is_(True), db.or_(AutoEvent.reply_state == "revisar", AutoEvent.dm_state == "revisar"))
    return (q if ids is None else q.filter(AutoEvent.campaign_id.in_(ids or [0]))).order_by(AutoEvent.said_at)


def alert_count():
    """Para el número del menú: respuestas con un problema y textos de la IA por revisar."""
    try:
        return A.ttl_cache("auto_alerts", 30, lambda: AutoRule.query.filter(AutoRule.on.is_(True), AutoRule.note != "").count() + to_check().count())
    except Exception:  # noqa: BLE001
        db.session.rollback()
        return 0


app.jinja_env.globals.update(auto_alerts=alert_count, lead_origin=lead_origin)


def rule_or_404(rid):
    r = db.session.get(AutoRule, rid)
    if not r:
        abort(404)
    social.plan_or_404(r.campaign_id)
    return r


@app.route("/admin/respuestas")
@admin_required
@test_panel_only
def admin_autos():
    plans = A.dist_plans_q().order_by(Campaign.artist).all()
    cli = request.args.get("cliente", type=int)
    cli = cli if any(p.id == cli for p in plans) else None
    ids = [cli] if cli else [p.id for p in plans]
    rules = AutoRule.query.filter(AutoRule.campaign_id.in_(ids or [0])).order_by(AutoRule.on.desc(), AutoRule.id.desc()).all()
    accs = {r.id: rule_accounts(r) for r in rules}
    people = (AutoEvent.query.filter(AutoEvent.campaign_id.in_(ids or [0]), AutoEvent.person != "")
              .order_by(AutoEvent.id.desc()).limit(40).all())
    stops = {(a.platform, a.handle): paused(a.platform, a.handle) or paused(a.platform, a.handle, "comentarios") or paused(a.platform, a.handle, "privados")
             for r in rules for a in accs[r.id]}
    return render_template("admin/autos.html", plans=plans, cli=cli, rules=rules, accs=accs, people=people, tot=numbers(ids),
                           videos=numbers(ids, media=True)[:30], kinds=KINDS, checks=to_check(ids).limit(40).all(),
                           rule_of={r.id: r for r in rules}, stops=stops, waiting=AutoEvent.query.filter(
                               AutoEvent.campaign_id.in_(ids or [0]), AutoEvent.reply_state == "espera").count())


def _int(name, default, low, high):
    v = request.form.get(name, type=int)
    return min(max(default if v is None else v, low), high)


def fill_rule(r, f, accounts):
    """Los datos de una respuesta desde el formulario del panel."""
    r.name = " ".join((f.get("name") or "").split())[:80] or "Respuesta automática"
    r.kind = f.get("kind") if f.get("kind") in KINDS else "comentario"
    r.accounts = ",".join(str(a.id) for a in accounts)
    r.videos = "\n".join(x.strip()[:300] for x in (f.get("videos") or "").splitlines() if x.strip().startswith("http"))[:6000]
    r.words, r.skip = ", ".join(_words(f.get("words")))[:400], ", ".join(_words(f.get("skip")))[:400]
    r.replies = "\n".join(" ".join(x.split())[:280] for x in (f.get("replies") or "").splitlines() if x.strip())[:6000] if r.kind == "comentario" else ""
    r.dm = (f.get("dm") or "").strip()[:800]
    r.ai, r.ai_check = f.get("ai") == "1", f.get("ai_check") != "0"
    r.ai_info, r.ai_tone = (f.get("ai_info") or "").strip()[:8000], " ".join((f.get("ai_tone") or "").split())[:400]
    link = (f.get("link") or "").strip()[:500]
    if link and not link.startswith(("http://", "https://")):
        link = "https://" + link
    bad = bool(link) and not (A._url_ok(link) and "." in urlparse(link).netloc)
    r.link = "" if bad else link
    r.note = ""
    return bad


@app.route("/admin/respuestas/nueva", methods=["GET", "POST"])
@app.route("/admin/respuestas/<int:rid>", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_auto(rid=None):
    r = rule_or_404(rid) if rid else None
    if request.method == "POST":
        camp = social.plan_or_404(request.form.get("did", type=int))
        ids = [int(x) for x in request.form.getlist("acc") if x.isdigit()]
        accs = CampaignAccount.query.filter(CampaignAccount.id.in_(ids or [0]), CampaignAccount.campaign_id == camp.id).all()
        new = r is None
        r = r or AutoRule(created_by=current_user.id)
        r.campaign_id = camp.id
        bad = fill_rule(r, request.form, accs)
        r.say_auto = bool(request.form.get("firma" if r.ai else "say_auto"))
        r.every_min, r.max_day = _int("every_min", 10, 2, 240), _int("max_day", 60, 1, 200)
        r.hour_from, r.hour_to = _int("hour_from", 9, 0, 23), _int("hour_to", 23, 1, 24)
        if new:
            db.session.add(r)
        db.session.flush()
        probs = problems(r) + (["Ese enlace no vale: escríbelo como suweb.com/pagina."] if bad else [])
        want = request.form.get("act") == "encender" or r.on
        was, r.on = r.on, bool(want and not probs)
        if r.on and not was:
            r.on_at = datetime.utcnow()
        audit("respuesta_" + ("encendida" if r.on and not was else "creada" if new else "cambiada"), f"{camp.artist} · {r.name}")
        db.session.commit()
        if want and probs:
            flash("Guardada, pero apagada. " + " ".join(probs), "error")
        else:
            flash("Encendida: contesta a lo que escriban desde ahora." if r.on and not was else "Guardado.", "ok")
        return redirect(url_for("admin_auto", rid=r.id))
    pre = PRESETS.get(request.args.get("tipo", ""), PRESETS["comentarios"]) if not r else {}
    groups = [{**g, "accs": [{**x, "ok": x["a"].platform in NETS and (social.account_state(x["a"], "comment")[0] or social.account_state(x["a"], "message")[0]),
                              "why": "TikTok no lo permite" if x["a"].platform == "tiktok" else social.account_state(x["a"], "comment")[1]}
                             for x in g["accs"]]} for g in social.plan_accounts()]
    cli = r.campaign_id if r else request.args.get("cliente", type=int)
    if not cli or all(g["plan"].id != cli for g in groups):
        cli = groups[0]["plan"].id if groups else None
    return render_template("admin/auto.html", r=r, pre=pre, groups=groups, cli=cli, kinds=KINDS, missing=problems(r) if r and not r.on else [],
                           on={int(x) for x in (r.accounts or "").split(",") if x.isdigit()} if r else set(),
                           script=(A.BASE_URL or request.host_url.rstrip("/")) + "/static/reserva.js")


@app.route("/admin/respuestas/probar", methods=["POST"])
@admin_required
@test_panel_only
def admin_auto_try():
    """La caja «Pruébala»: la IA contesta a un texto inventado con lo que hay en el formulario. No se manda nada a ninguna red."""
    f = request.form
    camp = social.plan_or_404(f.get("did", type=int))
    text, facts = (f.get("prueba") or "").strip()[:600], (f.get("ai_info") or "").strip()[:8000]
    why = ("Escribe lo que diría alguien." if not text else "Escribe antes qué tiene que saber." if len(facts) < 40 else social_ia.blocked()
           or ("" if A._traffic_allowed(f"ia:{current_user.id}", 40) else "Muchas pruebas seguidas. Espera un rato."))
    if why:
        return jsonify(ok=False, error=why)
    ids = [int(x) for x in f.getlist("acc") if x.isdigit()]
    acc = CampaignAccount.query.filter(CampaignAccount.id.in_(ids or [0]), CampaignAccount.campaign_id == camp.id).first()
    kind = f.get("kind") if f.get("kind") in KINDS else "comentario"
    ask = dict(kind=kind, platform=acc.platform if acc else "instagram", handle=acc.handle if acc else "cliente", client=camp.artist, facts=facts,
               tone=(f.get("ai_tone") or "")[:400], offer=(f.get("dm") or "")[:800] if kind == "comentario" else "", link=bool((f.get("link") or "").strip()),
               text=text, talk=[{"mine": False, "text": text}])
    db.session.commit()
    try:
        got = social_ia.write(**ask)
    except social_ia.IAError as e:
        return jsonify(ok=False, error=str(e))
    head = {"contestar": "Contestaría esto:", "callar": "No contestaría.", "equipo": "Lo dejaría para el equipo."}[got["do"]]
    return jsonify(ok=True, head=head, text=got["text"], why=got["why"] if got["do"] != "contestar" else "",
                   dm="Y le mandaría el mensaje privado." if got["dm"] else "")


# ---------------------------------------------------------------- contestar a mano (28 dic, Mustapha: «dime qué mensaje es y qué le vas a enviar, yo te lo apruebo»)
def hand_accounts(cid):
    """Las cuentas de un cliente en las que se puede contestar."""
    accs = CampaignAccount.query.filter(CampaignAccount.campaign_id == cid, CampaignAccount.platform.in_(NETS)).all()
    accs.sort(key=lambda a: (NETS.index(a.platform), a.handle))
    return [a for a in accs if any(social.account_state(a, w)[0] for w in ("comment", "message"))]


def latest(acc):
    """Lo último que han escrito en una cuenta, leído de la red en el momento: ([{..., kind}], [fallos])."""
    out, bad = [], []
    tok = A.api_token_for(acc.platform, acc.handle)
    for what, kind, read in (("comment", "comentario", social_api.recent_comments), ("message", "privado", social_api.inbox)):
        if not tok or not social.account_state(acc, what)[0]:
            continue
        try:
            out += [{**i, "kind": kind} for i in read(acc.platform, A.api_access(tok), tok.ext_id, acc.handle)]
        except Exception as e:  # noqa: BLE001
            db.session.rollback()
            bad.append(("Comentarios: " if what == "comment" else "Mensajes: ") + social.nice_error(e))
    out.sort(key=lambda i: i["at"], reverse=True)
    return out, bad


@app.route("/admin/respuestas/ultimos")
@admin_required
@test_panel_only
def admin_auto_last():
    """Lo último que han escrito en una cuenta, para contestar a quien se quiera."""
    plans = A.dist_plans_q().order_by(Campaign.artist).all()
    cli = request.args.get("cliente", type=int)
    if all(p.id != cli for p in plans):                            # sin elegir cliente: el primero que tenga cuentas
        cli = next((p.id for p in plans if hand_accounts(p.id)), plans[0].id if plans else 0)
    accs = hand_accounts(cli)
    acc = next((a for a in accs if a.id == request.args.get("cuenta", type=int)), accs[0] if accs else None)
    items, bad = latest(acc) if acc else ([], [])
    db.session.commit()
    items = items[:60]
    seen = {e.ext_id: e for e in AutoEvent.query.filter(AutoEvent.platform == (acc.platform if acc else ""),
                                                        AutoEvent.ext_id.in_([i["id"][:190] for i in items] or [""]))}
    now = datetime.utcnow()
    for i in items:
        e = seen.get(i["id"][:190])
        i["public"] = i["kind"] == "comentario" and not i["done"] and not (e and e.reply_state == "hecho")
        # Meta deja escribir por privado a quien comenta durante 7 días, y a quien escribe, durante 24 horas
        i["dm"] = (acc.platform != "youtube" and not (e and e.dm_state == "hecho") and social.account_state(acc, "message")[0]
                   and now - i["at"] < (timedelta(days=7) if i["kind"] == "comentario" else timedelta(hours=24)))
        i["answered"] = i["done"] or bool(e and "hecho" in (e.reply_state, e.dm_state))
    return render_template("admin/auto_last.html", plans=plans, cli=cli, accs=accs, acc=acc, items=items, bad=bad)


@app.route("/admin/respuestas/contestar", methods=["POST"])
@admin_required
@test_panel_only
def admin_auto_hand():
    """Manda una respuesta escrita por el equipo a una sola persona: en público o por privado."""
    acc = db.session.get(CampaignAccount, request.form.get("acc", type=int) or 0) or abort(404)
    camp = social.plan_or_404(acc.campaign_id)
    back = redirect(url_for("admin_auto_last", cliente=camp.id, cuenta=acc.id))
    dm = request.form.get("act") == "privado"
    text = (request.form.get("texto") or "").strip()
    text = text[:880] if dm else " ".join(text.split())[:290]
    can, why = social.account_state(acc, "message" if dm else "comment")
    stop = paused(acc.platform, acc.handle) or paused(acc.platform, acc.handle, "privados" if dm else "comentarios")
    if not text or not can or stop:
        flash("Escribe el texto antes de mandarlo." if not text else why if not can else
              f"La cuenta está parada hasta las {A.local_dt(stop).strftime('%H:%M del %d/%m')}: la red pidió ir más despacio.", "error")
        return back
    items, bad = latest(acc)                                       # se vuelve a leer: solo se contesta a algo que sigue ahí
    it = next((i for i in items if i["id"] == request.form.get("id")), None)
    ev = AutoEvent.query.filter_by(platform=acc.platform, ext_id=(it or {"id": ""})["id"][:190]).first() if it else None
    if not it or not dm and it["kind"] != "comentario":
        flash(bad[0] if bad else "Ese mensaje ya no está, o han escrito algo más después. Míralo otra vez.", "error")
        return back
    if (ev.dm_state if dm else ev.reply_state) in ("hecho", "mandando") if ev else it["done"] and not dm:
        flash("Ya se le ha contestado.", "error")
        return back
    now = datetime.utcnow()
    if not ev:
        ev = AutoEvent(campaign_id=camp.id, platform=acc.platform, handle=acc.handle, kind=it["kind"], ext_id=it["id"][:190], media=it["media"][:120],
                       url=it["url"][:500], person=(it["person"] or "?" + it["id"])[:120], who=it["who"][:120], text=it["text"][:300],
                       said_at=it["at"], created_at=now, code=_code())
        db.session.add(ev)
    if dm:
        ev.dm_state, ev.dm_text = "mandando", text
    else:
        ev.reply_state, ev.reply_text = "mandando", text
    try:
        db.session.commit()                                        # se apunta antes de mandar: dos clics seguidos no mandan dos veces
    except A.IntegrityError:
        db.session.rollback()
        flash("Ya se le estaba contestando.", "error")
        return back
    tok = A.api_token_for(acc.platform, acc.handle)
    try:
        access = A.api_access(tok)
        if dm:
            social_api.message(acc.platform, access, text, *((it["id"],) if it["kind"] == "comentario" else ("", it["person"])))
        else:
            social_api.reply(acc.platform, access, it["id"], text)
        state, msg = "hecho", ("Privado enviado." if dm else "Contestado en público.")
    except Exception as e:  # noqa: BLE001
        kind = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
        if kind in ("spam", "ritmo"):
            pause(acc.platform, acc.handle, PAUSE[kind], "" if kind == "spam" else "privados" if dm else "comentarios", now)
        state = "error"
        msg = ("La red ha tardado demasiado: mira si ha llegado antes de repetirlo." if isinstance(e, requests.Timeout) else "No se ha mandado. " + social.nice_error(e))
        ev.note = msg[:300]
        log.warning("Contestar a mano en %s @%s: %s", acc.platform, acc.handle, social.nice_error(e)[:200])
    if dm:
        ev.dm_state, ev.dm_at = state, now
    else:
        ev.reply_state, ev.reply_at = state, now
    audit("respuesta_a_mano", f"{camp.artist} · {acc.platform} @{acc.handle} · {'privado' if dm else 'público'}: {state}")
    db.session.commit()
    flash(msg, "ok" if state == "hecho" else "error")
    return back


@app.route("/admin/respuestas/comprobar", methods=["POST"])
@admin_required
@test_panel_only
def admin_auto_look():
    """Botón «Comprobar»: lee los comentarios y los mensajes de una cuenta y dice si la red deja. No contesta ni guarda nada."""
    acc = db.session.get(CampaignAccount, request.form.get("acc", type=int) or 0) or abort(404)
    social.plan_or_404(acc.campaign_id)
    if not A._traffic_allowed(f"leer:{current_user.id}", 120):
        return jsonify(ok=False, text="Muchas comprobaciones seguidas. Espera un rato.")
    good, out = True, []
    for what, name, read in (("comment", "Comentarios", social_api.recent_comments), ("message", "Mensajes", social_api.chats)):
        if what == "message" and social_api.MESSAGE.get(acc.platform) is None:
            continue
        can, why = social.account_state(acc, what)
        if not can:
            good = False
            out.append(f"{name}: {why}")
            continue
        try:
            tok = A.api_token_for(acc.platform, acc.handle)
            rows = read(acc.platform, A.api_access(tok), tok.ext_id, acc.handle)
            hidden = sum(1 for r in rows if not r["person"])
            out.append(f"{name}: {len(rows)}" + (f" ({hidden} sin decir de quién)" if hidden else ""))
        except Exception as e:  # noqa: BLE001 — aquí el fallo es justo lo que se quiere ver
            db.session.rollback()
            good = False
            out.append(f"{name}: {social.nice_error(e)}")
            log.warning("Comprobar %s @%s, %s: %s", acc.platform, acc.handle, name, social.nice_error(e)[:200])
    db.session.commit()
    return jsonify(ok=good, text=" · ".join(out))


@app.route("/admin/respuestas/revisar/<int:eid>", methods=["POST"])
@admin_required
@test_panel_only
def admin_auto_check(eid):
    """El equipo aprueba (cambiando lo que quiera) o descarta lo que ha escrito la IA."""
    ev = db.session.get(AutoEvent, eid) or abort(404)
    r = rule_or_404(ev.rule_id)
    back = redirect(url_for("admin_autos", cliente=request.form.get("cliente", type=int)))
    if "revisar" not in (ev.reply_state, ev.dm_state):
        flash("Esa ya no estaba esperando.", "error")
        return back
    if request.form.get("act") == "no":
        _drop(ev, "No contestar.")
        flash("No se le contesta.", "ok")
    elif not r.on:
        flash("La respuesta está apagada. Enciéndela para poder mandar.", "error")
        return back
    else:
        text = (request.form.get("texto") or "").strip()
        if not text:
            flash("Escribe el texto antes de mandarlo.", "error")
            return back
        if ev.kind == "privado":
            ev.dm_state, ev.dm_text = "espera", text[:880]
        else:
            ev.reply_state, ev.reply_text = "espera", " ".join(text.split())[:290]
            ev.dm_state = "espera" if request.form.get("privado") and private(r) and ev.platform != "youtube" else ""
        ev.note = ""
        audit("respuesta_aprobada", f"{r.campaign.artist} · {ev.platform} @{ev.handle}")
        flash("Aprobada: sale en menos de un minuto." if ev.kind == "privado" else "Aprobada: sale cuando le toque.", "ok")
    db.session.commit()
    A._ttl.pop("auto_alerts", None)
    return back


@app.route("/admin/respuestas/<int:rid>/accion", methods=["POST"])
@admin_required
@test_panel_only
def admin_auto_act(rid):
    r, act = rule_or_404(rid), request.form.get("act")
    if act == "encender":
        probs = problems(r)
        if probs:
            flash(" ".join(probs), "error")
            return redirect(url_for("admin_auto", rid=rid))
        r.on, r.on_at, r.note = True, datetime.utcnow(), ""
        flash("Encendida: contesta a lo que escriban desde ahora.", "ok")
    elif act == "apagar":
        r.on = False
        flash("Apagada. Ya no contesta a nadie.", "ok")
    elif act == "reservo":
        ev = AutoEvent.query.filter_by(id=request.form.get("eid", type=int), rule_id=r.id).first() or abort(404)
        ev.booked_at = None if ev.booked_at else datetime.utcnow()
        flash("Apuntado.", "ok")
    elif act == "borrar":
        r.on = False
        audit("respuesta_borrada", f"{r.campaign.artist} · {r.name}")
        for col in (AutoEvent.reply_state, AutoEvent.dm_state):
            AutoEvent.query.filter(AutoEvent.rule_id == r.id, col.in_(("pensar", "revisar", "espera"))).update({col: "saltado"}, synchronize_session=False)
        db.session.delete(r)
        db.session.commit()
        flash("Borrada. Los números de sus vídeos se quedan.", "ok")
        return redirect(url_for("admin_autos"))
    else:
        abort(400)
    if act in ("encender", "apagar"):
        audit("respuesta_" + ("encendida" if r.on else "apagada"), f"{r.campaign.artist} · {r.name}")
    db.session.commit()
    return redirect(url_for("admin_autos") if request.form.get("volver") == "lista" else url_for("admin_auto", rid=rid))


if A.PRODUCTION and not A.os.environ.get("PYTEST_CURRENT_TEST"):
    A.threading.Thread(target=social._loop, args=("respuestas", 731951, 30, run_rules), daemon=True, name="respuestas").start()

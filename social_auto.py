"""El motor de los agentes que contestan comentarios y mensajes (28 dic, Felipe: «un ManyChat propio de ClipProfit»; Mustapha: «un agente
que trabaje solo, totalmente solo»). Los modelos (AutoAgent, AutoEvent) están en app.py, lo que habla con las redes en social_api.py, la IA
en social_ia.py, y el chat con él, en social_agent.py.

Cómo va: cada medio minuto se leen los comentarios y mensajes nuevos de las cuentas de cada agente encendido (scan), se apunta a quién hay
que contestar, la IA decide y escribe (think) y sale al ritmo puesto (answer). Nadie lo revisa antes. Lo que no debe resolver una máquina
(quejas, cobros, temas legales, lo que no sabe) se lo pasa al equipo: sale arriba del todo en «Mensajes» y se avisa por correo (tell_team).

Reglas para no poner en riesgo las cuentas (no quitarlas):
- Todo nace apagado y solo se contesta lo escrito después de encenderlo.
- Respuestas públicas separadas por un rato al azar (de serie, de 2 a 8 minutos) y con tope al día (de serie, 150).
- Una respuesta por persona y vídeo. Nunca dos veces el mismo comentario.
- Si la red avisa de abuso, esa cuenta se para sola un día y el panel lo dice.
- No se pide seguir, dar me gusta ni comentar para recibir algo: las normas de Meta lo prohíben.
- Se calla en una conversación si ya ha escrito alguien del equipo, y su primer privado siempre dice que es automático.
"""
import hashlib
import random
import re
import secrets
import time
from datetime import datetime, timedelta

import requests
from flask import Response, has_request_context, redirect, request

import app as A
import official
import social
import social_api
import social_ia
from app import AutoAgent, AutoEvent, CampaignAccount, DIST_STATUS, SocialTalk, app, db, get_setting, log, set_setting

NETS = social.ASK
JOBS = (("comment", "comentario"), ("message", "privado"))    # permiso que hace falta y qué se lee con él
LOOK = {"instagram": 60, "facebook": 60, "youtube": 600}      # cada cuántos segundos se miran los comentarios
DM_HOUR = 60                                                  # privados por cuenta y hora (Meta deja más, pero corta antes a algunas)
STALE = timedelta(hours=24)                                   # pasado un día ya no se contesta
AI_PASS, AI_SECONDS = 10, 60                                  # respuestas que escribe la IA en cada vuelta, y lo que puede tardar
AI_QUEUE = 30                                                 # con tantas esperando turno en una cuenta, la IA no escribe más
AI_PERSON = 20                                                # privados de la IA a la misma persona en un día
SIGN = " 🤖"                                                  # marca de los comentarios que escribe la IA
KEEP_DAYS = 90                                                # días que se guarda quién comentó y qué dijo
CASE_DAYS = 7                                                 # lo que espera al equipo se da por cerrado a los tantos días
MAIL_EVERY = timedelta(minutes=30)                            # como mucho un correo por agente cada tanto
PAUSE = {"spam": 24, "ritmo": 1, "permiso": 6}                # horas que se para una cuenta según el fallo
WHY = {"spam": "{red} ha avisado de que son demasiadas respuestas en {cuenta}. Se para 24 horas.",
       "ritmo": "{red} pide ir más despacio en {cuenta}. Se para una hora.",
       "permiso": "{red} no deja hacerlo en {cuenta}: {error}"}
ABC = "abcdefghjkmnpqrstuvwxyz23456789"
_looked = {}


# ---------------------------------------------------------------- textos y enlaces
def code_in(s):
    """El código de una persona dentro de una dirección o de los datos de una reserva; vacío si no hay."""
    m = re.search(r"(?:\b|%[0-9a-f]{2})cp(?:=|%3D|-)([a-z2-9]{10})(?![a-z0-9])", s or "", re.I)
    return m[1].lower() if m else ""


def _code():
    while True:
        c = "".join(secrets.choice(ABC) for _ in range(10))
        if not AutoEvent.query.filter_by(code=c).first():
            return c


def link_for(ev, n=1):
    return (A.BASE_URL or "http://127.0.0.1:5077") + "/r/" + ev.code + (f"/{n}" if n > 1 else "")


def _name(ev):
    if ev.platform == "facebook":
        return (ev.who or "").split(" ")[0]
    return "@" + ev.who if ev.who else ""


def fill(text, ev, links=0):
    """Pone el nombre y los enlaces ({enlace}, {enlace2}…). Sin nombre no quedan comas sueltas."""
    n = _name(ev)
    out = text.replace("{nombre}", n) if n else re.sub(r"[ ,]*\{nombre\}", "", text)
    return re.sub(r"\{enlace(\d*)\}", lambda m: link_for(ev, int(m[1] or 1)) if int(m[1] or 1) <= links else "", out).strip()


def as_reply(ag, text):
    """Un comentario tal como se publica, con la marca de la IA si la lleva."""
    return text[:295] + (SIGN if ag.robot else "")


def called(platform, handle):
    """Cómo firma una cuenta: @usuario o, si es una página de Facebook que solo tiene número, su nombre."""
    acc = CampaignAccount.query.filter_by(platform=platform, handle=handle).first() if handle.isdigit() else None
    return shown(acc) if acc else "@" + handle


def as_first(name, text):
    """El primer privado a una persona. Lo pide la ley europea de IA: no se puede quitar."""
    return f"🤖 Asistente automático de {name}\n\n{text}"


def as_after(name, text):
    """El privado que sale después de un comentario."""
    return text[:880] + f"\n\nMensaje automático de {name}"


def shown(acc):
    """Cómo se llama una cuenta para quien lee (las páginas de Facebook solo tienen un número)."""
    return acc.display_name if acc.handle.isdigit() and acc.display_name else "@" + acc.handle


# ---------------------------------------------------------------- en qué cuentas trabaja
def off_ids(ag):
    return {int(x) for x in (ag.off or "").split(",") if x.isdigit()}


def client_accounts(cid):
    def load():
        rows = CampaignAccount.query.filter(CampaignAccount.campaign_id == cid, CampaignAccount.platform.in_(NETS)).all()
        return sorted(rows, key=lambda a: (NETS.index(a.platform), a.handle))
    if has_request_context() and request.method == "GET":       # al pintar Mensajes se pide cinco veces
        return list(A._per_request(f"client_accounts:{cid}", load))
    return load()


def accounts(ag, what=""):
    """Las cuentas en las que contesta: todas las del cliente con permiso, menos las que se le ha dicho que no toque.
    what: «comment» o «message», para saber en cuáles puede hacer una cosa concreta."""
    want = [w for w, _k in JOBS if (not what or w == what) and (ag.comments if w == "comment" else ag.dms)]
    off = off_ids(ag)
    return [a for a in client_accounts(ag.campaign_id) if a.id not in off
            and any(not (w == "message" and a.platform == "youtube") and social.account_state(a, w)[0] for w in want)]


def live(now=None):
    """Los agentes que están trabajando ahora. Sin instrucciones no se contesta a nadie (29 dic, Mustapha)."""
    now = now or datetime.utcnow()
    return [a for a in AutoAgent.query.filter_by(on=True).order_by(AutoAgent.id)
            if not (a.stop_until and a.stop_until > now) and a.campaign and a.campaign.status == DIST_STATUS and a.orders]


def know(ag):
    """Lo que la IA necesita saber para contestar por este cliente."""
    return {"facts": [f["t"] for f in ag.knows], "orders": ag.orders, "tone": ag.tone or "", "links": [x["n"] for x in ag.links], "ai": ag.ai_model or ""}


# ---------------------------------------------------------------- pausas por cuenta
def _pause_key(platform, handle, what=""):
    k = f"auto_pausa:{platform}:{handle.lower()}{':' + what if what else ''}"
    return k if len(k) <= 60 else k[:47] + ":" + hashlib.sha1(k.encode()).hexdigest()[:12]      # la clave de un ajuste no puede ser más larga


def paused(platform, handle, what="", now=None):
    """Hasta cuándo está parada una cuenta (o solo sus privados), si lo está."""
    v = get_setting(_pause_key(platform, handle, what), "").split("|")[0]
    try:
        d = datetime.fromisoformat(v) if v else None
    except ValueError:
        d = None
    return d if d and d > (now or datetime.utcnow()) else None


def pause(platform, handle, hours, what="", now=None, why=""):
    until = ((now or datetime.utcnow()) + timedelta(hours=hours)).isoformat(timespec="seconds")
    set_setting(_pause_key(platform, handle, what), until + ("|" + why if why else ""))


def pauses(ag, now=None):
    """Por qué está parada alguna de sus cuentas, en claro."""
    out = []
    for a in client_accounts(ag.campaign_id):
        for what in ("", "comentarios", "privados"):
            if a.id not in off_ids(ag) and paused(a.platform, a.handle, what, now):
                out.append(get_setting(_pause_key(a.platform, a.handle, what), "").partition("|")[2] or f"{shown(a)} está parada unas horas.")
    return out


def _trouble(ag, platform, handle, e, what, now):
    """Un fallo de la red al leer o al contestar: para la cuenta si hace falta y lo apunta. Devuelve de qué tipo es."""
    kind = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
    if kind in PAUSE:
        acc = CampaignAccount.query.filter_by(campaign_id=ag.campaign_id, platform=platform, handle=handle).first()
        why = WHY[kind].format(red=official.LABELS[platform], cuenta=shown(acc) if acc else "@" + handle, error=social.nice_error(e))[:300]
        pause(platform, handle, PAUSE[kind], "" if kind == "spam" else what, now, why)
        ag.note = why
    return kind


# ---------------------------------------------------------------- 1) mirar qué hay nuevo
def held(ev_q, now):
    """La última vez que esta conversación pasó al equipo, si sigue en sus manos: sin atender, o atendida hace menos de un día."""
    return ev_q.filter(AutoEvent.team_at.isnot(None), db.or_(AutoEvent.team_done.is_(None), AutoEvent.team_done > now - STALE)).order_by(
        AutoEvent.id.desc()).first()


def note(ag, acc, kind, it, now):
    """Apunta a una persona a la que hay que contestar. None si ya se le contestó en ese vídeo."""
    person = (it["person"] or "?" + it["id"])[:120]            # si la red no dice quién es, cada comentario cuenta como una persona
    ev = AutoEvent(agent_id=ag.id, campaign_id=ag.campaign_id, platform=acc.platform, handle=acc.handle, kind=kind, ext_id=it["id"][:190],
                   media=it["media"][:120], url=it["url"][:500], person=person, who=it["who"][:120], text=it["text"][:300], said_at=it["at"],
                   created_at=now, code=_code(), reply_state="pensar" if kind == "comentario" else "", dm_state="pensar" if kind == "privado" else "")
    same = AutoEvent.query.filter(AutoEvent.platform == acc.platform, AutoEvent.handle == acc.handle, AutoEvent.kind == kind, AutoEvent.person == person)
    if kind == "comentario":
        if same.filter(AutoEvent.media == ev.media).first():
            return None
    else:
        same.filter(AutoEvent.dm_state.in_(("pensar", "espera"))).update(                  # lo que aún no había salido ya no vale: ha escrito algo más
            {"dm_state": "saltado", "note": "Escribió algo más después."}, synchronize_session=False)
        old = held(same, now)
        today = same.filter(AutoEvent.created_at > now - STALE).count()
        if old or today >= AI_PERSON:                           # la conversación es del equipo: el agente no se mete, solo avisa de que sigue
            ev.dm_state, ev.team_at = "", now
            ev.note = old.note if old else "Lleva muchos mensajes hoy."
            if old and not old.team_done:
                old.team_done, ev.team_at = now, old.team_at    # una tarjeta por persona, con lo último que ha dicho y sin otro correo
                ev.text = (old.text + "\n" + ev.text)[-300:]
    db.session.add(ev)
    db.session.flush()
    return ev


def scan(now=None, force=False):
    """Lee los comentarios y mensajes nuevos de las cuentas de cada agente."""
    now, n, work = now or datetime.utcnow(), 0, {}
    for ag in live(now):
        for what, kind in JOBS:
            for a in accounts(ag, what):
                w = work.setdefault((a.platform, a.handle.lower()), (ag, a, []))
                if w[0] is ag:                                 # la misma cuenta en dos clientes: solo la lleva el primero
                    w[2].append(kind)
    for key, (ag, acc, kinds) in work.items():
        if paused(*key, now=now) or not force and time.time() - _looked.get(key, 0) < LOOK[acc.platform]:
            continue
        _looked[key] = time.time()
        tok = A.api_token_for(acc.platform, acc.handle)
        for kind in kinds:
            what = kind + "s"
            if not tok or paused(*key, what, now):
                continue
            try:
                access = A.api_access(tok)
                items = (social_api.recent_comments if kind == "comentario" else social_api.inbox)(acc.platform, access, tok.ext_id, acc.handle)
            except Exception as e:  # noqa: BLE001 — una cuenta que falla no para las demás
                db.session.rollback()
                _trouble(ag, acc.platform, acc.handle, e, what, now)
                db.session.commit()
                log.warning("No se pudieron leer los %s de %s @%s: %s", what, acc.platform, acc.handle, social.nice_error(e)[:200])
                continue
            known = {x for (x,) in db.session.query(AutoEvent.ext_id).filter(AutoEvent.platform == acc.platform,
                                                                             AutoEvent.ext_id.in_([i["id"][:190] for i in items] or [""]))}
            for it in sorted(items, key=lambda i: i["at"]):
                if it["id"][:190] in known or it["done"] or it["at"] < ag.on_at or now - it["at"] > STALE:
                    continue
                n += bool(note(ag, acc, kind, it, now))
            db.session.commit()
    return n


# ---------------------------------------------------------------- 2) la IA decide y escribe
def _drop(ev, why):
    """Ya no se contesta a esta persona."""
    for col in ("reply_state", "dm_state"):
        if getattr(ev, col) in ("pensar", "espera"):
            setattr(ev, col, "saltado")
    ev.note = why[:300]


def drop_waiting(ag, why):
    """Al apagarlo: lo que no había salido ya no sale."""
    for ev in AutoEvent.query.filter(AutoEvent.agent_id == ag.id, db.or_(AutoEvent.reply_state.in_(("pensar", "espera")), AutoEvent.dm_state.in_(("pensar", "espera")))):
        _drop(ev, why)


def _bare(s):
    return re.sub(r"[^a-z0-9ñ]+", "", A._plain(re.sub(r"https?://\S+", "", s or "")))[:80]


def left_to_team(ev, rows, now):
    """Por qué no tiene que contestar la IA en esta conversación; vacío si le toca. rows: la conversación, de vieja a nueva."""
    if not rows or rows[-1]["mine"]:
        return "Ya se le ha contestado."
    if rows[-1]["id"][:190] != ev.ext_id:
        return "Escribió algo más después."
    ours = {_bare(t) for (t,) in db.session.query(AutoEvent.dm_text).filter(
        AutoEvent.platform == ev.platform, AutoEvent.handle == ev.handle, AutoEvent.dm_state == "hecho", AutoEvent.agent_id.isnot(None),
        db.or_(AutoEvent.person == ev.person, db.and_(AutoEvent.who == ev.who, AutoEvent.who != "")))}
    if any(m["mine"] and m["at"] > now - STALE and _bare(m["text"]) not in ours for m in rows):
        return "Ya está hablando con esta persona alguien del equipo."
    return ""


def caption_of(platform, media, url):
    """El texto del vídeo donde ha comentado, si el panel lo tiene."""
    keys = [f"{platform}:{k}" for k in (media, (url or "").rstrip("/").rsplit("/", 1)[-1]) if k]
    row = db.session.query(A.Submission.caption).filter(A.Submission.video_key.in_(keys), A.Submission.caption != "").first() if keys else None
    return row[0] if row else ""


def _chat(ev, tok):
    """La conversación entera con esa persona."""
    return social_api.talk(ev.platform, A.api_access(tok), tok.ext_id, ev.handle, ev.person)


def can_dm(ag, platform, handle, now=None):
    """¿Puede escribir por privado a quien comenta en esta cuenta?"""
    tok = A.api_token_for(platform, handle)
    return bool(ag.dms and platform != "youtube" and tok and social_api.can("message", platform, tok.scope_set)
                and not paused(platform, handle, "privados", now))


def last_said(platform, handle):
    """Lo último que ha contestado en público en esta cuenta: así no se repite."""
    q = AutoEvent.query.filter_by(platform=platform, handle=handle, kind="comentario", reply_state="hecho")
    return [e.reply_text for e in q.order_by(AutoEvent.reply_at.desc()).limit(5)]


def think(now=None):
    """La IA lee lo pendiente y decide: contestar, callar o pasárselo al equipo. Lo que escribe sale solo, a su ritmo."""
    now, n, start = now or datetime.utcnow(), 0, time.time()
    agents = {a.id: a for a in live(now)}
    todo = [e.id for e in AutoEvent.query.filter(AutoEvent.agent_id.in_(list(agents) or [0]), db.or_(AutoEvent.reply_state == "pensar", AutoEvent.dm_state == "pensar"))
            .order_by(AutoEvent.kind.desc(), AutoEvent.id.desc())]                        # primero los privados y lo más nuevo
    for eid in todo:
        if n >= AI_PASS or time.time() - start > AI_SECONDS:
            break
        ev = db.session.get(AutoEvent, eid)
        ag = db.session.get(AutoAgent, ev.agent_id)
        if now - (ev.said_at or ev.created_at) > STALE:
            _drop(ev, "Ha pasado más de un día.")
            db.session.commit()
            continue
        why = social_ia.blocked(now)
        if why:
            ag.note = why
            db.session.commit()
            break
        tok = A.api_token_for(ev.platform, ev.handle)
        if not ag.on or not tok or paused(ev.platform, ev.handle, now=now) or paused(ev.platform, ev.handle, ev.kind + "s", now):
            continue
        rows, last = [], []
        if ev.kind == "comentario":
            mine = AutoEvent.query.filter_by(platform=ev.platform, handle=ev.handle, kind="comentario")
            if mine.filter_by(reply_state="espera").count() >= AI_QUEUE:
                continue                                                                  # no se paga por escribir lo que no va a salir
            last = last_said(ev.platform, ev.handle)
        else:
            try:
                rows = _chat(ev, tok)
            except Exception as e:  # noqa: BLE001 — se vuelve a probar en la próxima vuelta
                db.session.rollback()
                log.warning("No se pudo leer la conversación de %s @%s: %s", ev.platform, ev.handle, social.nice_error(e)[:200])
                continue
            why = left_to_team(ev, rows, now)
            if why:
                _drop(ev, why)
                db.session.commit()
                continue
            name = _name(ev)
            rows = [{**m, "text": m["text"].replace(name, "{nombre}") if name else m["text"]} for m in rows]
        ask = dict(kind=ev.kind, platform=ev.platform, handle=ev.handle, client=ag.campaign.artist, know=know(ag), text=ev.text, talk=rows, last=last,
                   can_dm=ev.kind == "comentario" and ev.dm_state != "error" and can_dm(ag, ev.platform, ev.handle, now),
                   caption=caption_of(ev.platform, ev.media, ev.url) if ev.kind == "comentario" else "")
        db.session.commit()                                                               # la base de datos queda libre mientras escribe
        n += 1
        try:
            got = social_ia.write(**ask)
        except social_ia.IAError as e:
            ag.note = str(e)[:300]
            social_ia.rest(e, now)
            break
        except Exception:  # noqa: BLE001 — un texto que hace fallar algo no puede parar a los demás
            db.session.rollback()
            log.exception("La IA de las respuestas ha fallado")
            _drop(ev, "La IA ha fallado con este mensaje.")
            db.session.commit()
            continue
        db.session.refresh(ev)
        db.session.refresh(ag)
        if not ag.on or "pensar" not in (ev.reply_state, ev.dm_state):                    # lo han apagado mientras escribía
            _drop(ev, "Se apagó.")
            db.session.commit()
            continue
        if "la ia" in (ag.note or "").lower():
            ag.note = ""
        ev.hot = ev.hot or got["hot"]
        if got["do"] == "callar":
            _drop(ev, got["why"] or "No hacía falta contestar.")
        else:
            if got["do"] == "equipo":
                ev.team_at, ev.note = ev.team_at or now, got["why"]
            state = "espera" if got["text"] else "saltado"
            if ev.kind == "privado":
                ev.dm_state, ev.dm_text = state, got["text"][:900]
            else:
                ev.reply_state, ev.reply_text = state, got["text"][:290]
                if got["dm"]:
                    ev.dm_state, ev.dm_text = "espera", got["dm"][:900]
        db.session.commit()
    return n


# ---------------------------------------------------------------- 3) contestar
def gap(ag, ev):
    """Segundos hasta la siguiente respuesta pública: al azar entre los minutos puestos (31 dic, Mustapha: «aleatoria, no siempre 10 min»).
    Sale del número de la última, así no cambia cada vez que se mira."""
    a = max(1, ag.gap_from or 2)
    return random.Random(f"{ag.id}:{ev.id}").uniform(a, max(a, ag.gap_to or 8)) * 60


def in_hours(ag, now):
    a, b, h = ag.hour_from or 0, ag.hour_to if ag.hour_to is not None else 24, A._local(now).hour
    return a <= h < b if a < b else (h >= a or h < b)


def _told(ev, now):
    """¿Ya se le ha dicho a esta persona que quien contesta es automático?"""
    return bool(AutoEvent.query.filter(AutoEvent.platform == ev.platform, AutoEvent.handle == ev.handle, AutoEvent.person == ev.person,
                                       AutoEvent.agent_id.isnot(None), AutoEvent.kind == "privado", AutoEvent.dm_state == "hecho",
                                       AutoEvent.dm_at > now - timedelta(days=30)).first())


def _failed(ag, ev, e, what, now):
    """Qué se hace con un fallo al mandar. Devuelve el estado en que queda esa respuesta."""
    kind = _trouble(ag, ev.platform, ev.handle, e, what, now)
    ev.note = social.nice_error(e)[:300]
    log.warning("El agente no pudo contestar en %s @%s (%s): %s", ev.platform, ev.handle, what, ev.note[:200])
    return "saltado" if kind == "cerrado" else "espera" if kind == "ritmo" else "error"


def _send_dm(ag, ev, tok, access, now):
    links = len(ag.links)
    if ev.kind == "privado":
        try:
            why = left_to_team(ev, _chat(ev, tok), now)            # entre que se escribe y se manda puede haber contestado alguien
        except Exception:  # noqa: BLE001
            why = ""
        if why:
            return _drop(ev, why)
        text = fill(ev.dm_text or "", ev, links)[:880]
        if not _told(ev, now):
            text = as_first(called(ev.platform, ev.handle), text)
    else:
        text = as_after(called(ev.platform, ev.handle), fill(ev.dm_text or "", ev, links))
    try:
        social_api.message(ev.platform, access, text, *((ev.ext_id,) if ev.kind == "comentario" else ("", ev.person)))
        ev.dm_state, ev.dm_at, ev.dm_text, ag.note = "hecho", now, text, ""
    except Exception as e:  # noqa: BLE001
        ev.dm_state = "error" if isinstance(e, requests.Timeout) else _failed(ag, ev, e, "privados", now)


def _send_reply(ag, ev, access, now):
    text = as_reply(ag, fill(ev.reply_text, ev))
    try:
        social_api.reply(ev.platform, access, ev.ext_id, text)
        ev.reply_state, ev.reply_at, ev.reply_text, ag.note = "hecho", now, text, ""
    except Exception as e:  # noqa: BLE001
        ev.reply_state = "error" if isinstance(e, requests.Timeout) else _failed(ag, ev, e, "comentarios", now)


def answer(now=None):
    """Manda lo pendiente: los privados enseguida (la persona espera) y las respuestas públicas a su ritmo."""
    now, n, by = now or datetime.utcnow(), 0, {}
    agents = {a.id: a for a in live(now)}
    for e in AutoEvent.query.filter(AutoEvent.agent_id.in_(list(agents) or [0]), db.or_(AutoEvent.reply_state == "espera", AutoEvent.dm_state == "espera")):
        if now - (e.said_at or e.created_at) > STALE:
            _drop(e, "Ha pasado más de un día.")
        else:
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
        evs.sort(key=lambda e: e.id)
        for e in [x for x in evs if x.dm_state == "espera"][:max(0, min(room, 5))]:
            if paused(platform, handle, "privados", now) or paused(platform, handle, now=now):
                break
            _send_dm(agents[e.agent_id], e, tok, access, now)
            db.session.commit()
            n += 1
        if paused(platform, handle, now=now) or paused(platform, handle, "comentarios", now):
            continue
        last = mine.filter(AutoEvent.reply_state == "hecho").order_by(AutoEvent.reply_at.desc()).first()
        today = mine.filter(AutoEvent.reply_state == "hecho", AutoEvent.reply_at > now - timedelta(hours=24)).count()
        for e in sorted((x for x in evs if x.reply_state == "espera"), key=lambda x: (not x.hot, -x.id)):      # primero los interesados y lo más nuevo
            ag = agents[e.agent_id]
            if e.dm_state in ("error", "saltado") and e.dm_text:        # el privado no le ha llegado: que no diga que se lo ha mandado
                e.reply_state, e.dm_state, e.dm_text = "pensar", "error", ""
                db.session.commit()
                continue
            if e.dm_state == "espera" or not in_hours(ag, now) or today >= (ag.day_limit or 150):
                continue
            if last and last.reply_at and (now - last.reply_at).total_seconds() < gap(ag, last):
                break
            _send_reply(ag, e, access, now)
            db.session.commit()
            n += 1
            break                                                                   # una por pasada y cuenta
    return n


# ---------------------------------------------------------------- 4) lo que necesita al equipo
def cases(ids=None):
    """A quién tiene que atender el equipo, lo más antiguo primero."""
    q = AutoEvent.query.filter(AutoEvent.team_at.isnot(None), AutoEvent.team_done.is_(None))
    return (q if ids is None else q.filter(AutoEvent.campaign_id.in_(ids or [0]))).order_by(AutoEvent.said_at)


def tell_team(now=None):
    """Un correo a cada admin que ve «Mensajes» cuando el agente le pasa a alguien. Se juntan: uno por agente cada media hora."""
    now, sent = now or datetime.utcnow(), 0
    waiting = {}
    for e in cases():
        waiting.setdefault(e.agent_id, []).append(e)
    for aid, evs in waiting.items():
        ag, key = db.session.get(AutoAgent, aid or 0), f"agente_correo_{aid}"
        try:
            last = datetime.fromisoformat(get_setting(key, "") or "2000-01-01")
        except ValueError:
            last = datetime(2000, 1, 1)
        new = [e for e in evs if e.team_at > last]
        if not ag or not new or now - last < MAIL_EVERY or not A.mail_ready():
            continue
        set_setting(key, now.isoformat())
        db.session.commit()
        name, many = ag.campaign.artist, len(new) > 1
        lines = [f"{e.who or 'Alguien'} ({official.LABELS[e.platform]}): «{' '.join((e.text or 'foto o audio').split())[:160]}». {e.note}" for e in new[:6]]
        lines += [f"Y {len(new) - 6} más."] if len(new) > 6 else []
        link = A.public_url(f"/admin/respuestas?cliente={ag.campaign_id}")
        subject = f"{name}: {len(new)} personas necesitan que las atiendas" if many else f"{name}: una persona necesita que la atiendas"
        html = A.mail_html("Tu agente necesita que mires esto", lines, ("Verlo en el panel", link))
        for u in A.User.query.filter_by(is_admin=True).order_by(A.User.id):
            if u.email and not A.is_demo(u) and A.admin_can("admin_autos", u) and ag.campaign.private_to in (None, u.id):
                sent += bool(A.send_mail(u.email, subject, "\n".join(lines + ["", link]), html=html, kind="agente", user_id=u.id))
    return sent


def run(now=None):
    if AutoAgent.query.filter_by(on=True).first():
        scan(now)
        think(now)
        answer(now)
        tell_team(now)


def wake(now=None):
    import social_agent                                       # aquí dentro: aquel módulo usa este
    import social_inbox
    social_inbox.back_sync(now)
    social_agent.wake(now)


def forget_people(now=None):
    """A los KEEP_DAYS días se borra quién comentó y qué dijo; se quedan los números de cada vídeo."""
    now = now or datetime.utcnow()
    old = now - timedelta(days=KEEP_DAYS)
    cases().filter(AutoEvent.team_at < now - timedelta(days=CASE_DAYS)).order_by(None).update({"team_done": now}, synchronize_session=False)
    AutoAgent.query.filter(AutoAgent.exam_js != "").update({"exam_js": ""}, synchronize_session=False)          # los exámenes de antes: ya no se usan
    SocialTalk.query.filter(db.or_(SocialTalk.said_at < old, SocialTalk.said_at.is_(None))).delete(synchronize_session=False)
    import social_faces                                       # aquí dentro: aquel módulo usa este
    social_faces.forget()
    return AutoEvent.query.filter(AutoEvent.created_at < old, AutoEvent.person != "").update(
        {"person": "", "who": "", "text": "", "reply_text": "", "dm_text": "", "team_text": "", "note": ""}, synchronize_session=False)


# ---------------------------------------------------------------- 5) su enlace y la reserva
def target(ev, n=1):
    """A dónde lleva el enlace de esa persona, diciendo de qué red, cuenta y vídeo viene."""
    ag = db.session.get(AutoAgent, ev.agent_id or 0)
    links = ag.links if ag else []
    camp = db.session.get(A.Campaign, ev.campaign_id or 0)
    base = links[n - 1]["u"] if 0 < n <= len(links) else (camp.go_url if camp else "") or get_setting("go_default", "") or A.LANDING_URL
    if re.search(r"^https?://(wa\.me|api\.whatsapp\.com|t\.me)/", base):
        return base
    vid = (ev.url or "").rstrip("/").rsplit("/", 1)[-1].split("?")[0] or ev.media or "privado"
    base, _s, anchor = base.partition("#")
    return (f"{base}{'&' if '?' in base else '?'}utm_source={ev.platform}&utm_medium=mensaje&utm_campaign={A.quote(ev.handle)}"
            f"&utm_content={A.quote(vid)}&utm_term=cp-{ev.code}&cp={ev.code}" + (f"#{anchor}" if anchor else ""))


@app.route("/r/<code>")
@app.route("/r/<code>/<int:n>")
def auto_link(code, n=1):
    """El enlace de una persona. Se apunta que lo ha abierto (sin guardar su IP) y se le lleva a la web del cliente."""
    ev = AutoEvent.query.filter_by(code=(code or "").lower()[:12]).first()
    if not ev:
        return redirect(get_setting("go_default", "") or A.LANDING_URL)
    ua = request.headers.get("User-Agent", "")
    if not A._BOT_UA.search(ua) and A._traffic_allowed("r:" + (request.remote_addr or "")[:64], 60):
        ev.clicks, ev.click_at = (ev.clicks or 0) + 1, ev.click_at or datetime.utcnow()
        db.session.commit()
    resp = redirect(target(ev, n))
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
    """De qué vídeo vino una reserva del panel, si llegó por un mensaje del agente."""
    if not lead:
        return None
    if not has_request_context():
        return AutoEvent.query.filter_by(lead_id=lead.id).first()
    # Reservas pregunta por todas: se leen de una vez
    return A._per_request("lead_origins", lambda: {e.lead_id: e for e in AutoEvent.query.filter(AutoEvent.lead_id.isnot(None)).order_by(AutoEvent.id.desc())}).get(lead.id)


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


# ---------------------------------------------------------------- 6) los números
def numbers(ids, since=None, media=False):
    """Personas, contestados, interesados, privados, clics y reservas (de los últimos 30 días), en total o por vídeo."""
    count = lambda cond: db.func.sum(db.case((cond, 1), else_=0))
    cols = [db.func.count(AutoEvent.id), count(db.or_(AutoEvent.reply_state == "hecho", AutoEvent.dm_state == "hecho")), count(AutoEvent.hot.is_(True)),
            count(AutoEvent.dm_state == "hecho"), count(AutoEvent.clicks > 0), count(AutoEvent.booked_at.isnot(None))]
    q = db.session.query(*([AutoEvent.platform, AutoEvent.handle, AutoEvent.media, db.func.max(AutoEvent.url)] if media else []), *cols).filter(
        AutoEvent.campaign_id.in_(ids or [0]), AutoEvent.created_at > (since or datetime.utcnow() - timedelta(days=30)))
    keys = ("people", "answered", "hot", "dms", "clicks", "booked")
    if not media:
        return dict(zip(keys, (int(x or 0) for x in q.one())))
    rows = q.filter(AutoEvent.media != "").group_by(AutoEvent.platform, AutoEvent.handle, AutoEvent.media).all()
    out = [{"platform": r[0], "handle": r[1], "media": r[2], "url": r[3], **dict(zip(keys, (int(x or 0) for x in r[4:])))} for r in rows]
    out.sort(key=lambda r: (-r["booked"], -r["clicks"], -r["hot"], -r["people"]))
    keys = {f"{r['platform']}:{k}": r for r in out for k in (r["media"], (r["url"] or "").rstrip("/").rsplit("/", 1)[-1])}
    for key, cap in db.session.query(A.Submission.video_key, A.Submission.caption).filter(        # el texto del vídeo, para reconocerlo
            A.Submission.campaign_id.in_(ids or [0]), A.Submission.video_key.in_(list(keys)[:900] or [""])):
        keys[key]["title"] = " ".join((cap or "").split())[:70]
    return out


def reach(ids, since=None):
    """Para qué está el agente (29 dic, Mustapha: «redirigir a la página web e interactuar con la audiencia»): personas a las que se ha contestado,
    a cuántas se les ha mandado el enlace y cuántas lo han abierto. Cada persona cuenta una vez. De los últimos 30 días."""
    who = db.func.coalesce(db.func.nullif(AutoEvent.person, ""), AutoEvent.code)
    count = lambda cond: db.func.count(db.distinct(db.case((cond, AutoEvent.platform + ":" + who))))
    sent = db.and_(AutoEvent.dm_state == "hecho", AutoEvent.dm_text.like("%/r/" + AutoEvent.code + "%"))
    row = db.session.query(count(db.or_(AutoEvent.reply_state == "hecho", AutoEvent.dm_state == "hecho")), count(db.or_(sent, AutoEvent.clicks > 0)), count(AutoEvent.clicks > 0)).filter(
        AutoEvent.campaign_id.in_(ids or [0]), AutoEvent.created_at > (since or datetime.utcnow() - timedelta(days=30))).one()
    return dict(zip(("talked", "sent", "web"), (int(x or 0) for x in row)))


def alert_count():
    """Para el número del menú: personas que atender y agentes con un problema."""
    try:
        return A.ttl_cache("auto_alerts", 30, lambda: AutoAgent.query.filter(AutoAgent.on.is_(True), AutoAgent.note != "").count() + cases().count())
    except Exception:  # noqa: BLE001
        db.session.rollback()
        return 0


app.jinja_env.globals.update(auto_alerts=alert_count, lead_origin=lead_origin)


if A.PRODUCTION and not A.os.environ.get("PYTEST_CURRENT_TEST"):
    A.threading.Thread(target=social._loop, args=("respuestas", 731951, 30, run, wake), daemon=True, name="respuestas").start()

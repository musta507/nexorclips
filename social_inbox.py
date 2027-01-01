"""La bandeja «Mensajes» (29 dic, Mustapha: «que se ponga todos los mensajes de las cuentas, separado por redes y todo muy intuitivo, que hay
función para responder a mano pero también con IA»): todos los comentarios y privados de las cuentas de los clientes.

- La pantalla (diseño 1, elegido por él): arriba, si la IA contesta y su interruptor; una barra cambia entre comentarios y privados; primero a quien
  la IA no ha sabido contestar y debajo, lo que escriben a la izquierda y lo que contesta la IA a la derecha. Se contesta en la misma fila.

- Se guarda una fila por conversación (SocialTalk en app.py): un comentario con sus respuestas, o lo hablado por privado con una persona.
- Se lee de las redes de fondo cada diez minutos y, con la página abierta, cada minuto (sync). Leer no manda nada ni marca nada como leído.
- Contesta la IA. No hay botón para escribir a mano: se quitó (29 dic, Mustapha: el diseño 4, «pero sin lo de contestar a mano»).
  Contesta sola la de social_auto.py, si está encendida; en un mensaje suelto, «Contestar» deja el texto de la IA (draft) y alguien lo lee,
  lo retoca si quiere y lo manda. Si el equipo contesta antes, la IA ya no escribe a esa persona.
- «Probar», en cada mensaje (1 ene 2027, Mustapha: «quiero probarlo en comentarios reales, en cada uno un botón de probar»): enseña lo que
  contestaría la IA a ese mensaje, sin mandarlo, y se puede corregir. Vale con la IA apagada.
"""
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace

import requests
from flask import abort, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user

import app as A
import official
import social
import social_agent as SG
import social_api
import social_auto as AU
import social_faces as SF
import social_ia
from app import AutoAgent, AutoEvent, Campaign, CampaignAccount, SocialFace, SocialTalk, admin_required, app, audit, db, log, test_panel_only

OPEN, BACK = timedelta(seconds=55), timedelta(minutes=10)     # cada cuánto se lee una cuenta: con la página abierta y de fondo
KEEP = timedelta(days=AU.KEEP_DAYS)                           # lo más antiguo que se guarda
ROOM = 30                                                     # mensajes que se guardan de cada conversación
FIRST, MORE = 30, 300                                         # conversaciones que se enseñan de entrada (y cada «Ver más»), y como mucho
BUSY = timedelta(seconds=60)
# Meta deja escribir por privado a quien comenta durante 7 días (una sola vez) y a quien escribe, durante 24 horas
DM_LEFT = {"comentario": timedelta(days=7), "privado": timedelta(hours=24)}
KINDS = (("comentarios", "Comentarios"), ("privados", "Privados"))      # la barra: dos partes de la misma página


# ---------------------------------------------------------------- leer de las redes
def _msg(i, text, at, mine, who="", **more):
    return {"i": str(i)[:190], "t": (text or "")[:1000], "a": at.isoformat(timespec="seconds"), "m": int(bool(mine)), "w": (who or "")[:120], **more}


def _when(m):
    return datetime.fromisoformat(m["a"])


def _same(m):
    return AU._bare(m["t"]) or m["t"].strip()


def merge(old, fresh):
    """Lo guardado con lo recién leído: la red manda, y se conservan lo más antiguo y lo que se acaba de mandar y aún no sale en ella."""
    ids, first, said = {m["i"] for m in fresh}, min(m["a"] for m in fresh), {_same(m) for m in fresh if m["m"]}
    keep = [m for m in old if m["i"] not in ids and (m["a"] < first or m.get("l") and _same(m) not in said)]
    return sorted(keep + fresh, key=lambda m: m["a"])[-ROOM:]


def settle(t):
    """Pone al día cuándo escribió la persona por última vez y si está esperando respuesta."""
    msgs = t.msgs
    their = [m["a"] for m in msgs if not m["m"] and (t.kind == "privado" or m["i"] == t.key or t.who and m["w"] == t.who)]
    mine = max((m["a"] for m in msgs if m["m"]), default="")
    said = max(their, default="")
    if said:
        t.said_at = datetime.fromisoformat(said)
    t.waiting = bool(said) and said > mine and not (t.done_at and t.done_at >= t.said_at)


def _put(acc, have, kind, key, who, person, msgs, now, answered=False, **more):
    """Guarda una conversación. Devuelve si ha cambiado algo."""
    t = have.get((kind, key))
    if t is None:
        if max(_when(m) for m in msgs) < now - KEEP:
            return False
        t = have[kind, key] = SocialTalk(platform=acc.platform, handle=acc.handle, kind=kind, key=key, person=person[:120], created_at=now)
        db.session.add(t)
    elif t.busy_at and t.busy_at > now - BUSY:                 # se está mandando algo ahora mismo: en la próxima vuelta
        return False
    before = (t.msgs_js, t.waiting, t.who, t.campaign_id)
    t.campaign_id, t.who = acc.campaign_id, (who or t.who or "")[:120]
    for k, v in more.items():
        setattr(t, k, v or getattr(t, k) or "")
    t.msgs = merge(t.msgs, msgs)
    if answered and not t.done_at and not any(m["m"] for m in t.msgs):      # la red dice que ya se contestó, aunque no enseñe la respuesta
        t.done_at = now
    settle(t)
    return before != (t.msgs_js, t.waiting, t.who, t.campaign_id)


def store(acc, comments=None, chats=None, now=None):
    """Guarda lo leído de una cuenta: los comentarios de recent_comments() y las conversaciones de threads()."""
    now, n = now or datetime.utcnow(), 0
    have = {(t.kind, t.key): t for t in SocialTalk.query.filter_by(platform=acc.platform, handle=acc.handle)}
    tops = {c["id"] for c in comments or ()}
    for c in comments or ():
        if c.get("parent") in tops:                            # una respuesta: ya va dentro de su comentario
            continue
        msgs = [_msg(c["id"], c["text"], c["at"], False, c["who"])] + [_msg(r["id"], r["text"], r["at"], r["mine"], r["who"]) for r in c.get("talk") or ()]
        n += _put(acc, have, "comentario", c["id"][:190], c["who"], c["person"], msgs, now, answered=c["done"],
                  media=c["media"][:120], url=c["url"][:500], caption=" ".join((c.get("caption") or "").split())[:300])
    for person, who, rows in chats or ():
        n += _put(acc, have, "privado", person[:190], who, person, [_msg(m["id"], m["text"], m["at"], m["mine"]) for m in rows], now)
    try:
        db.session.commit()
    except A.IntegrityError:                                   # lo ha guardado el otro servidor a la vez
        db.session.rollback()
    return n


def _read(job):
    """Lo que hay en una cuenta, hablando solo con la red: (número, comentarios, conversaciones, [(qué, fallo)])."""
    aid, platform, handle, ext, access, ways = job
    got, bad = {}, []
    for what, kind in ways:
        try:
            got[kind] = (social_api.recent_comments if kind == "comentario" else social_api.threads)(platform, access, ext, handle)
        except Exception as e:  # noqa: BLE001 — una cosa que falla no para las demás
            bad.append((kind, e))
    return aid, got.get("comentario"), got.get("privado"), bad


def ways(acc, now=None):
    """Lo que se puede leer de una cuenta ahora: [(permiso, tipo)]."""
    if AU.paused(acc.platform, acc.handle, now=now):
        return []
    return [(w, k) for w, k in AU.JOBS if social.account_state(acc, w)[0] and not AU.paused(acc.platform, acc.handle, k + "s", now)]


def sync(accs, older, now=None):
    """Lee las cuentas que llevan más de «older» sin mirarse, varias a la vez. Devuelve cuántas conversaciones han cambiado."""
    now, jobs, n = now or datetime.utcnow(), [], 0
    for a in accs:
        way = ways(a, now)
        if not way or a.msgs_at and a.msgs_at > now - older:
            continue
        mine = CampaignAccount.query.filter(CampaignAccount.id == a.id, db.or_(CampaignAccount.msgs_at.is_(None), CampaignAccount.msgs_at <= now - older)).update(
            {"msgs_at": now}, synchronize_session=False)       # solo la lee uno de los servidores
        db.session.commit()
        tok = A.api_token_for(a.platform, a.handle)
        if not mine or not tok:
            continue
        try:
            jobs.append((a.id, a.platform, a.handle, tok.ext_id, A.api_access(tok), way))
        except Exception as e:  # noqa: BLE001
            db.session.rollback()
            db.session.get(CampaignAccount, a.id).msgs_err = social.nice_error(e)[:300]
            db.session.commit()
    if not jobs:
        return 0
    with ThreadPoolExecutor(min(6, len(jobs))) as pool:
        for aid, comments, chats, bad in pool.map(_read, jobs):
            acc = db.session.get(CampaignAccount, aid)
            if not acc:
                continue
            n += store(acc, comments, chats, now)
            err = []
            for kind, e in bad:
                what = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
                if what in ("spam", "ritmo"):
                    AU.pause(acc.platform, acc.handle, AU.PAUSE[what], "" if what == "spam" else kind + "s", now)
                err.append(f"los {kind}s: {social.nice_error(e)}")
                log.warning("Bandeja: no se pudieron leer los %ss de %s @%s: %s", kind, acc.platform, acc.handle, social.nice_error(e)[:200])
            acc.msgs_err = " · ".join(err)[:300]
            db.session.commit()
    read = [(db.session.get(CampaignAccount, j[0]), j[4]) for j in jobs]
    return n + SF.fill([(a, access) for a, access in read if a], now)


def client_ready(cid):
    """Las cuentas de un cliente de las que se puede leer algo."""
    return [a for a in AU.client_accounts(cid) if any(social.account_state(a, w)[0] for w, _k in AU.JOBS)]


def back_sync(now=None):
    """De fondo: mantiene al día la bandeja de todos los clientes."""
    accs = CampaignAccount.query.join(Campaign, Campaign.id == CampaignAccount.campaign_id).filter(
        Campaign.status == A.DIST_STATUS, CampaignAccount.platform.in_(AU.NETS)).all()
    return sync(accs, BACK, now)


_reading, _readers = set(), ThreadPoolExecutor(2, thread_name_prefix="bandeja")


def read_behind(cid, accs, now=None):
    """Lee las cuentas de un cliente por detrás, sin que nadie espere: preguntar a las redes tarda de 4 a 7 segundos, y mientras tanto ocupaba
    uno de los huecos de la web y los clics de todo el equipo hacían cola (29 dic, auditoría de rendimiento). Devuelve si se está leyendo."""
    now = now or datetime.utcnow()
    if cid in _reading or not any(not a.msgs_at or a.msgs_at <= now - OPEN for a in accs):
        return cid in _reading
    _reading.add(cid)

    def work():
        try:
            with app.app_context():
                sync(client_ready(cid), OPEN)
        except Exception:  # noqa: BLE001
            log.exception("Bandeja: no se pudo leer el cliente %s", cid)
        finally:
            _reading.discard(cid)
    _readers.submit(work)
    return True


def mark(cid, accs):
    """Cómo está la bandeja de un cliente, resumido: si cambia, lo que hay en pantalla ya no vale. Así todos los que la tienen abierta se enteran
    a la vez, también de lo que ha contestado otra persona del equipo."""
    f, T, E = db.func, SocialTalk, AutoEvent
    talks = db.session.query(f.count(T.id), f.max(T.said_at), f.sum(f.length(T.msgs_js)), f.count(T.done_at), f.sum(db.case((T.waiting.is_(True), 1), else_=0))).filter(_of(accs)).one()
    evs = db.session.query(f.count(E.id), f.max(E.reply_at), f.max(E.dm_at), f.max(E.team_at), f.max(E.team_done), f.max(E.said_at), f.count(E.booked_at), f.sum(f.length(E.note)),
                           f.sum(E.clicks)).filter(E.campaign_id == cid).one()
    faces = db.session.query(f.count(SocialFace.id)).filter(SocialFace.ok.is_(True), db.or_(False, *(db.and_(SocialFace.platform == a.platform, SocialFace.handle == a.handle) for a in accs))).scalar()
    ag = db.session.query(AutoAgent.on, AutoAgent.busy, AutoAgent.stop_until, AutoAgent.note).filter(AutoAgent.campaign_id == cid).first()
    return hashlib.sha1(repr((tuple(talks), tuple(evs), faces, ag and tuple(ag), [(a.msgs_err or "", bool(a.msgs_at)) for a in accs])).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- qué hay en la bandeja
def _of(accs):
    """Las conversaciones de estas cuentas."""
    return db.or_(False, *(db.and_(SocialTalk.platform == a.platform, SocialTalk.handle == a.handle) for a in accs))


def case_talks(ids, again=True):
    """Lo que la IA ha pasado al equipo: {número de conversación: aviso}. Si aún no se ha leído de la red, se apunta con lo que sabe la IA."""
    evs = {(e.platform, e.handle, e.kind, (e.ext_id if e.kind == "comentario" else e.person)[:190]): e for e in AU.cases(ids).limit(200)}
    if not evs:
        return {}
    have = {(t.platform, t.handle, t.kind, t.key): t for t in SocialTalk.query.filter(SocialTalk.key.in_([k[3] for k in evs]))}
    if all(k in have for k in evs):                             # lo normal: nada que apuntar (y sin guardar no hay que volver a leerlo todo)
        return {have[k].id: e for k, e in evs.items()}
    for k, e in evs.items():
        if k in have:
            continue
        t = have[k] = SocialTalk(campaign_id=e.campaign_id, platform=e.platform, handle=e.handle, kind=e.kind, key=k[3], person=e.person, who=e.who,
                                 media=e.media, url=e.url, created_at=datetime.utcnow())
        said, at = e.dm_text if e.kind == "privado" else e.reply_text, e.dm_at if e.kind == "privado" else e.reply_at
        t.msgs = [_msg(e.ext_id, e.text, e.said_at or e.created_at, False, e.who)] + ([_msg(f"l{e.id}", said, at, True, l=1)] if said and at else [])
        settle(t)
        db.session.add(t)
    try:
        db.session.commit()
    except A.IntegrityError:                                    # otra pestaña la ha apuntado a la vez: ya está, se vuelve a mirar
        db.session.rollback()
        if not again:
            raise
        return case_talks(ids, again=False)
    return {have[k].id: e for k, e in evs.items()}


def talk_or_404(tid):
    """Una conversación de una cuenta de un cliente que puede ver quien mira: (conversación, cuenta, cliente)."""
    t = db.session.get(SocialTalk, tid) or abort(404)
    plans = {p.id: p for p in A.dist_plans_q()}
    accs = CampaignAccount.query.filter(CampaignAccount.platform == t.platform, CampaignAccount.handle == t.handle,
                                        CampaignAccount.campaign_id.in_(list(plans) or [0])).all()
    acc = next((a for a in accs if a.campaign_id == t.campaign_id), accs[0] if accs else None) or abort(404)
    return t, acc, plans[acc.campaign_id]


def _slot(t):
    return (t.platform, t.kind, t.key) if t.kind == "comentario" else (t.platform, t.kind, t.handle, t.key)


def events_for(talks):
    """Lo que la IA o el equipo han apuntado de cada conversación, de lo más nuevo a lo más antiguo: {número de conversación: apuntes}."""
    keys = {k: [t.key for t in talks if t.kind == k] for k in ("comentario", "privado")}
    if not talks:
        return {}
    E, out = AutoEvent, {}
    q = E.query.filter(db.or_(db.and_(E.kind == "comentario", E.ext_id.in_(keys["comentario"] or [""])), db.and_(E.kind == "privado", E.person.in_(keys["privado"] or [""]))))
    for e in q.order_by(E.id.desc()).limit(2000):
        out.setdefault((e.platform, e.kind, e.ext_id) if e.kind == "comentario" else (e.platform, e.kind, e.handle, e.person), []).append(e)
    return {t.id: out.get(_slot(t), [])[:40] for t in talks}


def events_of(t):
    return events_for([t])[t.id]


def can_send(t, acc, evs, now=None):
    """Cómo se le puede contestar ahora: (¿en público?, ¿por privado?, por qué no se puede de ninguna manera)."""
    now, red = now or datetime.utcnow(), official.LABELS[t.platform]
    public, why = social.account_state(acc, "comment") if t.kind == "comentario" else (False, "")
    dm, why_dm = social.account_state(acc, "message")
    since = _when(t.msgs[0]) if t.kind == "comentario" and t.msgs else t.said_at
    if dm and (not since or now - since > DM_LEFT[t.kind]):
        dm, why_dm = False, f"Ha pasado más de un día. Contéstale desde la app de {red}."      # la red ya no deja desde fuera
    if t.kind == "comentario" and any(e.dm_state == "hecho" for e in evs):       # solo se puede una vez por comentario
        dm = False
    return public, dm, "" if public or dm else (why if t.kind == "comentario" else why_dm).rstrip(".") + "."


def bubbles(t, evs):
    """La conversación para pintarla: [{text, at, mine, who, ai, dm}]."""
    ai = {AU._bare(x) for e in evs if e.agent_id for x in ((e.reply_text,) if t.kind == "comentario" else (e.dm_text,)) if x and x != e.team_text}
    out = [{"text": m["t"], "at": _when(m), "mine": bool(m["m"]), "who": m["w"] if not m["m"] and m["w"] != t.who else "", "dm": False,
            "ai": bool(m["m"]) and AU._bare(m["t"]) in ai} for m in t.msgs]
    if t.kind == "comentario":                                  # lo que además se le escribió por privado
        out += [{"text": SG.nice(e.dm_text), "at": e.dm_at, "mine": True, "who": "", "dm": True, "ai": bool(e.agent_id) and e.dm_text != e.team_text}
                for e in evs if e.dm_state == "hecho" and e.dm_at and e.dm_text]
        out.sort(key=lambda m: m["at"])
    return out


LACK = "Le faltan las instrucciones. Dáselas en «Hablar con el agente»."


def idle(t, acc, ag, evs=(), now=None):
    """Por qué la IA no ha contestado todavía a esta persona, en claro."""
    now, coment = now or datetime.utcnow(), t.kind == "comentario"
    if not ag.orders:
        return LACK
    if not ag.on:
        return "La IA está apagada. Al encenderla, contestará a lo nuevo."
    if acc.id in AU.off_ids(ag):
        return "La IA no contesta en esta cuenta. Se cambia en «Hablar con el agente»."
    if not (ag.comments if coment else ag.dms):
        return f"La IA no contesta {'comentarios' if coment else 'mensajes privados'}. Se cambia en «Hablar con el agente»."
    if evs:
        return "La IA ha decidido no contestar a esto."
    if t.said_at and ag.on_at and t.said_at < ag.on_at:
        return "Escribió antes de encender la IA, que solo contesta a lo nuevo."
    if t.said_at and now - t.said_at > AU.STALE:
        return "Ha pasado más de un día y la IA ya no lo contesta."
    return "La IA está en pausa y ahora no contesta." if SG.state(ag, now)[0] != "ok" else "La IA lo mira en un rato."


def _row(t, acc, evs, ag, case=None, now=None):
    """Una conversación en la pantalla: lo último que ha escrito la persona y lo que se le ha contestado, o por qué no."""
    said_all = bubbles(t, evs)
    said = next((m for m in reversed(said_all) if not m["mine"] and not m["who"]), said_all[0])
    answers = [m for m in said_all if m["mine"] and m["at"] >= said["at"]]
    turn = ag.on and any({"pensar", "espera"} & {e.reply_state, e.dm_state} for e in evs)
    ev, note = evs[0] if evs else None, ""
    if ev and ev.note and not case and not answers:
        if "error" in (ev.reply_state, ev.dm_state):
            note = "No salió. " + ev.note
        elif ev.agent_id and not ev.team_at and "saltado" in (ev.reply_state, ev.dm_state):
            note = "La IA no contesta a esto. " + ev.note
    public, dm, why = can_send(t, acc, evs, now)
    return {"t": t, "acc": AU.shown(acc), "said": said, "answers": answers, "log": said_all, "more": len(said_all) - (0 if case else len(answers)) > 1, "case": case, "turn": turn,
            "hot": any(e.hot for e in evs), "note": note or why or idle(t, acc, ag, evs, now), "open": bool(case) or t.waiting and not turn, "public": public, "dm": dm, "why": why}


def _status(ag, waiting, cid):
    """La tarjeta de arriba: si la IA contesta, por qué no, y a cuánta gente ha contestado y ha llevado a la web."""
    now, st = datetime.utcnow(), SG.state(ag)
    rest, lack = bool(ag.on and ag.stop_until and ag.stop_until > now), "" if ag.busy or ag.on and ag.orders else SG.missing(ag)
    accs = AU.accounts(ag)
    where = " y ".join(official.LABELS[n] for n in AU.NETS if any(a.platform == n for a in accs)) + f" · {len(accs)} " + ("cuenta" if len(accs) == 1 else "cuentas")
    works = ag.on and not rest and st[0] == "ok"
    return {"on": ag.on and not rest, "act": "seguir" if rest else "parar" if ag.on else "encender", "can": ag.on or not ag.busy and not lack, "n": len(accs),
            "title": "La IA está contestando" if works else "La IA está leyendo su web" if ag.busy and not ag.on else "La IA está en pausa" if ag.on else "La IA está apagada",
            "sub": where if works else "Cuando termine, la podrás encender." if ag.busy and not ag.on else st[1] + "." if rest else social_ia.blocked() or lack or "Nadie está contestando estos mensajes.",
            "reach": AU.reach([cid]) if ag.on else None, "waiting": waiting, "soon": bool(ag.busy)}


@app.route("/admin/respuestas")
@admin_required
@test_panel_only
def admin_autos():
    """Mensajes: si la IA contesta, quién necesita a una persona y, de cada uno, lo que escribe y lo que se le ha contestado."""
    plans, now, arg = A.dist_plans_q().order_by(Campaign.artist).all(), datetime.utcnow(), request.args
    SG.ensure()
    ids = [p.id for p in plans]
    kept = session.pop("msg_borrador", None) if session.get("msg_borrador") else None        # lo que no llegó a salir
    t = db.session.get(SocialTalk, arg.get("hilo", type=int) or 0)
    cli = arg.get("cliente", type=int) or (t.campaign_id if t else None)
    if cli not in ids:                                          # sin elegir: el primero con cuentas de las que leer
        cli = next((i for i in ids if client_ready(i)), ids[0] if ids else None)
    camp = next((p for p in plans if p.id == cli), None)
    if not camp:
        return render_template("admin/bandeja.html", plans=plans, camp=None, cli=None)
    accs, ready, cases = {(a.platform, a.handle): a for a in AU.client_accounts(cli)}, client_ready(cli), case_talks(ids)
    seal = mark(cli, ready)                                     # antes de mirar nada: lo que cambie mientras se pinta también se verá
    nets = [n for n in AU.NETS if any(p == n for p, _h in accs)]
    net = arg.get("red") if arg.get("red") in nets else ""
    here = [a for a in accs.values() if not net or a.platform == net]
    t = t if t and (t.platform, t.handle) in accs and net in ("", t.platform) else None
    view = arg.get("ver") if arg.get("ver") in dict(KINDS) else t.kind + "s" if t else KINDS[0][0]
    first_time = bool(ready) and (not any(a.msgs_at for a in ready) or cli in _reading and not SocialTalk.query.filter(_of(ready)).first())
    page = min(max(arg.get("mas", type=int) or 0, 0), MORE // FIRST - 1)
    ag = AutoAgent.query.filter_by(campaign_id=cli).one()
    SG.unstick(ag)
    held = {x.id: x for x in SocialTalk.query.filter(_of(accs.values()), SocialTalk.id.in_(list(cases) or [0]))}         # a quién no ha sabido contestar la IA
    panes = []
    for key, name in KINDS:
        mine = sorted((x for x in held.values() if x.kind == key[:-1]), key=lambda x: cases[x.id].said_at or now)       # quien más lleva esperando, primero
        q = SocialTalk.query.filter(_of(here), SocialTalk.kind == key[:-1], SocialTalk.id.notin_(list(held) or [0]))
        rows = q.order_by(SocialTalk.said_at.desc(), SocialTalk.id.desc()).limit(FIRST * (page + 1) + 1).all()
        more, rows = len(rows) > FIRST * (page + 1) and page < MORE // FIRST - 1, rows[:FIRST * (page + 1)]
        if t and t.kind == key[:-1] and t.id not in held and t not in rows:
            rows.insert(0, t)                                   # la que se pide siempre está
        asks = [x for x in mine if not net or x.platform == net]
        evs = events_for(asks + rows)
        pics = SF.of(asks + rows)
        paint = lambda x: {**_row(x, accs[x.platform, x.handle], evs[x.id], ag, cases.get(x.id), now), "pic": pics.get(x.id)}
        panes.append({"key": key, "name": name, "red": len(mine), "asks": [paint(x) for x in asks], "rows": [paint(x) for x in rows], "more": more})

    def go(**k):
        now_ = {"cliente": cli, "red": net, "ver": view if view != KINDS[0][0] else None, "mas": page}
        return url_for("admin_autos", **{a: b for a, b in {**now_, **k}.items() if b})
    return render_template(
        "admin/bandeja.html", seal=seal, plans=plans, camp=camp, cli=cli, go=go, ready=ready, nets=nets, net=net, view=view, page=page, panes=panes, kept=kept, here=t.id if t else 0,
        s=_status(ag, None if first_time else SocialTalk.query.filter(_of(accs.values()), SocialTalk.waiting.is_(True)).count(), cli), ag=ag,
        by_client={i: sum(e.campaign_id == i for e in cases.values()) for i in ids},      # en rojo, solo a quien la IA no ha sabido contestar
        first_time=first_time,
        bad=list(dict.fromkeys(x for x in [ag.note, *AU.pauses(ag, now)] if x)) + [f"{AU.shown(a)}: no se han podido leer {a.msgs_err}" for a in here if a.msgs_err] + [
            f"{AU.shown(a)}: {social.account_state(a, 'comment')[1].lower()}." for a in here if a not in ready])


@app.route("/admin/respuestas/leer", methods=["POST"])
@admin_required
@test_panel_only
def admin_inbox_read():
    """Con la página abierta: pone a leer lo nuevo de las cuentas del cliente y contesta al momento cómo está la bandeja. No manda nada."""
    camp = social.plan_or_404(request.form.get("cliente", type=int))
    accs, n = client_ready(camp.id), 0
    if app.testing or os.environ.get("PYTEST_CURRENT_TEST"):     # en las pruebas, sin esperas: lee aquí mismo
        n, busy = sync(accs, OPEN), False
    else:
        busy = read_behind(camp.id, accs)
    return jsonify(ok=True, n=n, leyendo=busy, v=mark(camp.id, client_ready(camp.id)))


@app.route("/admin/respuestas/foto/<int:fid>")
@admin_required
@test_panel_only
def admin_inbox_photo(fid):
    """La foto de quien ha escrito en la cuenta de un cliente que puede ver quien mira."""
    f = db.session.get(SocialFace, fid) or abort(404)
    if not f.ok or not CampaignAccount.query.filter(CampaignAccount.platform == f.platform, CampaignAccount.handle == f.handle,
                                                    CampaignAccount.campaign_id.in_([p.id for p in A.dist_plans_q()] or [0])).first():
        abort(404)
    return A.image_response((f.data, "image/jpeg"))


# ---------------------------------------------------------------- contestar
def back_to(t, camp):
    """A la misma conversación, con los mismos filtros."""
    keep = {k: request.form.get(k) for k in ("red", "mas") if (request.form.get(k) or "").isalnum()}
    return redirect(url_for("admin_autos", cliente=camp.id, hilo=t.id, ver=t.kind + "s", **keep))


def again(tid, text, dm, why, back):
    """No ha salido: se vuelve con lo escrito en su sitio y el motivo al lado."""
    session["msg_borrador"] = [tid, text, dm, why]
    return back


def attended(t, evs, now, text=""):
    """El equipo se ocupa de esta persona: la IA ya no le escribe y su aviso se cierra. Devuelve los avisos que ha cerrado."""
    closed = []
    for e in evs:
        if {"pensar", "espera"} & {e.reply_state, e.dm_state}:
            AU._drop(e, "Lo ha llevado el equipo.")
        if e.team_at and not e.team_done:
            e.team_done, e.team_text = now, text or e.team_text
            closed.append(e)
    A._ttl.pop("auto_alerts", None)
    return closed


def written(t, camp, evs, now):
    """El apunte de lo último que ha dicho esa persona. Con él, la IA sabe que ya se ocupa el equipo."""
    theirs = next((m for m in reversed(t.msgs) if not m["m"]), None)
    ext = t.key if t.kind == "comentario" else theirs["i"] if theirs else f"t{t.id}"
    ev = next((e for e in evs if e.ext_id == ext), None)
    if not ev:
        ev = AutoEvent(campaign_id=camp.id, platform=t.platform, handle=t.handle, kind=t.kind, ext_id=ext, media=t.media or "", url=t.url or "", code=AU._code(),
                       person=t.person or "?" + t.key[:119], who=t.who or "", text=(theirs["t"] if theirs else "")[:300], said_at=t.said_at, created_at=now)
        db.session.add(ev)
    return ev


def send_now(platform, handle, text, dm, comment_id="", person=""):
    """Manda ahora mismo un texto del equipo a una persona: (¿ha salido?, qué decir, número que le da la red)."""
    stop = AU.paused(platform, handle) or AU.paused(platform, handle, "privados" if dm else "comentarios")
    if stop:
        return False, f"La cuenta está parada hasta {SG.when_es(stop)}: la red pidió ir más despacio.", ""
    tok = A.api_token_for(platform, handle)
    try:
        if not tok:
            return False, "Hay que volver a conectar la cuenta.", ""
        access = A.api_access(tok)
        mid = (social_api.message(platform, access, text, *((comment_id,) if comment_id else ("", person))) if dm
               else social_api.reply(platform, access, comment_id, text))
        return True, "Privado enviado." if dm else "Contestado en público.", mid or ""
    except Exception as e:  # noqa: BLE001
        kind = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
        if kind in ("spam", "ritmo"):
            AU.pause(platform, handle, AU.PAUSE[kind], "" if kind == "spam" else "privados" if dm else "comentarios")
        log.warning("Contestar desde el panel en %s @%s: %s", platform, handle, social.nice_error(e)[:200])
        return False, ("La red ha tardado demasiado: mira si ha llegado antes de repetirlo." if isinstance(e, requests.Timeout) else "No se ha mandado. " + social.nice_error(e)), ""


@app.route("/admin/respuestas/<int:tid>/contestar", methods=["POST"])
@admin_required
@test_panel_only
def admin_inbox_send(tid):
    """Manda lo que ha escrito el equipo a una sola persona: en público o por privado."""
    t, acc, camp = talk_or_404(tid)
    now, back, evs = datetime.utcnow(), back_to(t, camp), events_of(t)
    dm = t.kind == "privado" or request.form.get("act") == "privado"
    text = (request.form.get("texto") or "").strip()
    text = text[:880] if dm else " ".join(text.split())[:290]
    public, private, why = can_send(t, acc, evs, now)
    last = t.msgs[-1] if t.msgs else None
    if not text:
        why = "Escribe el texto antes de mandarlo."
    elif not (private if dm else public):
        why = why or ("Ya se le escribió por privado, o ha pasado demasiado tiempo." if dm else "Esta cuenta no puede contestar en público.")
    elif last and last["m"] and last["t"] == text and now - _when(last) < timedelta(minutes=2):
        why = "Eso ya se le ha mandado."
    else:                                                       # se apunta antes de mandar: dos clics seguidos no mandan dos veces
        free = SocialTalk.query.filter(SocialTalk.id == t.id, db.or_(SocialTalk.busy_at.is_(None), SocialTalk.busy_at < now - BUSY)).update(
            {"busy_at": now}, synchronize_session=False)
        why = "" if free else "Ya se está mandando."
    if why:
        db.session.rollback()
        return again(t.id, text, dm, why, back)
    closed = attended(t, evs, now, text)
    ev = written(t, camp, evs, now)
    whose, note = ev.agent_id, ev.note
    if "hecho" not in (ev.reply_state, ev.dm_state):
        ev.agent_id = None                                      # la IA no llegó a escribirle: la respuesta es del equipo
    ev.team_text = text
    try:
        db.session.commit()
    except A.IntegrityError:                                    # lo acaba de apuntar la IA
        db.session.rollback()
        SocialTalk.query.filter_by(id=tid).update({"busy_at": None})
        db.session.commit()
        return again(tid, text, dm, "La IA le estaba contestando a la vez. Mira la conversación antes de mandarlo.", back)
    ok, msg, mid = send_now(t.platform, t.handle, text, dm, t.key if t.kind == "comentario" else "", t.person)
    t.busy_at = None
    at = datetime.utcnow()
    if dm and ev.dm_state != "hecho":
        ev.dm_state, ev.dm_text, ev.dm_at = "hecho" if ok else "error", text, at
    elif not dm and ev.reply_state != "hecho":
        ev.reply_state, ev.reply_text, ev.reply_at = "hecho" if ok else "error", text, at
    if ok:
        if dm and t.kind == "comentario":
            t.done_at = at
        else:
            t.msgs = (t.msgs + [_msg(mid or f"l{t.id}-{at:%H%M%S}", text, at, True, l=1)])[-ROOM:]
        settle(t)
    elif closed:                                                # no ha salido: sigue en «Te necesitan», que es donde se le puede contestar
        for e in closed:
            e.team_done = None
        ev.agent_id, ev.note = whose, note
    else:
        ev.note = msg[:300]
    audit("respuesta_a_mano", f"{camp.artist} · {t.platform} @{t.handle} · {'privado' if dm else 'público'}: {'hecho' if ok else 'fallo'}")
    db.session.commit()
    return back if ok else again(t.id, text, dm, msg, back)     # si ha salido, ya se ve en la conversación


@app.route("/admin/respuestas/<int:tid>/listo", methods=["POST"])
@admin_required
@test_panel_only
def admin_inbox_done(tid):
    """«Ya está»: deja de salir como pendiente sin mandar nada."""
    t, _acc, camp = talk_or_404(tid)
    now, back, evs = datetime.utcnow(), back_to(t, camp), events_of(t)
    t.done_at = now
    attended(t, evs, now)
    ev = written(t, camp, evs, now)
    if not (ev.reply_state or ev.dm_state):                      # la IA tampoco le escribe
        ev.reply_state, ev.note = "saltado", "Lo ha llevado el equipo."
    settle(t)
    try:
        db.session.commit()
    except A.IntegrityError:                                    # la IA lo acaba de apuntar: en la próxima vuelta verá que ya está
        db.session.rollback()
        SocialTalk.query.filter_by(id=tid).update({"done_at": now, "waiting": False})
        db.session.commit()
    return back


@app.route("/admin/respuestas/<int:tid>/borrador", methods=["POST"])
@admin_required
@test_panel_only
def admin_inbox_draft(tid):
    """«Contestar»: un borrador de la IA para que el equipo lo lea y lo mande. No sale nada."""
    t, _acc, camp = talk_or_404(tid)
    dm, hint = t.kind == "privado" or request.form.get("act") == "privado", (request.form.get("texto") or "").strip()[:900]
    why = social_ia.blocked() or ("" if A._traffic_allowed(f"borrador:{current_user.id}", 150) else "Has pedido muchos seguidos. Espera un poco.")
    if why:
        return jsonify(ok=False, error=why)
    SG.ensure()
    ag = AutoAgent.query.filter_by(campaign_id=camp.id).one()
    if not ag.orders:
        return jsonify(ok=False, error=LACK)
    name, urls = AU._name(t), [x["u"] for x in ag.links]
    ask = dict(kind="privado" if dm else "comentario", platform=t.platform, handle=t.handle, client=camp.artist, know=AU.know(ag), hint=hint, private=t.kind == "privado",
               talk=[{"mine": m["m"], "text": m["t"].replace(name, "{nombre}") if name else m["t"]} for m in t.msgs[-12:]],
               caption=max(t.caption or "", AU.caption_of(t.platform, t.media, t.url) or "", key=len) if t.kind == "comentario" else "")
    db.session.commit()                                         # la base de datos queda libre mientras escribe
    try:
        got = social_ia.draft(**ask)
    except social_ia.IAError as e:
        db.session.rollback()
        return jsonify(ok=False, error=str(e))
    text = AU.re.sub(r"\{enlace(\d*)\}", lambda m: urls[int(m[1] or 1) - 1] if dm and 1 <= int(m[1] or 1) <= len(urls) else "", got["text"])
    return jsonify(ok=bool(text), text=AU.fill(text, t), note=got["why"], error="" if text else got["why"] or "La IA no sabe qué contestar a esto. Díselo en «Hablar con el agente».")


@app.route("/admin/respuestas/<int:tid>/probar", methods=["POST"])
@admin_required
@test_panel_only
def admin_inbox_try(tid):
    """«Probar» en un mensaje de verdad: lo que contestaría la IA a lo último que ha escrito esa persona. No se manda ni se guarda nada."""
    t, _acc, camp = talk_or_404(tid)
    SG.ensure()
    ag, msgs, name = AutoAgent.query.filter_by(campaign_id=camp.id).one(), t.msgs, AU._name(t)
    i = next((i for i in range(len(msgs) - 1, -1, -1) if not msgs[i]["m"] and msgs[i]["w"] in ("", t.who)), 0)        # lo mismo que enseña la fila
    hide = lambda s: s.replace(name, "{nombre}") if name else s                                                       # la IA no ve cómo se llama nadie
    text = hide(msgs[i]["t"])[:900] if msgs else ""
    if not text:
        return jsonify(ok=False, error="No es texto. La IA no lee fotos ni audios.")
    return SG.try_out(ag, t.kind, text, lambda: SG.rehearse(
        ag, text, t.kind, [{"mine": m["m"], "text": hide(m["t"])} for m in msgs[max(0, i - 12):i]], at=(t.platform, t.handle), name=lambda s: AU.fill(s, t),
        last=AU.last_said(t.platform, t.handle), caption=max(t.caption or "", AU.caption_of(t.platform, t.media, t.url) or "", key=len) if t.kind == "comentario" else "",
        told=AU._told(SimpleNamespace(platform=t.platform, handle=t.handle, person=t.key), datetime.utcnow())), real=True)

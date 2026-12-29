"""Las fotos de perfil de quien escribe, para «Mensajes» (29 dic, Mustapha: «quiero que pongas las fotos de perfil»).

- Salen de las APIs oficiales, gratis: de quien ha escrito por privado, de quien comenta en Facebook si la red dice quién es, y de quien
  comenta en Instagram con una cuenta profesional. De las cuentas personales que solo comentan, Instagram no la da: se queda su letra.
- Los enlaces de las redes caducan: se guarda una copia de 96 px por persona y cuenta (SocialFace en app.py), y se borra con sus mensajes.
- Se piden después de leer los mensajes (social_inbox.sync), unas pocas por vuelta. Si la red se queja, se dejan de pedir un rato, y solo eso:
  ni se para la lectura ni se para la IA.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import requests

import app as A
import social
import social_api
import social_auto as AU
from app import SocialFace, SocialTalk, db, log

GO = 30                                                                      # fotos que se piden de cada cuenta en una vuelta
DAY = timedelta(days=1)


def key(person, who=""):
    """Con qué se reconoce a una persona en una cuenta: su número o, si la red no lo da, su nombre."""
    return ("" if (person or "").startswith("?") else person or who or "")[:120]


def wait(ok, dm):
    """Lo que se tarda en volver a mirar la de una persona. A quien ha escrito por privado, cada día: la red sí la puede dar."""
    return DAY * (30 if ok else 1 if dm else 14)


def wanted(acc, now):
    """De quién falta mirar la foto, lo más reciente primero: [(persona, nombre, ¿ha escrito por privado?)]."""
    have = {f.person: f for f in SocialFace.query.filter_by(platform=acc.platform, handle=acc.handle)}
    seen = {}
    for person, who, kind in db.session.query(SocialTalk.person, SocialTalk.who, SocialTalk.kind).filter_by(
            platform=acc.platform, handle=acc.handle).order_by(SocialTalk.said_at.desc()).limit(500):
        k = key(person, who)
        if k:
            name, dm = seen.get(k, ("", False))
            seen[k] = (name or who or "", dm or kind == "privado")
    due = lambda f, dm: f is None or not now < f.next_at <= now + wait(f.ok, dm)      # le toca, o ha escrito por privado después de mirarla
    return [(k, who, dm) for k, (who, dm) in seen.items() if due(have.get(k), dm)][:GO]


def _look(job):
    """La foto de una persona, hablando solo con la red: (qué ha pasado, foto, por qué)."""
    platform, access, person, who, dm = job
    try:
        url = social_api.face(platform, access, person, who, dm)
        got = A.fetch_image(url) if url else None
        small = A.shrink_image(got[0], (96, 96)) if got else None
        return ("ok", small, "") if small else ("fallo" if url else "no", None, "")
    except requests.RequestException as e:
        return "fallo", None, type(e).__name__
    except Exception as e:  # noqa: BLE001 — sin foto no pasa nada: se queda la letra
        what = social_api.trouble(e)
        return what if what in AU.PAUSE else "no", None, social.nice_error(e)[:160]


def fill(accs, now=None):
    """Pide las fotos que faltan de estas cuentas: [(cuenta, permiso)]. Devuelve cuántas han cambiado."""
    now, jobs, n = now or datetime.utcnow(), [], 0
    for acc, access in accs:
        if not AU.paused(acc.platform, acc.handle, now=now) and not AU.paused(acc.platform, acc.handle, "fotos", now):
            jobs += [(acc, (acc.platform, access, *w)) for w in wanted(acc, now)]
    if not jobs:
        return 0
    db.session.commit()                                                      # nada de tener la base de datos cogida mientras contesta la red
    with ThreadPoolExecutor(min(8, len(jobs))) as pool:
        got = list(pool.map(_look, [j for _acc, j in jobs]))
    for acc in dict.fromkeys(a for a, _j in jobs):
        mine = [(j, r) for (a, j), r in zip(jobs, got) if a is acc]
        have = {f.person: f for f in SocialFace.query.filter(SocialFace.platform == acc.platform, SocialFace.handle == acc.handle,
                                                             SocialFace.person.in_([j[2] for j, _r in mine]))}
        what = Counter(r[0] for _j, r in mine)
        stop = next((w for w in ("spam", "ritmo") if what[w]), "permiso" if what["permiso"] == len(mine) else "")
        if stop:
            AU.pause(acc.platform, acc.handle, AU.PAUSE[stop], "fotos", now)
        for (_p, _a, person, _who, dm), (state, small, _why) in mine:
            if state in ("spam", "ritmo") or stop == "permiso":              # no es cosa de esa persona: se le vuelve a mirar luego
                continue
            f = have.get(person)
            if f is None:
                f = SocialFace(platform=acc.platform, handle=acc.handle, person=person, ok=False)
                db.session.add(f)
            f.next_at = now + (wait(state == "ok", dm) if state in ("ok", "no") else DAY)
            if state == "ok" or state == "no" and f.ok:                      # tiene foto, o la ha quitado
                f.data, f.ok, n = small, state == "ok", n + 1
        try:
            db.session.commit()
        except A.IntegrityError:                                             # las ha guardado el otro servidor a la vez
            db.session.rollback()
        log.info("Fotos de quien escribe en %s @%s: %s%s", acc.platform, acc.handle, dict(what),
                 next((" · " + r[2] for _j, r in mine if r[2]), ""))
    return n


def of(talks):
    """Las fotos que hay de quien escribe en estas conversaciones: {número de conversación: (foto, versión)}."""
    keys = {key(t.person, t.who) for t in talks} - {""}
    if not keys:
        return {}
    have = {(f.platform, f.handle, f.person): (f.id, int(f.next_at.timestamp()))
            for f in SocialFace.query.filter(SocialFace.ok.is_(True), SocialFace.person.in_(keys))}
    return {t.id: have[k] for t in talks if (k := (t.platform, t.handle, key(t.person, t.who))) in have}


def forget():
    """Fuera las fotos de quien ya no tiene mensajes guardados."""
    talk = db.session.query(SocialTalk.id).filter(SocialTalk.platform == SocialFace.platform, SocialTalk.handle == SocialFace.handle,
                                                  db.or_(SocialTalk.person == SocialFace.person, SocialTalk.who == SocialFace.person))
    return SocialFace.query.filter(~talk.exists()).delete(synchronize_session=False)

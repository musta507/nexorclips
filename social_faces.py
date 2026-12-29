"""Las fotos de perfil de quien escribe, para «Mensajes» (29 dic, Mustapha: «quiero que pongas las fotos de perfil»).

- Quien comenta en Instagram: con yt-dlp (29 dic, Mustapha: «con yt-dlp mejor»), gratis y sin ninguna cuenta. Se abre el vídeo público una vez
  y trae las fotos de todos los que se ven comentando. No es la vía oficial: si Instagram corta el paso al servidor, se deja 6 horas.
- El resto, y quien no salga ahí, por las APIs oficiales: quien ha escrito por privado, quien comenta en Facebook si la red dice quién es, y
  las cuentas profesionales de Instagram. De quien no se consigue, se queda su letra.
- Los enlaces de las redes caducan: se guarda una copia de 96 px por persona y cuenta (SocialFace en app.py), y se borra con sus mensajes.
- Se piden después de leer los mensajes (social_inbox.sync), unas pocas por vuelta. Si la red se queja, se dejan de pedir un rato, y solo eso:
  ni se para la lectura ni se para la IA.
"""
import time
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
VIDS = 8                                                                     # vídeos de Instagram que se abren de cada cuenta en una vuelta
ROOM = 20                                                                    # segundos que se dedican a abrirlos; el resto, en la siguiente
DAY = timedelta(days=1)


def key(person, who=""):
    """Con qué se reconoce a una persona en una cuenta: su número o, si la red no lo da, su nombre."""
    return ("" if (person or "").startswith("?") else person or who or "")[:120]


def wait(ok, dm, url=""):
    """Lo que se tarda en volver a mirar la de una persona. A quien ha escrito por privado, cada día: la red sí la puede dar."""
    return DAY * (30 if ok else 1 if dm else 3 if url else 14)


def wanted(acc, now):
    """De quién falta mirar la foto, lo más reciente primero: [(persona, nombre, ¿ha escrito por privado?, vídeo de Instagram donde comenta)]."""
    have = {f.person: f for f in SocialFace.query.filter_by(platform=acc.platform, handle=acc.handle)}
    seen = {}
    for person, who, kind, url in db.session.query(SocialTalk.person, SocialTalk.who, SocialTalk.kind, SocialTalk.url).filter_by(
            platform=acc.platform, handle=acc.handle).order_by(SocialTalk.said_at.desc()).limit(500):
        k = key(person, who)
        if k:
            name, dm, vid = seen.get(k, ("", False, ""))
            seen[k] = (name or who or "", dm or kind == "privado", vid or (url or "" if kind == "comentario" and acc.platform == "instagram" else ""))
    due = lambda f, dm, vid: f is None or not now < f.next_at <= now + wait(f.ok, dm, vid)      # le toca, o ahora se puede mirar antes
    return [(k, who, dm, vid) for k, (who, dm, vid) in seen.items() if due(have.get(k), dm, vid)][:GO]


def _open(url, end):
    """Las fotos de quien comenta en un vídeo: {nombre: enlace}; un texto si no se ha podido, o None si ya no quedaba tiempo."""
    if time.monotonic() > end:
        return None
    try:
        return A.viewcounter.ytdlp_commenters(url)
    except Exception as e:  # noqa: BLE001 — sin foto no pasa nada: se queda la letra
        return f"{type(e).__name__}: {e}"[:200]


def _videos(urls, now):
    """Abre con yt-dlp los vídeos de Instagram donde comentan, unos pocos a la vez: {vídeo: lo que dice _open}."""
    end = time.monotonic() + ROOM
    with ThreadPoolExecutor(min(4, len(urls))) as pool:
        got = dict(zip(urls, pool.map(lambda u: _open(u, end), urls)))
    bad = [v for v in got.values() if isinstance(v, str)]
    if len(bad) > 1 and not any(isinstance(v, dict) for v in got.values()):          # ni uno: es al servidor a quien no deja
        AU.pause("instagram", "", 6, "ytdlp", now)
    log.info("Fotos de quien comenta en Instagram, con yt-dlp: %s de %s vídeos%s", sum(isinstance(v, dict) for v in got.values()), len(got),
             " · " + bad[0] if bad else "")
    return got


def _look(job):
    """La foto de una persona, hablando solo con la red: (qué ha pasado, foto, por qué). link: la que ha traído yt-dlp, o None si no se sabe."""
    platform, access, person, who, dm, link = job
    try:
        url = social_api.face(platform, access, person, who, dm) if link is None else link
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
    now, todo, vids, n = now or datetime.utcnow(), [], {}, 0
    free = not AU.paused("instagram", "", "ytdlp", now) and A.viewcounter.ytdlp_available()
    for acc, access in accs:
        if not AU.paused(acc.platform, acc.handle, now=now) and not AU.paused(acc.platform, acc.handle, "fotos", now):
            mine = wanted(acc, now)
            todo += [(acc, access, w) for w in mine]
            if free:
                vids.update(dict.fromkeys(list(dict.fromkeys(w[3] for w in mine if w[3]))[:VIDS]))
    if not todo:
        return 0
    db.session.commit()                                                      # nada de tener la base de datos cogida mientras contesta la red
    if vids:
        vids = _videos(list(vids), now)
        db.session.commit()
    jobs, urls = [], []
    for acc, access, (person, who, dm, url) in todo:
        seen = vids.get(url)
        if free and url and not dm and seen is None:                         # su vídeo no se ha abierto en esta vuelta: en la siguiente
            continue
        jobs.append((acc, (acc.platform, access, person, who, dm, seen.get(who.lower()) if isinstance(seen, dict) else None)))
        urls.append(url)
    if not jobs:
        return 0
    with ThreadPoolExecutor(min(8, len(jobs))) as pool:
        got = list(pool.map(_look, [j for _acc, j in jobs]))
    # que la vía oficial no la dé no quiere decir que no tenga: solo lo dice el vídeo
    got = [("fallo" if not isinstance(vids.get(u), dict) else "sin", *r[1:]) if r[0] == "no" and u and j[5] is None else r
           for (_acc, j), u, r in zip(jobs, urls, got)]
    where = {(acc.id, j[2]): u for (acc, j), u in zip(jobs, urls)}
    for acc in dict.fromkeys(a for a, _j in jobs):
        mine = [(j, r) for (a, j), r in zip(jobs, got) if a is acc]
        have = {f.person: f for f in SocialFace.query.filter(SocialFace.platform == acc.platform, SocialFace.handle == acc.handle,
                                                             SocialFace.person.in_([j[2] for j, _r in mine]))}
        what = Counter(r[0] for _j, r in mine)
        stop = next((w for w in ("spam", "ritmo") if what[w]), "permiso" if what["permiso"] == len(mine) else "")
        if stop:
            AU.pause(acc.platform, acc.handle, AU.PAUSE[stop], "fotos", now)
        for (_p, _a, person, _who, dm, _link), (state, small, _why) in mine:
            if state in ("spam", "ritmo") or stop == "permiso":              # no es cosa de esa persona: se le vuelve a mirar luego
                continue
            f = have.get(person)
            if f is None:
                f = SocialFace(platform=acc.platform, handle=acc.handle, person=person, ok=False)
                db.session.add(f)
            f.next_at = now + (wait(state == "ok", dm, where[acc.id, person]) if state in ("ok", "no", "sin") else DAY)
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

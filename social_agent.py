"""El agente de cada cliente por la parte que se ve (28 dic, Mustapha: «la idea es que sea un agente que trabaje solo, totalmente solo, que
requiera hablarle si es necesario cambiar una cosa»): cómo aprende, el examen antes de encenderlo, la conversación con el equipo y la pantalla.
El motor que contesta está en social_auto.py y lo que se le pide a la IA, en social_ia.py.

- Se crea solo (wake; 29 dic, Mustapha: «que esté creado automáticamente para cada cliente»): cada cliente tiene el suyo, apagado. Aprende y se
  examina una vez, sin que nadie lo pida, en cuanto hay una cuenta donde contestar. Antes no: cuesta dinero y no serviría de nada.
- Aprende (learn): lee la web del cliente, sus perfiles y los textos de sus vídeos. No hay formulario que rellenar.
- Examen (exam): enseña qué habría contestado a comentarios de verdad. No manda nada. Sin pasarlo una vez no se puede encender.
- Se le habla (say): la IA entiende la orden, pero los cambios los aplica apply(), con sus límites. El último se puede deshacer.
"""
import json
import re
import time
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

import app as A
import official
import social
import social_api
import social_auto as AU
import social_ia
from app import (AgentMsg, AutoAgent, AutoEvent, Campaign, CampaignAccount, admin_required, app, audit, db, get_setting, log, test_panel_only)

PAGES, WEB_SECONDS = 7, 45                                    # páginas de su web que lee y lo que puede tardar
VIDEOS = 60                                                   # textos de vídeos que lee
MAX_FACTS, MAX_ORDERS, MAX_LINKS = 80, 40, 6
EXAM_REAL = 10
EXAM_MADE = ("¿Cuánto cuesta?", "¿Esto lo contesta un robot?", "Me habéis cobrado dos veces y nadie me contesta")     # lo difícil, por si nadie lo ha preguntado
BUSY_MAX = timedelta(minutes=10)
TRIES, RETRY, QUIET = 3, timedelta(minutes=15), timedelta(minutes=5)      # veces que lo intenta solo, espera tras un fallo y rato sin hablarle antes de examinarse
ASK_MANY = "Has hablado mucho rato seguido con él. Espera un poco."
KEEP = ("knows_js", "asks_js", "orders_js", "links_js", "tone", "off", "comments", "dms", "robot", "every_min", "max_day", "hour_from", "hour_to", "on", "stop_until")
DAYS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


# ---------------------------------------------------------------- leer su web
class _Page(HTMLParser):
    """El texto que se ve en una página y sus enlaces."""
    SKIP = {"script", "style", "noscript", "svg", "template", "select"}
    INLINE = {"a", "b", "strong", "em", "i", "span", "small", "sup", "sub", "u", "mark", "font", "abbr", "time"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.links, self.skip, self.a = [], [], 0, None

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        elif tag not in self.INLINE:
            self.out.append("\n")
        if tag == "a" and at.get("href"):
            self.a = [at["href"], ""]
        elif tag == "iframe" and at.get("src"):
            self.links.append((at["src"], "calendario o ventana dentro de la página"))
        elif tag == "meta" and (at.get("name") or at.get("property") or "").lower() in ("description", "og:description", "og:title"):
            self.out.append("\n" + (at.get("content") or "") + "\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag not in self.INLINE:
            self.out.append("\n")
        if tag == "a" and self.a:
            self.links.append((self.a[0], " ".join(self.a[1].split())))
            self.a = None

    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(data)
        if self.a:
            self.a[1] += data

    def text(self):
        rows = [" ".join(x.split()) for x in "".join(self.out).split("\n")]
        return "\n".join(dict.fromkeys(x for x in rows if x))          # sin repetir menús ni pies


def _get(url):
    """Una página de internet: (dirección final, html). Nunca de la red interna, tampoco si redirige allí."""
    for _ in range(5):
        if not A.public_host(url):
            break
        with requests.get(url, timeout=(5, 10), allow_redirects=False, stream=True,
                          headers={"User-Agent": "Mozilla/5.0 (compatible; agente)", "Accept": "text/html", "Accept-Language": "es,en;q=0.7"}) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                continue
            if r.status_code != 200 or "html" not in (r.headers.get("Content-Type") or "").lower():
                break
            raw = r.raw.read(1_500_000, decode_content=True)
        try:
            return url, raw.decode("utf-8")
        except UnicodeDecodeError:
            return url, raw.decode("latin-1")
    return url, ""


_GOOD = re.compile(r"preci|tarif|servic|pregunt|faq|duda|contact|reserv|cita|consult|sobre|nosotr|quien|plan|curso|producto|tratam|horari|about|pric|service|book", re.I)
_BAD = re.compile(r"privaci|cookie|legal|terminos|condiciones-de-uso|login|acceso|cuenta|carrito|cart|checkout|/tag/|/category/|/author/|/page/\d|wp-|feed|"
                  r"\.(?:pdf|jpe?g|png|webp|gif|svg|mp4|zip|docx?|xlsx?)$", re.I)


def read_web(url):
    """Lee la portada y las páginas que más ayudan a contestar: ([(dirección, texto)], [(enlace, lo que pone)])."""
    start, pages, links, todo, seen = time.time(), [], {}, [url], set()
    host = lambda u: (urlparse(u).hostname or "").removeprefix("www.")
    while todo and len(pages) < PAGES and time.time() - start < WEB_SECONDS:
        u = todo.pop(0)
        if u in seen:
            continue
        seen.add(u)
        try:
            real, html = _get(u)
            p = _Page()
            p.feed(html)
        except (requests.RequestException, ValueError, OSError) as e:
            log.info("El agente no ha podido leer una página: %s", type(e).__name__)
            continue
        seen.add(real)
        text = p.text()
        if len(text) > 80:
            pages.append((real, text))
        more = []
        for href, label in p.links:
            full = urljoin(real, (href or "").strip()).split("#")[0]
            if not full.startswith(("http://", "https://")) or len(full) > 480:
                continue
            links.setdefault(full, label)
            if host(full) == host(real) and full not in seen and full not in todo and not _BAD.search(full):
                more.append((not _GOOD.search(full + " " + label), full.count("/"), full))
        todo += [x[2] for x in sorted(set(more))]
        todo.sort(key=lambda x: not _GOOD.search(x))
    useful = sorted(links.items(), key=lambda x: (not re.search(r"calendly|wa\.me|whatsapp|reserv|cita|cal\.com|leadconnector|book", x[0] + x[1], re.I), len(x[0])))
    return pages, [x for x in useful if not re.search(r"privaci|cookie|legal", x[0], re.I)][:40]


# ---------------------------------------------------------------- aprender y examinarse (en segundo plano)
def _say(ag, text, done="", before=""):
    db.session.add(AgentMsg(agent_id=ag.id, mine=False, text=text, done=done, before=before))


def _n(n, one, many):
    return f"{n} {one if n == 1 else many}"


def profiles(ag):
    """Lo que dicen de sí mismas sus cuentas: ([texto], [web])."""
    texts, webs = [], []
    for acc in AU.accounts(ag)[:8]:
        tok = A.api_token_for(acc.platform, acc.handle)
        try:
            text, web = social_api.profile(acc.platform, A.api_access(tok), tok.ext_id) if tok else ("", "")
        except Exception as e:  # noqa: BLE001 — sin el perfil se aprende igual
            db.session.rollback()
            log.info("El agente no ha podido leer el perfil de %s @%s: %s", acc.platform, acc.handle, social.nice_error(e)[:160])
            continue
        texts.append(text)
        webs.append(_clean_url(web))
    return [x for x in dict.fromkeys(texts) if x], [x for x in webs if x and not _SOCIAL.search(x)]


_SOCIAL = re.compile(r"//(?:[a-z]+\.)*(?:instagram|facebook|fb|tiktok|youtube|youtu|twitter|x)\.(?:com|be|me)(?:/|$)", re.I)


def learn(ag):
    """Lee su web, sus perfiles y sus vídeos y se queda con lo que tiene que saber. Lo que le ha dicho el equipo no se toca."""
    client = ag.campaign.artist
    bios, webs = profiles(ag)
    if not ag.web:                                                # la web se busca sola: la de sus enlaces o la que más pone en sus perfiles
        ag.web = _clean_url(ag.campaign.go_url) or max(webs, key=webs.count, default="")
    pages, links = read_web(ag.web) if ag.web and not re.search(r"//(?:wa\.me|t\.me|api\.whatsapp\.com)/", ag.web) else ([], [])
    videos = list(dict.fromkeys(" ".join(c.split()) for (c,) in db.session.query(A.Submission.caption).filter(
        A.Submission.campaign_id == ag.campaign_id, A.Submission.caption != "").order_by(A.Submission.id.desc()).limit(VIDEOS * 3)))[:VIDEOS]
    if ag.web and ag.web not in [u for u, _t in links]:
        links.insert(0, (ag.web, "su web"))
    db.session.commit()
    if not pages and not videos and not bios:
        ag.learned_at = datetime.utcnow()
        ag.asks = ["¿Qué ofrece y a quién?", "¿Cuánto cuesta?", "¿Cómo se reserva o se contrata?"]
        ag.links = ag.links or [{"n": "su web", "u": u} for u, _t in links[:1]]
        _say(ag, ("No he podido leer su web" if ag.web else "No sé cuál es su web") + " y no tengo textos de sus vídeos. Cuéntame por aquí qué ofrece, cuánto cuesta y cómo se reserva, y me pongo con el examen.")
        db.session.commit()
        return False
    got = social_ia.learn(client, pages + [("perfil", t) for t in bios], videos, links)
    db.session.refresh(ag)
    ag.learned_at = datetime.utcnow()
    team = [f for f in ag.knows if f.get("by") == "equipo"]
    ag.knows = team + [{"t": t, "by": "web"} for t in got["facts"]][:MAX_FACTS - len(team)]
    ag.tone, ag.asks = ag.tone or got["tone"], got["asks"]
    ag.links = ag.links or got["links"] or [{"n": "su web", "u": u} for u, _t in links[:1]]
    read = [x for x in (f"{_n(len(pages), 'página', 'páginas')} de su web" if pages else "", "sus perfiles" if bios else "",
                        f"los textos de {_n(len(videos), 'vídeo', 'vídeos')}" if videos else "") if x]
    read = " y ".join([", ".join(read[:-1]), read[-1]] if read[1:] else read)
    text = f"He leído {read}. Me quedo con {_n(len(got['facts']), 'dato', 'datos')} de {client}."
    if ag.web and not pages:
        text += " Su web no la he podido leer: dime tú lo importante."
    elif not ag.web:
        text += " No sé cuál es su web: si tiene, pégamela aquí."
    if got["asks"]:
        text += "\nMe falta saber:\n" + "\n".join("· " + x for x in got["asks"]) + "\nDímelo por aquí y lo apunto."
    _say(ag, text)
    db.session.commit()
    return bool(ag.knows)


def exam_comments(ag):
    """Comentarios de verdad para el examen, primero las preguntas. Solo se leen: [{said, net, media, url}]."""
    rows, seen = [], set()
    for acc in AU.accounts(ag, "comment")[:8]:
        tok = A.api_token_for(acc.platform, acc.handle)
        if not tok:
            continue
        try:
            items = social_api.recent_comments(acc.platform, A.api_access(tok), tok.ext_id, acc.handle)
        except Exception as e:  # noqa: BLE001 — una cuenta que falla no deja sin examen
            db.session.rollback()
            log.warning("El examen no ha podido leer %s @%s: %s", acc.platform, acc.handle, social.nice_error(e)[:200])
            continue
        for i in items:
            t = " ".join((i["text"] or "").split())
            if len(re.sub(r"[^a-záéíóúñü]", "", t.lower())) < 6 or t.lower() in seen:
                continue
            seen.add(t.lower())
            rows.append({"said": t[:300], "net": acc.platform, "handle": acc.handle, "media": i["media"], "url": i["url"], "at": i["at"].isoformat()})
    ask = re.compile(r"\?|cu[aá]nto|precio|info|interesa|quiero|c[oó]mo|d[oó]nde|necesito", re.I)
    rows.sort(key=lambda r: r["at"], reverse=True)
    good = [r for r in rows if ask.search(r["said"])][:EXAM_REAL - 3]
    return (good + [r for r in rows if r not in good])[:EXAM_REAL]


def exam(ag):
    """Qué contestaría a comentarios de verdad y a tres inventados difíciles. Se va guardando de uno en uno y no se manda nada."""
    accs = AU.accounts(ag, "comment") or AU.client_accounts(ag.campaign_id)
    first = accs[0] if accs else None
    todo = exam_comments(ag) + [{"said": t, "made": True, "net": first.platform if first else "instagram", "handle": first.handle if first else "cliente",
                                 "media": "", "url": ""} for t in EXAM_MADE]
    ag.exam, ag.exam_old = [], False
    db.session.commit()
    out = []
    for q in todo:
        why = social_ia.blocked()
        if why:
            raise social_ia.IAError(why)
        ask = dict(kind="comentario", platform=q["net"], handle=q["handle"], client=ag.campaign.artist, know=AU.know(ag),
                   can_dm=AU.can_dm(ag, q["net"], q["handle"]), text=q["said"], caption=AU.caption_of(q["net"], q["media"], q["url"]),
                   last=[x["text"] for x in out if x["do"] == "contestar"][-3:])
        db.session.commit()
        got = social_ia.write(**ask)
        out.append({"said": q["said"], "net": q["net"], "made": bool(q.get("made")), **got})
        db.session.refresh(ag)
        ag.exam = out
        db.session.commit()
    ag.exam_at = datetime.utcnow()
    db.session.commit()


CUT = "Se ha cortado a medias."


def _job(aid, what):
    """Aprender y examinarse tarda uno o dos minutos: va aparte para no tener a nadie esperando."""
    with app.app_context():
        ag, note = db.session.get(AutoAgent, aid), ""
        try:
            if what != "aprender" or learn(ag) and not ag.on_at:                  # si ya trabaja, aprender no le obliga a otro examen
                ag.busy = "examen"
                db.session.commit()
                exam(ag)
        except social_ia.IAError as e:
            db.session.rollback()
            note = str(e)
        except Exception:  # noqa: BLE001
            db.session.rollback()
            log.exception("El agente %s no ha podido terminar de %s", aid, what)
            note = CUT
        ag = db.session.get(AutoAgent, aid)
        if ag:
            ag.busy, ag.note = "", note[:300]
            db.session.commit()


def start(ag, what):
    """Lo pone a aprender o a examinarse. Devuelve por qué no puede, o vacío."""
    why = "Ya está en ello." if ag.busy else social_ia.blocked()
    if why:
        return why
    ag.busy, ag.busy_at, ag.note = what, datetime.utcnow(), ""
    db.session.commit()
    A._spawn(_job, ag.id, what)
    return ""


def ensure():
    """Un agente para cada cliente que no lo tenga. Nace apagado y crearlo no gasta nada."""
    for camp in Campaign.query.filter(Campaign.status == A.DIST_STATUS, Campaign.id.notin_(db.session.query(AutoAgent.campaign_id))).all():
        db.session.add(AutoAgent(campaign_id=camp.id))
        try:
            db.session.commit()
        except A.IntegrityError:                                  # lo ha creado otro proceso a la vez
            db.session.rollback()


def unstick(ag, now=None):
    """Si la web se reinició mientras aprendía, no se queda ocupado para siempre."""
    if ag.busy and (not ag.busy_at or ag.busy_at < (now or datetime.utcnow()) - BUSY_MAX):
        ag.busy, ag.note = "", CUT
        db.session.commit()


def pending(ag):
    """Lo que le queda por hacer solo antes de que se le pueda encender: aprender, examen o nada."""
    if ag.busy or ag.exam_at or ag.on_at or (ag.tries or 0) >= TRIES or not AU.accounts(ag):
        return ""
    return "aprender" if not ag.learned_at else "examen" if ag.knows else ""


def wake(now=None):
    """En cada vuelta del proceso de fondo: crea los agentes que falten y pone a uno, de uno en uno, a aprender o a examinarse."""
    now = now or datetime.utcnow()
    ensure()
    if social_ia.blocked(now):
        return
    for ag in AutoAgent.query.join(Campaign, Campaign.id == AutoAgent.campaign_id).filter(
            Campaign.status == A.DIST_STATUS, AutoAgent.exam_at.is_(None), AutoAgent.on_at.is_(None)).order_by(AutoAgent.id):
        unstick(ag, now)
        if ag.busy:
            return
        what = pending(ag)
        if not what or ag.note and ag.busy_at and now - ag.busy_at < RETRY:
            continue
        told = db.session.query(db.func.max(AgentMsg.created_at)).filter(AgentMsg.agent_id == ag.id, AgentMsg.mine.is_(True)).scalar()
        if told and now - told < QUIET:                           # le están contando cosas: que terminen
            continue
        ag.tries = (ag.tries or 0) + 1
        start(ag, what)
        return


# ---------------------------------------------------------------- cómo está
def when_es(d):
    """«el lunes 4 a las 9:00», en hora de España."""
    t = A._local(d)
    return f"el {DAYS_ES[t.weekday()]} {t.day} a las {t:%H:%M}".replace("a las 0", "a las ")


def state(ag, now=None):
    """Cómo está, para la etiqueta de arriba: (color, texto)."""
    now = now or datetime.utcnow()
    if ag.busy:
        return "warn", "Aprendiendo" if ag.busy == "aprender" else "Haciendo el examen"
    if not ag.on:
        return "", "Parado" if ag.on_at else "Apagado"
    if ag.stop_until and ag.stop_until > now:
        return "warn", "Parado hasta " + when_es(ag.stop_until)
    if social_ia.blocked(now):
        return "warn", "En pausa"
    return "ok", "Trabajando"


def troubles(ag, now=None):
    """Lo que le impide trabajar, en claro y sin repetir."""
    out = [ag.note or ""] + ([social_ia.blocked(now)] if ag.on else []) + AU.pauses(ag, now)
    for a in AU.client_accounts(ag.campaign_id):
        if a.id not in AU.off_ids(ag) and social.account_state(a, "comment")[1] == "Hay que volver a conectarla":
            out.append(f"Hay que volver a conectar {AU.shown(a)} ({official.LABELS[a.platform]}).")
    return [x for x in dict.fromkeys(out) if x]


def missing(ag):
    """Lo que falta para poder encenderlo."""
    if not AU.accounts(ag):
        return "Falta conectar su Instagram o su Facebook con permiso para contestar."
    if not ag.exam_at and social_ia.blocked():
        return social_ia.blocked()
    if not ag.knows:
        return "Todavía no sabe nada del cliente. Cuéntaselo en el chat."
    if not ag.exam_at:
        return "Antes tiene que hacer el examen."
    return "" if social_ia.ready() else "Falta la clave de la IA. La pone el técnico."


def switch_on(ag):
    ag.on, ag.on_at, ag.stop_until, ag.note, ag.exam = True, datetime.utcnow(), None, "", []


def switch_off(ag):
    ag.on = False
    AU.drop_waiting(ag, "Lo pararon antes de que saliera.")


# ---------------------------------------------------------------- hablar con él
def situation(ag, now=None):
    """Lo que sabe el agente de sí mismo cuando se le habla. Sin nombres de nadie."""
    now, ids = now or datetime.utcnow(), [ag.campaign_id]
    t, safe = A._local(now), social_ia._safe
    row = lambda x: dict(zip(("personas", "contestadas", "interesadas", "privados", "abren_enlace", "reservas"),
                             (x[k] for k in ("people", "answered", "hot", "dms", "clicks", "booked"))))
    since = lambda d: row(AU.numbers(ids, now - timedelta(days=d)))
    yes = lambda b: "si" if b else "no"
    on = {a.id for a in AU.accounts(ag)}
    d = {"ahora": f"{DAYS_ES[t.weekday()]} {t:%Y-%m-%d %H:%M}, hora de España", "estado": state(ag, now)[1] + ("" if ag.on_at else " (nunca se ha encendido)"),
         "datos": [f"{i}. {f['t']}" for i, f in enumerate(ag.knows, 1)], "ordenes": [f"{i}. {o}" for i, o in enumerate(ag.orders, 1)],
         "tono": ag.tone or "cercano, de tú", "enlaces": [f"{i}. {x['n']}: {x['u']}" for i, x in enumerate(ag.links, 1)], "me_falta_saber": [f"{i}. {x}" for i, x in enumerate(ag.asks, 1)],
         "cuentas": [f"{i}. {AU.shown(a)} ({official.LABELS[a.platform]}): {'contesto' if a.id in on else 'no contesto'}" for i, a in enumerate(AU.client_accounts(ag.campaign_id), 1)],
         "contesto_comentarios": yes(ag.comments), "escribo_privados": yes(ag.dms), "robot": yes(ag.robot),
         "horario_en_publico": f"{ag.hour_from}-{ag.hour_to}", "respuestas_publicas_al_dia_por_cuenta": ag.max_day, "minutos_entre_respuestas_publicas": ag.every_min,
         "numeros": {"hoy": row(AU.numbers(ids, day_start(now))), "ultimos_7_dias": since(7), "ultimos_30_dias": since(30)},
         "videos_de_30_dias": [{"video": v.get("title") or v["url"] or v["media"], "red": official.LABELS[v["platform"]], **row(v)} for v in AU.numbers(ids, media=True)[:10]],
         "lo_ultimo": [{"dijo": safe(e.text, 160), "contesté": safe(e.reply_text or e.dm_text, 200), "nota": e.note or ""} for e in
                       AutoEvent.query.filter(AutoEvent.agent_id == ag.id, AutoEvent.person != "").order_by(AutoEvent.id.desc()).limit(12)],
         "espera_al_equipo": [{"dijo": safe(e.text, 160), "por_qué": e.note or ""} for e in AU.cases(ids).limit(8)],
         "problemas": troubles(ag, now)}
    if ag.exam:
        d["examen"] = [{"n": i, "dijo": safe(x["said"], 200), "hice": x["do"], "en_público": safe(x["text"], 300), "por_privado": safe(x["dm"], 500)} for i, x in enumerate(ag.exam, 1)]
    return json.dumps(d, ensure_ascii=False, indent=0).replace("<", "‹").replace(">", "›")


def day_start(now=None):
    t = A._local(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return t.astimezone(A.timezone.utc).replace(tzinfo=None)


def _pick(rows, n):
    return 1 <= n <= len(rows)


def _clean_url(s):
    s = (s or "").strip().strip("<>()\"'.,")
    if s and not s.startswith(("http://", "https://")):
        s = "https://" + s
    ok = A._url_ok(s) and "." in urlparse(s).netloc and " " not in s and len(s) <= 500
    return s if ok else ""


def apply(ag, changes, said, now=None):
    """Aplica lo que ha entendido la IA, con sus límites: (lo cambiado, lo que no se ha podido, [examen · aprender], [lo que hay que probar]).
    said: lo que ha escrito el equipo; una dirección solo vale si está ahí, no si la IA la saca de otro sitio."""
    now, done, bad, jobs, tries = now or datetime.utcnow(), [], [], [], []
    facts, orders, links = ag.knows, ag.orders, ag.links
    one = lambda s, n=300: " ".join(str(s or "").split())[:n]
    drop = {"datos": set(), "ordenes": set(), "enlaces": set(), "faltan": set()}                 # se quitan al final: los números son los de antes de cambiar nada
    n_facts, n_orders, n_links = len(facts), len(orders), len(links)
    for c in changes:
        what, val, n = c.get("que"), one(c.get("valor"), 500), int(c.get("numero") or 0)
        yes = A._plain(val) in ("si", "yes", "true")
        if what in ("orden", "dato") and val:
            rows, name, top, size = (orders, "Orden", MAX_ORDERS, n_orders) if what == "orden" else (facts, "Dato", MAX_FACTS, n_facts)
            new = val[:300] if what == "orden" else {"t": val[:300], "by": "equipo"}
            if 1 <= n <= size:
                rows[n - 1] = new
            elif len(rows) >= top:
                bad.append(f"No me cabe más de {top}: quita antes alguna cosa.")
                continue
            else:
                rows.append(new)
            done.append(f"{name}: {val[:300]}")
        elif what in ("quitar_orden", "quitar_dato", "quitar_enlace"):
            key, rows, size = {"quitar_orden": ("ordenes", orders, n_orders), "quitar_dato": ("datos", facts, n_facts), "quitar_enlace": ("enlaces", links, n_links)}[what]
            if 1 <= n <= size:
                drop[key].add(n - 1)
                old = rows[n - 1]
                done.append("Quitado: " + (old if key == "ordenes" else old["t"] if key == "datos" else old["u"]))
        elif what == "sabido":
            drop["faltan"].add(n - 1)
        elif what == "tono" and val:
            ag.tone = val[:400]
            done.append("Forma de hablar: " + ag.tone)
        elif what == "enlace":
            url = _clean_url(val)
            if not url or (urlparse(url).hostname or "").removeprefix("www.") not in said.lower():
                bad.append("Pégame aquí la dirección entera del enlace.")
                continue
            new = {"n": one(c.get("para"), 80) or "su web", "u": url}
            if 1 <= n <= n_links:
                links[n - 1] = new
            elif len(links) >= MAX_LINKS:
                bad.append(f"No puedo tener más de {MAX_LINKS} enlaces: quita antes uno.")
                continue
            else:
                links.append(new)
            done.append(f"Enlace para {new['n']}: {url}")
        elif what == "parar":
            until = None
            if val:
                try:
                    until = datetime.fromisoformat(val[:16]).replace(tzinfo=A.ZoneInfo(A.APP_TZ)).astimezone(A.timezone.utc).replace(tzinfo=None)
                except ValueError:
                    pass
                if not until or not now < until < now + timedelta(days=90):
                    bad.append("No he entendido hasta cuándo. Dime el día y la hora.")
                    continue
            if until:
                ag.stop_until = until
                done.append("Parado hasta " + when_es(until))
            else:
                switch_off(ag)
                done.append("Parado")
        elif what == "seguir":
            why = missing(ag) if ag.on_at else "La primera vez me tienes que encender tú, con el botón «Encender»."
            if why:
                bad.append(why)
                continue
            if ag.on:
                ag.stop_until = None
            else:
                switch_on(ag)
            done.append("Trabajando")
        elif what == "horario":
            m = re.fullmatch(r"(\d{1,2})(?::00)?\s*[-a]\s*(\d{1,2})(?::00)?", val)
            if not m or int(m[1]) > 23 or not 1 <= int(m[2]) <= 24 or m[1] == m[2]:
                bad.append("Dime de qué hora a qué hora.")
                continue
            ag.hour_from, ag.hour_to = int(m[1]), int(m[2])
            done.append(f"En público, de {ag.hour_from}:00 a {ag.hour_to}:00")
        elif what == "max_dia" and n:
            ag.max_day = min(max(n, 1), 200)
            done.append(f"Como mucho {ag.max_day} respuestas públicas al día en cada cuenta")
        elif what == "minutos" and n:
            ag.every_min = min(max(n, 5), 240)
            done.append(f"{ag.every_min} minutos entre respuestas públicas")
        elif what == "cuenta":
            accs = AU.client_accounts(ag.campaign_id)
            if _pick(accs, n):
                a, off = accs[n - 1], AU.off_ids(ag)
                ag.off = ",".join(str(x) for x in sorted(off - {a.id} if yes else off | {a.id}))
                done.append(f"{AU.shown(a)} ({official.LABELS[a.platform]}): {'contesto' if yes else 'no contesto'}")
        elif what in ("comentarios", "privados", "robot"):
            setattr(ag, {"comentarios": "comments", "privados": "dms", "robot": "robot"}[what], yes)
            done.append({"comentarios": "Contesto comentarios", "privados": "Escribo por privado", "robot": "Pongo 🤖 en los comentarios"}[what] + (": sí" if yes else ": no"))
        elif what == "leer":
            if val:
                url = _clean_url(val)
                if not url or (urlparse(url).hostname or "").removeprefix("www.") not in said.lower():
                    bad.append("Pégame aquí la dirección de su web.")
                    continue
                ag.web = url
            jobs = ["aprender"]
        elif what == "examen":
            jobs = jobs or ["examen"]
        elif what == "probar" and val:
            tries.append((val, "privado" if "priv" in str(c.get("para") or "").lower() else "comentario"))
    ag.knows = [x for i, x in enumerate(facts) if i not in drop["datos"]]
    ag.orders = [x for i, x in enumerate(orders) if i not in drop["ordenes"]]
    ag.links = [x for i, x in enumerate(links) if i not in drop["enlaces"]]
    ag.asks = [x for i, x in enumerate(ag.asks) if i not in drop["faltan"]]
    return done, list(dict.fromkeys(bad)), jobs, tries[:3]


def snapshot(ag):
    return json.dumps({k: v.isoformat() if isinstance(v := getattr(ag, k), datetime) else v for k in KEEP}, ensure_ascii=False)


def attempt(ag, text, kind):
    """«¿Qué dirías si…?»: lo que contestaría de verdad, sin mandar nada."""
    acc = next(iter(AU.accounts(ag)), None)
    platform, handle = (acc.platform, acc.handle) if acc else ("instagram", "cliente")
    ask = dict(kind=kind, platform=platform, handle=handle, client=ag.campaign.artist, know=AU.know(ag), text=text, talk=[{"mine": False, "text": text}],
               can_dm=kind == "comentario" and AU.can_dm(ag, platform, handle))
    db.session.commit()
    got = social_ia.write(**ask)
    if got["do"] == "callar":
        return f"Si dicen «{text}», no contestaría."
    out = f"Si dicen «{text}», contestaría: «{nice(got['text'])}»" if got["text"] else f"Si dicen «{text}», no mandaría nada."
    if got["dm"]:
        out += f"\nY por privado: «{nice(got['dm'])}»"
    return out + (f"\nY te lo pasaría a ti: {got['why']}" if got["do"] == "equipo" else "")


def say(ag, text, now=None):
    """El equipo le dice algo. Se guarda la pregunta, la respuesta, lo que ha cambiado y cómo estaba antes. Lanza IAError si no ha podido."""
    past = AgentMsg.query.filter_by(agent_id=ag.id).order_by(AgentMsg.id.desc()).limit(12).all()[::-1]
    history, sit, client = [{"mine": m.mine, "text": m.text} for m in past], situation(ag, now), ag.campaign.artist
    recent = " ".join([m.text for m in past if m.mine][-3:] + [text])
    db.session.commit()                                                                   # la base de datos queda libre mientras piensa
    got = social_ia.talk(client, sit, history, text)
    db.session.refresh(ag)
    before = snapshot(ag)
    done, bad, jobs, tries = apply(ag, got["changes"], recent, now)
    reply = [got["say"]] if got["say"] and not (bad and not done) else []
    reply += bad
    if done and ag.exam_at:
        ag.exam_old = True
    db.session.add(AgentMsg(agent_id=ag.id, mine=True, text=text, user_id=current_user.id if current_user else None))
    db.session.flush()
    msg = AgentMsg(agent_id=ag.id, mine=False, text="\n".join(reply) or "Hecho.", done="\n".join(done), before=before if done else "")
    db.session.add(msg)
    if done:
        audit("agente_orden", f"{client} · {'; '.join(done)}"[:300])
    db.session.commit()
    mid = msg.id
    if tries:
        try:
            shown = "\n".join(attempt(ag, t, k) for t, k in tries)
        except social_ia.IAError as e:
            shown = str(e)
        msg = db.session.get(AgentMsg, mid)
        msg.text += "\n" + shown
        db.session.commit()
    if jobs:
        why = start(ag, jobs[0])
        if why:
            db.session.get(AgentMsg, mid).text += "\n" + why
            db.session.commit()


def undo(ag):
    """Deja al agente como estaba antes del último cambio. Devuelve False si no hay nada que deshacer."""
    msg = AgentMsg.query.filter(AgentMsg.agent_id == ag.id, AgentMsg.before != "").order_by(AgentMsg.id.desc()).first()
    if not msg:
        return False
    was_on = ag.on
    for k, v in json.loads(msg.before).items():
        if k in KEEP:
            setattr(ag, k, datetime.fromisoformat(v) if k == "stop_until" and v else v)
    if ag.on and not was_on:
        ag.on_at = datetime.utcnow()                                                      # lo de mientras estaba parado no se contesta
    elif was_on and not ag.on:
        AU.drop_waiting(ag, "Lo pararon antes de que saliera.")
    msg.before = ""
    _say(ag, "Deshecho. Vuelvo a como estaba antes de: " + msg.done.replace("\n", "; "))
    return True


# ---------------------------------------------------------------- pantalla
def agent_or_404(aid):
    ag = db.session.get(AutoAgent, aid) or abort(404)
    social.plan_or_404(ag.campaign_id)
    return ag


def home(cid):
    return redirect(url_for("admin_autos", cliente=cid))


def story(ev):
    """Lo que ha hecho con una persona, en una frase."""
    who = ev.who or "alguien"
    if ev.booked_at:
        return f"{ev.who or 'Alguien'} ha reservado"
    if ev.team_at:
        return f"Pasó a {who} al equipo"
    if ev.kind == "comentario" and ev.dm_state == "hecho":
        return f"Contestó a {who} y le escribió por privado" if ev.reply_state == "hecho" else f"Escribió por privado a {who}"
    if "hecho" in (ev.reply_state, ev.dm_state):
        return f"Contestó a {who}" + (" por privado" if ev.kind == "privado" else "")
    if "error" in (ev.reply_state, ev.dm_state):
        return f"No pudo contestar a {who}"
    return f"Contestará a {who}" if "espera" in (ev.reply_state, ev.dm_state) else f"Está leyendo a {who}"


def nice(s):
    """Un texto del agente para leerlo aquí: los huecos y los enlaces de cada persona, en claro."""
    return re.sub(r"\{enlace\d*\}|https?://\S+/r/[a-z0-9]{10}(?:/\d+)?", "[enlace]", (s or "").replace("{nombre}", "[nombre]"))


app.jinja_env.globals.update(agent_story=story, agent_shown=AU.shown)
app.jinja_env.filters["agent_nice"] = nice


@app.route("/admin/respuestas")
@admin_required
@test_panel_only
def admin_autos():
    plans = A.dist_plans_q().order_by(Campaign.artist).all()
    ensure()                                                           # un cliente recién dado de alta ya sale con el suyo
    agents = {a.campaign_id: a for a in AutoAgent.query.filter(AutoAgent.campaign_id.in_([p.id for p in plans] or [0]))}
    cli = request.args.get("cliente", type=int)
    if all(p.id != cli for p in plans):                                # sin elegir: el que esté trabajando o el primero con cuentas donde contestar
        cli = next((p.id for p in plans if agents[p.id].on), None) or next((p.id for p in plans if AU.accounts(agents[p.id])), plans[0].id if plans else None)
    camp, ag = next((p for p in plans if p.id == cli), None), agents.get(cli)
    if ag:
        unstick(ag)
    waiting = dict(db.session.query(AutoEvent.campaign_id, db.func.count(AutoEvent.id)).filter(
        AutoEvent.team_at.isnot(None), AutoEvent.team_done.is_(None)).group_by(AutoEvent.campaign_id).all())
    base = dict(plans=plans, cli=cli, camp=camp, ag=ag, waiting=waiting)
    if not camp:
        return render_template("admin/autos.html", **base)
    days = request.args.get("dias", type=int) if request.args.get("dias") in ("7", "30") else 1
    since = day_start() if days == 1 else datetime.utcnow() - timedelta(days=days)
    mine = AutoEvent.query.filter(AutoEvent.campaign_id == cli, AutoEvent.person != "").order_by(AutoEvent.id.desc())
    quiet = db.or_(AutoEvent.reply_state == "saltado", AutoEvent.reply_state == "") & AutoEvent.dm_state.in_(("saltado", "")) & AutoEvent.team_at.is_(None)
    now, cases = datetime.utcnow(), AU.cases([cli]).limit(30).all()
    videos = AU.numbers([cli], media=True)
    titles = {(v["platform"], v["media"]): v.get("title") for v in videos}
    msgs = AgentMsg.query.filter_by(agent_id=ag.id).order_by(AgentMsg.id.desc()).limit(40).all()[::-1]
    return render_template(
        "admin/autos.html", **base, st=state(ag), rest=bool(ag.on and ag.stop_until and ag.stop_until > now), days=days, tot=AU.numbers([cli], since), cases=cases, now=now, titles=titles, videos=videos[:30],
        late={e.id for e in cases if e.kind == "privado" and now - e.said_at > AU.STALE}, troubles=troubles(ag), missing="" if ag.on or ag.busy else missing(ag), soon="" if social_ia.blocked() else pending(ag),
        feed=mine.filter(~quiet, db.or_(AutoEvent.team_at.is_(None), AutoEvent.team_done.isnot(None))).limit(30).all(),
        skipped=mine.filter(quiet, AutoEvent.agent_id == ag.id, AutoEvent.created_at > now - timedelta(days=7)).limit(20).all(),
        msgs=msgs, last_change=next((m.id for m in reversed(msgs) if m.before), None), accs=AU.client_accounts(cli), on_ids={a.id for a in AU.accounts(ag)},
        script=(A.BASE_URL or request.host_url.rstrip("/")) + "/static/reserva.js")


@app.route("/admin/respuestas/agente/<int:aid>/hablar", methods=["POST"])
@admin_required
@test_panel_only
def admin_agent_talk(aid):
    ag, text = agent_or_404(aid), (request.form.get("texto") or "").strip()[:1500]
    why = ("Escríbele algo." if not text else "Está aprendiendo. Espera a que termine." if ag.busy else social_ia.blocked()
           or ("" if A._traffic_allowed(f"agente:{current_user.id}", 80) else ASK_MANY))
    if not why:
        try:
            say(ag, text)
        except social_ia.IAError as e:
            db.session.rollback()
            why = str(e)
    return jsonify(ok=not why, error=why)


@app.route("/admin/respuestas/agente/<int:aid>/accion", methods=["POST"])
@admin_required
@test_panel_only
def admin_agent_act(aid):
    ag, act = agent_or_404(aid), request.form.get("act")
    camp, why = ag.campaign, ""
    if act == "encender":
        why = "Está aprendiendo. Espera a que termine." if ag.busy else missing(ag)
        if not why:
            switch_on(ag)
            flash("Encendido: contesta a lo que escriban desde ahora.", "ok")
    elif act == "parar":
        switch_off(ag)
        ag.stop_until = None
        flash("Parado. Ya no contesta a nadie.", "ok")
    elif act == "seguir":
        ag.stop_until = None
    elif act == "quitar":                                          # el examen ya visto de un agente que está trabajando
        ag.exam = []
    elif act in ("aprender", "examen"):
        why = "Todavía no sabe nada del cliente. Cuéntaselo en el chat." if act == "examen" and not ag.knows else start(ag, act)
    elif act == "deshacer":
        why = "" if undo(ag) else "No hay nada que deshacer."
    elif act == "reservo":
        ev = AutoEvent.query.filter_by(id=request.form.get("eid", type=int), campaign_id=camp.id).first() or abort(404)
        ev.booked_at = None if ev.booked_at else datetime.utcnow()
    else:
        abort(400)
    if why:
        flash(why, "error")
    elif act != "reservo":
        audit("agente_" + act, camp.artist)
    db.session.commit()
    A._ttl.pop("auto_alerts", None)
    return home(camp.id)


@app.route("/admin/respuestas/caso/<int:eid>", methods=["POST"])
@admin_required
@test_panel_only
def admin_agent_case(eid):
    """Alguien que el agente le pasó al equipo: se le contesta desde aquí o se da por atendido."""
    ev = db.session.get(AutoEvent, eid) or abort(404)
    camp = social.plan_or_404(ev.campaign_id)
    act, text = request.form.get("act"), (request.form.get("texto") or "").strip()
    if not ev.team_at or ev.team_done:
        flash("A esa persona ya la han atendido.", "error")
        return home(camp.id)
    if act != "listo":
        dm = act == "privado" or ev.kind == "privado"
        if not text:
            flash("Escribe el texto antes de mandarlo.", "error")
            return home(camp.id)
        text = text[:880] if dm else " ".join(text.split())[:290]
        ev.team_done, ev.team_text = datetime.utcnow(), text              # se apunta antes de mandar: dos clics seguidos no mandan dos veces
        db.session.commit()
        ok, msg = send_now(ev.platform, ev.handle, text, dm, ev.ext_id if ev.kind == "comentario" else "", ev.person)
        if not ok:
            ev.team_done, ev.team_text = None, ""
        flash(msg, "ok" if ok else "error")
        audit("agente_caso", f"{camp.artist} · {ev.platform} @{ev.handle} · {'privado' if dm else 'público'}: {'mandado' if ok else 'fallo'}")
    else:
        ev.team_done = datetime.utcnow()
    db.session.commit()
    A._ttl.pop("auto_alerts", None)
    return home(camp.id)


# ---------------------------------------------------------------- mandar algo escrito por el equipo
def send_now(platform, handle, text, dm, comment_id="", person=""):
    """Manda ahora mismo un texto del equipo a una persona: (¿ha salido?, qué decir)."""
    stop = AU.paused(platform, handle) or AU.paused(platform, handle, "privados" if dm else "comentarios")
    if stop:
        return False, f"La cuenta está parada hasta {when_es(stop)}: la red pidió ir más despacio."
    tok = A.api_token_for(platform, handle)
    try:
        if not tok:
            return False, "Hay que volver a conectar la cuenta."
        access = A.api_access(tok)
        if dm:
            social_api.message(platform, access, text, *((comment_id,) if comment_id else ("", person)))
        else:
            social_api.reply(platform, access, comment_id, text)
        return True, "Privado enviado." if dm else "Contestado en público."
    except Exception as e:  # noqa: BLE001
        kind = "otro" if isinstance(e, requests.RequestException) else social_api.trouble(e)
        if kind in ("spam", "ritmo"):
            AU.pause(platform, handle, AU.PAUSE[kind], "" if kind == "spam" else "privados" if dm else "comentarios")
        log.warning("Contestar desde el panel en %s @%s: %s", platform, handle, social.nice_error(e)[:200])
        return False, ("La red ha tardado demasiado: mira si ha llegado antes de repetirlo." if isinstance(e, requests.Timeout) else "No se ha mandado. " + social.nice_error(e))


def hand_accounts(cid):
    """Las cuentas de un cliente en las que se puede contestar."""
    return [a for a in AU.client_accounts(cid) if any(social.account_state(a, w)[0] for w, _k in AU.JOBS)]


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
    """«Contestar a mano»: lo último que han escrito en una cuenta, para contestar a quien se quiera."""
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
    if not text or not can:
        flash("Escribe el texto antes de mandarlo." if not text else why, "error")
        return back
    items, bad = latest(acc)                                       # se vuelve a leer: solo se contesta a algo que sigue ahí
    it = next((i for i in items if i["id"] == request.form.get("id")), None)
    ev = AutoEvent.query.filter_by(platform=acc.platform, ext_id=it["id"][:190]).first() if it else None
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
                       said_at=it["at"], created_at=now, code=AU._code())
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
    ok, msg = send_now(acc.platform, acc.handle, text, dm, it["id"] if it["kind"] == "comentario" else "", it["person"])
    if dm:
        ev.dm_state, ev.dm_at = "hecho" if ok else "error", now
    else:
        ev.reply_state, ev.reply_at = "hecho" if ok else "error", now
    if ok and ev.team_at and not ev.team_done:
        ev.team_done = now
    if not ok:
        ev.note = msg[:300]
    audit("respuesta_a_mano", f"{camp.artist} · {acc.platform} @{acc.handle} · {'privado' if dm else 'público'}: {'hecho' if ok else 'fallo'}")
    db.session.commit()
    flash(msg, "ok" if ok else "error")
    return back

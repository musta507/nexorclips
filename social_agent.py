"""El agente de cada cliente por la parte que se ve (28 dic, Mustapha: «la idea es que sea un agente que trabaje solo, totalmente solo, que
requiera hablarle si es necesario cambiar una cosa»): cómo aprende y la conversación con el equipo.
El motor que contesta está en social_auto.py y lo que se le pide a la IA, en social_ia.py.

- Se crea solo (wake; 29 dic, Mustapha: «que esté creado automáticamente para cada cliente»): cada cliente tiene el suyo, apagado y en blanco.
- No busca nada del cliente por su cuenta (29 dic, Mustapha: «eso a ti no te importa hasta que te lo digan»): solo sabe lo que le cuenta el equipo.
  Si en el chat le piden que lea su web, la lee (learn), con sus perfiles y los textos de sus vídeos.
- Instrucciones (orders): nace sin ninguna y sin ellas no contesta a nadie, ni solo ni con «Contestar» (29 dic, Mustapha: «quédate sin instrucciones, y no
  puedes responder sin instrucciones hasta que te las den en el agente»). Solo entran por el chat; ni las escribe el programa ni las saca de la web.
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
from app import AgentMsg, AutoAgent, AutoEvent, Campaign, admin_required, app, audit, db, log, test_panel_only

PAGES, WEB_SECONDS = 7, 45                                    # páginas de su web que lee y lo que puede tardar
VIDEOS = 60                                                   # textos de vídeos que lee
MAX_FACTS, MAX_ORDERS, MAX_LINKS, MAX_SAID = 80, 60, 6, 8000              # MAX_SAID: caben unas instrucciones largas pegadas de una vez
NO_ORDERS = "Todavía no tiene instrucciones, y sin ellas no contesta a nadie. Se le dan en «Hablar con el agente»."
# Lo primero que se lee en el chat, mientras no tiene instrucciones. Largo pero general: sin listas ni ejemplos de qué pedirle (29 dic, Mustapha)
HELLO = """¡Hola! Soy el agente de {} y me encargo de los comentarios y los mensajes privados de sus redes.

Todavía no tengo instrucciones, así que de momento no contesto a nadie. Cuéntame con tus palabras cómo quieres que trabaje y qué debo tener en cuenta.

No hace falta que me lo digas todo de una vez: puedes volver aquí cuando quieras y lo vamos ajustando."""
BUSY_MAX = timedelta(minutes=10)
DAY_TOP, GAP_LOW = 300, 2                 # lo más que se le puede pedir: respuestas públicas al día y minutos entre ellas
ASK_MANY = "Has hablado mucho rato seguido con él. Espera un poco."
KEEP = ("knows_js", "asks_js", "orders_js", "links_js", "tone", "off", "comments", "dms", "robot", "gap_from", "gap_to", "day_limit", "hour_from", "hour_to", "on", "stop_until")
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


# ---------------------------------------------------------------- leer su web, solo si se lo piden (en segundo plano)
def _say(ag, text, done="", before=""):
    db.session.add(AgentMsg(agent_id=ag.id, mine=False, text=text, done=done, before=before))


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
    """Se lo han pedido en el chat: lee su web, sus perfiles y sus vídeos, se queda con lo que tiene que saber y avisa. Lo que le ha dicho el equipo no se toca."""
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
        _say(ag, ("No he podido leer su web" if ag.web else "No sé cuál es su web") + " y no tengo textos de sus vídeos. Cuéntame por aquí qué ofrece, cuánto cuesta y cómo se reserva.")
        db.session.commit()
        return
    got = social_ia.learn(client, pages + [("perfil", t) for t in bios], videos, links, ai=ag.ai_model or "")
    db.session.refresh(ag)
    ag.learned_at = datetime.utcnow()
    team = [f for f in ag.knows if f.get("by") == "equipo"]
    ag.knows = team + [{"t": t, "by": "web"} for t in got["facts"]][:MAX_FACTS - len(team)]
    ag.tone, ag.asks = ag.tone or got["tone"], got["asks"]
    ag.links = ag.links or got["links"] or [{"n": "su web", "u": u} for u, _t in links[:1]]
    _say(ag, "Ya lo he leído." if pages or not ag.web else "He leído sus vídeos, pero en su web no puedo entrar. Cuéntame tú lo importante.")
    db.session.commit()


CUT = "No ha terminado de leer su web: se ha cortado a medias."


def _job(aid):
    """Leer tarda uno o dos minutos: va aparte para no tener a nadie esperando."""
    with app.app_context():
        ag, note = db.session.get(AutoAgent, aid), ""
        try:
            learn(ag)
        except social_ia.IAError as e:
            db.session.rollback()
            note = str(e)
        except Exception:  # noqa: BLE001
            db.session.rollback()
            log.exception("El agente %s no ha podido terminar de leer", aid)
            note = CUT
        ag = db.session.get(AutoAgent, aid)
        if ag:
            ag.busy, ag.note = "", note[:300]
            db.session.commit()


def start(ag):
    """Lo pone a leer porque se lo han pedido en el chat: nada más puede llamar aquí. Devuelve por qué no puede, o vacío."""
    why = "Ya está en ello." if ag.busy else social_ia.blocked()
    if why:
        return why
    ag.busy, ag.busy_at, ag.note = "aprender", datetime.utcnow(), ""
    db.session.commit()
    A._spawn(_job, ag.id)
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
    """Si la web se reinició mientras leía, no se queda ocupado para siempre."""
    if ag.busy and (not ag.busy_at or ag.busy_at < (now or datetime.utcnow()) - BUSY_MAX):
        ag.busy, ag.note = "", CUT
        db.session.commit()


def wake(now=None):
    """En cada vuelta del proceso de fondo: crea los agentes que falten. No se pone a leer nada (no gasta IA)."""
    ensure()
    for ag in AutoAgent.query.filter(AutoAgent.busy != "").all():
        unstick(ag, now)


# ---------------------------------------------------------------- cómo está
def when_es(d):
    """«el lunes 4 a las 9:00», en hora de España."""
    t = A._local(d)
    return f"el {DAYS_ES[t.weekday()]} {t.day} a las {t:%H:%M}".replace("a las 0", "a las ")


def state(ag, now=None):
    """Cómo está, para la etiqueta de arriba: (color, texto)."""
    now = now or datetime.utcnow()
    if not ag.on:
        if ag.busy:
            return "warn", "Aprendiendo"
        return "", "Parado" if ag.on_at else "Apagado"
    if ag.stop_until and ag.stop_until > now:
        return "warn", "Parado hasta " + when_es(ag.stop_until)
    if not ag.orders:
        return "warn", "Sin instrucciones"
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
    if not ag.orders:
        return NO_ORDERS
    return "" if social_ia.ready() else "Falta la clave de la IA. La pone el técnico."


def doing(ag):
    """Lo que dice en el chat mientras no puede trabajar: (texto, ¿está en ello?)."""
    if ag.busy:
        return "Estoy leyendo su web y sus vídeos. Tardo uno o dos minutos.", True
    if not AU.accounts(ag):
        return "Todavía no tengo ninguna cuenta donde contestar. Cuando esté conectado su Instagram o su Facebook, me pongo con ello.", False
    return "" if ag.orders else HELLO.format(ag.campaign.artist), False


def switch_on(ag):
    ag.on, ag.on_at, ag.stop_until, ag.note = True, datetime.utcnow(), None, ""


def switch_off(ag):
    ag.on = False
    AU.drop_waiting(ag, "Lo pararon antes de que saliera.")


def silenced(ag):
    """Si se queda sin instrucciones, se apaga: lo que escriban hasta que vuelva a tenerlas no se contesta después de golpe."""
    if ag.on and not ag.orders:
        switch_off(ag)
        return True
    return False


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
         "su_web": ag.web or "no te la han dicho", "tono": ag.tone or "cercano, de tú", "enlaces": [f"{i}. {x['n']}: {x['u']}" for i, x in enumerate(ag.links, 1)], "me_falta_saber": [f"{i}. {x}" for i, x in enumerate(ag.asks, 1)],
         "cuentas": [f"{i}. {AU.shown(a)} ({official.LABELS[a.platform]}): {'contesto' if a.id in on else 'no contesto'}" for i, a in enumerate(AU.client_accounts(ag.campaign_id), 1)],
         "contesto_comentarios": yes(ag.comments), "escribo_privados": yes(ag.dms), "robot": yes(ag.robot),
         "modelo": f"Claude {social_ia.model(ag.ai_model)['model']}. Lo cambia el equipo en el desplegable de debajo de este chat, no tú",
         "horario_en_publico": f"{ag.hour_from}-{ag.hour_to}", "respuestas_publicas_al_dia_por_cuenta": ag.day_limit, "minutos_entre_respuestas_publicas": f"al azar, de {ag.gap_from} a {ag.gap_to}",
         "numeros": {"hoy": row(AU.numbers(ids, day_start(now))), "ultimos_7_dias": since(7), "ultimos_30_dias": since(30)},
         "videos_de_30_dias": [{"video": v.get("title") or v["url"] or v["media"], "red": official.LABELS[v["platform"]], **row(v)} for v in AU.numbers(ids, media=True)[:10]],
         "lo_ultimo": [{"dijo": safe(e.text, 160), "contesté": safe(e.reply_text or e.dm_text, 200), "nota": e.note or ""} for e in
                       AutoEvent.query.filter(AutoEvent.agent_id == ag.id, AutoEvent.person != "").order_by(AutoEvent.id.desc()).limit(12)],
         "espera_al_equipo": [{"dijo": safe(e.text, 160), "por_qué": e.note or ""} for e in AU.cases(ids).limit(8)],
         "problemas": troubles(ag, now),
         "contar_reservas_de_su_web": f"En clipprofit.es, en GoHighLevel y si su calendario de Calendly o GoHighLevel está dentro de su web se cuentan solas. Si no, hay que pegar en la página una "
                                      f"etiqueta script con src=\"{A.BASE_URL}/static/reserva.js\" y defer. Si al reservar se va a una página de gracias, en esa va la misma con data-reserva. "
                                      "Guarda el código del enlace hasta que se cierra la pestaña: el cliente tiene que decirlo en su aviso de cookies."}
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
    """Aplica lo que ha entendido la IA, con sus límites: (lo cambiado, lo que no se ha podido, ¿hay que leer su web?, [lo que hay que probar]).
    said: lo que ha escrito el equipo; una dirección solo vale si está ahí, no si la IA la saca de otro sitio."""
    now, done, bad, read, tries, go = now or datetime.utcnow(), [], [], False, [], False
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
            go = False
        elif what == "seguir":
            go = True                                                                            # al final: las instrucciones pueden venir en el mismo mensaje
        elif what == "horario":
            m = re.fullmatch(r"(\d{1,2})(?::00)?\s*[-a]\s*(\d{1,2})(?::00)?", val)
            if not m or int(m[1]) > 23 or not 1 <= int(m[2]) <= 24 or m[1] == m[2]:
                bad.append("Dime de qué hora a qué hora.")
                continue
            ag.hour_from, ag.hour_to = int(m[1]), int(m[2])
            done.append(f"En público, de {ag.hour_from}:00 a {ag.hour_to}:00")
        elif what == "max_dia" and n:
            ag.day_limit = min(max(n, 1), DAY_TOP)
            done.append(f"Como mucho {ag.day_limit} respuestas públicas al día en cada cuenta")
        elif what == "minutos":
            m = re.fullmatch(r"(\d{1,3})\s*(?:-|a|y)\s*(\d{1,3})", val)
            if not m and not n:
                bad.append("Dime de cuántos a cuántos minutos.")
                continue
            a, b = sorted((int(m[1]), int(m[2]))) if m else (n // 2, n + n // 2)     # un solo número: al azar alrededor de él
            ag.gap_from = min(max(a, GAP_LOW), 240)
            ag.gap_to = min(max(b, ag.gap_from + 2), 360)                            # nunca siempre lo mismo
            done.append(f"Entre respuestas públicas, de {ag.gap_from} a {ag.gap_to} minutos al azar")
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
            read = True
        elif what == "probar" and val:
            tries.append((val, "privado" if "priv" in str(c.get("para") or "").lower() else "comentario"))
    ag.knows = [x for i, x in enumerate(facts) if i not in drop["datos"]]
    ag.orders = [x for i, x in enumerate(orders) if i not in drop["ordenes"]]
    ag.links = [x for i, x in enumerate(links) if i not in drop["enlaces"]]
    ag.asks = [x for i, x in enumerate(ag.asks) if i not in drop["faltan"]]
    if go:
        why = ("Antes necesito las instrucciones." if not ag.orders else missing(ag)) if ag.on_at or not ag.orders else "La primera vez me tienes que encender tú, con el interruptor de «Mensajes»."
        if why:
            bad.append(why)
        else:
            if ag.on:
                ag.stop_until = None
            else:
                switch_on(ag)
            done.append("Trabajando")
    if silenced(ag):
        done.append("Parado: me he quedado sin instrucciones")
    return done, list(dict.fromkeys(bad)), read, tries[:3]


def snapshot(ag):
    return json.dumps({k: v.isoformat() if isinstance(v := getattr(ag, k), datetime) else v for k in KEEP}, ensure_ascii=False)


def would(ag, text, kind, talk=(), last=(), at=None, caption=""):
    """Lo que contestaría de verdad, sin mandar nada: (lo que ha escrito la IA, cómo firma la cuenta). talk: lo hablado antes en un privado;
    last: lo que ya ha contestado en público; at y caption: la cuenta (red, nombre) y el vídeo, si es un mensaje de verdad.
    Sin cuenta conectada hace como si la hubiera."""
    acc = at or next(((a.platform, a.handle) for a in AU.accounts(ag, "message" if kind == "privado" else "comment") or AU.accounts(ag)), None)
    platform, handle = acc or ("instagram", "cliente")
    ask = dict(kind=kind, platform=platform, handle=handle, client=ag.campaign.artist, know=AU.know(ag), text=text, talk=[*talk, {"mine": False, "text": text}], last=list(last), caption=caption,
               can_dm=kind == "comentario" and (AU.can_dm(ag, platform, handle) if acc else bool(ag.dms)))
    signed = AU.called(platform, handle)
    db.session.commit()
    return social_ia.write(**ask), signed


def attempt(ag, text, kind):
    """«¿Qué dirías si…?», desde el chat."""
    got, _signed = would(ag, text, kind)
    if got["do"] == "callar":
        return f"Si dicen «{text}», no contestaría."
    out = f"Si dicen «{text}», contestaría: «{nice(got['text'])}»" if got["text"] else f"Si dicen «{text}», no mandaría nada."
    if got["dm"]:
        out += f"\nY por privado: «{nice(got['dm'])}»"
    return out + (f"\nY te lo pasaría a ti: {got['why']}" if got["do"] == "equipo" else "")


def rehearse(ag, text, kind, talk=(), last=None, at=None, caption="", name=None, told=None):
    """«Probar»: lo mismo que vería esa persona, sin mandar ni guardar nada. talk: lo de antes, [{mine, text}].
    Lo demás, solo si es un mensaje de verdad (social_inbox): name pone el nombre y told es si ya sabe que quien contesta es automático."""
    if not (ag.dms if kind == "privado" else ag.comments):
        return {"do": "callar", "text": "", "dm": "", "why": f"Ahora mismo tengo apagado contestar {'privados' if kind == 'privado' else 'comentarios'}. Se cambia en «Hablar»."}
    mine = [m["text"] for m in talk if m["mine"]]
    got, signed = would(ag, text, kind, talk if kind == "privado" else (), () if kind == "privado" else mine[-5:] if last is None else last, at, caption)
    names = dict(enumerate((x["n"] for x in ag.links), 1))
    say = lambda s: (name or (lambda x: x.replace("{nombre}", "[nombre]")))(re.sub(r"\{enlace(\d*)\}", lambda m: f"[enlace: {names.get(int(m[1] or 1), 'su web')}]", s))
    out, dm = say(got["text"]), say(got["dm"])
    if out:
        out = AU.as_reply(ag, out) if kind == "comentario" else out if (bool(mine) if told is None else told) else AU.as_first(signed, out)
    return {"do": got["do"], "text": out, "dm": AU.as_after(signed, dm) if dm else "", "why": got["why"]}


def chat(ag, n):
    """Lo último que se ha hablado con él, de lo más antiguo a lo más nuevo. No se enseña lo que ya no vale: los resúmenes de lo que leía y lo del botón «Encender», que ya no está aquí."""
    return AgentMsg.query.filter(AgentMsg.agent_id == ag.id, ~AgentMsg.text.like("He leído %Me quedo con %"), ~AgentMsg.text.like("%botón «Encender»%")).order_by(AgentMsg.id.desc()).limit(n).all()[::-1]


def say(ag, text, now=None, kept=""):
    """El equipo le dice algo. kept: lo que se guarda en el chat en vez de text, si dentro va lo que ha escrito una persona de verdad (sus textos se borran
    a los 90 días y nada de lo que ponga vale como orden ni como enlace). Se guarda la pregunta, la respuesta, lo que ha cambiado y cómo estaba antes. Devuelve (lo que dice, [lo que ha cambiado]).
    Lanza IAError si no ha podido."""
    past = chat(ag, 12)
    history, sit, client, ai = [{"mine": m.mine, "text": m.text} for m in past], situation(ag, now), ag.campaign.artist, ag.ai_model or ""
    recent = " ".join([m.text for m in past if m.mine][-3:] + [kept or text])
    db.session.commit()                                                                   # la base de datos queda libre mientras piensa
    got = social_ia.talk(client, sit, history, text, ai=ai)
    db.session.refresh(ag)
    before = snapshot(ag)
    done, bad, read, tries = apply(ag, got["changes"], recent, now)
    reply = [got["say"]] if got["say"] and not (bad and not done) else []
    reply += bad
    db.session.add(AgentMsg(agent_id=ag.id, mine=True, text=kept or text, user_id=current_user.id if current_user else None))
    db.session.flush()
    msg = AgentMsg(agent_id=ag.id, mine=False, text="\n".join(reply) or "Hecho.", done="\n".join(done), before=before if done else "")
    db.session.add(msg)
    if done:
        audit("agente_orden", f"{client} · {'; '.join(done)}"[:300])
    db.session.commit()
    mid = msg.id
    if tries:
        try:
            shown = "\n".join(attempt(ag, t, k) for t, k in tries) if ag.orders else "Para enseñarte qué contestaría necesito antes las instrucciones."
        except social_ia.IAError as e:
            shown = str(e)
        msg = db.session.get(AgentMsg, mid)
        msg.text += "\n" + shown
        db.session.commit()
    if read:
        why = start(ag)
        if why:
            db.session.get(AgentMsg, mid).text += "\n" + why
            db.session.commit()
    return db.session.get(AgentMsg, mid).text, done


def undo(ag):
    """Deja al agente como estaba antes del último cambio. Devuelve False si no hay nada que deshacer."""
    msg = AgentMsg.query.filter(AgentMsg.agent_id == ag.id, AgentMsg.before != "").order_by(AgentMsg.id.desc()).first()
    if not msg:
        return False
    was_on = ag.on
    for k, v in json.loads(msg.before).items():
        if k in KEEP:
            setattr(ag, k, datetime.fromisoformat(v) if k == "stop_until" and v else v)
    ag.on = bool(ag.on and ag.orders)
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
    """De vuelta a donde se ha pulsado: el interruptor también está en «Mensajes»."""
    if request.form.get("volver") == "mensajes":
        keep = {k: request.form.get(k) for k in ("red", "ver") if (request.form.get(k) or "").isalpha()}
        return redirect(url_for("admin_autos", cliente=cid, **keep))
    return redirect(url_for("admin_agent", cliente=cid))


def nice(s):
    """Un texto del agente para leerlo aquí: los huecos y los enlaces de cada persona, en claro."""
    return re.sub(r"\{enlace\d*\}|https?://\S+/r/[a-z0-9]{10}(?:/\d+)?", "[enlace]", (s or "").replace("{nombre}", "[nombre]"))


@app.route("/admin/respuestas/ia")
@admin_required
@test_panel_only
def admin_agent():
    plans = A.dist_plans_q().order_by(Campaign.artist).all()
    ensure()                                                           # un cliente recién dado de alta ya sale con el suyo
    agents = {a.campaign_id: a for a in AutoAgent.query.filter(AutoAgent.campaign_id.in_([p.id for p in plans] or [0]))}
    cli = request.args.get("cliente", type=int)
    if all(p.id != cli for p in plans):                                # sin elegir: el que esté trabajando o el primero con cuentas donde contestar
        cli = next((p.id for p in plans if agents[p.id].on), None) or next((p.id for p in plans if AU.accounts(agents[p.id])), plans[0].id if plans else None)
    camp, ag = next((p for p in plans if p.id == cli), None), agents.get(cli)
    if ag:
        unstick(ag)
    base = dict(plans=plans, cli=cli, camp=camp, ag=ag, view="probar" if request.args.get("ver") == "probar" else "hablar", models=social_ia.MODELS, model=social_ia.model_key(ag.ai_model if ag else ""))
    if not camp:
        return render_template("admin/autos.html", **base)
    msgs = chat(ag, 40)
    text, going = doing(ag)
    if not going and msgs and msgs[-1].created_at > datetime.utcnow() - timedelta(minutes=10):      # en mitad de la conversación no se repite
        text = ""
    return render_template("admin/autos.html", **base, msgs=msgs, doing=text, going=going, last_change=next((m.id for m in reversed(msgs) if m.before), None))


@app.route("/admin/respuestas/agente/<int:aid>/hablar", methods=["POST"])
@admin_required
@test_panel_only
def admin_agent_talk(aid):
    ag, text = agent_or_404(aid), (request.form.get("texto") or "").strip()[:MAX_SAID]
    why = ("Escríbele algo." if not text else "Está leyendo su web. Espera a que termine." if ag.busy else social_ia.blocked()
           or ("" if A._traffic_allowed(f"agente:{current_user.id}", 80) else ASK_MANY))
    if not why:
        try:
            say(ag, text)
        except social_ia.IAError as e:
            db.session.rollback()
            why = str(e)
    return jsonify(ok=not why, error=why)


def _thread(raw):
    """Lo hablado en una prueba, que guarda el navegador: [{mine, text}]."""
    try:
        rows = json.loads(raw or "[]")
    except ValueError:
        rows = []
    return [{"mine": bool(m.get("mine")), "text": str(m.get("text") or "")[:900]} for m in rows if isinstance(m, dict)][-14:] if isinstance(rows, list) else []


def try_out(ag, kind, text, run, real=False):
    """Lo común de «Probar», aquí y en cada mensaje de verdad: mira si se puede, prueba (run) o corrige, y lo cuenta. Una corrección se le dice
    como en «Hablar» y se queda como instrucción."""
    form, fix = request.form, request.form.get("act") == "corregir"
    better, bad = (form.get("bien") or "").strip()[:2000], (form.get("mal") or "").strip()[:900]
    why = ("Escríbele algo." if not text or fix and not better else "Está leyendo su web. Espera a que termine." if ag.busy
           else f"Antes necesita las instrucciones. Dáselas en «{'Hablar con el agente' if real else 'Hablar'}»." if not ag.orders else social_ia.blocked()
           or ("" if A._traffic_allowed(f"prueba:{current_user.id}", 120) else ASK_MANY))
    got = {}
    if not why:
        try:
            if fix:
                quote = lambda s: " ".join(re.sub("[«»<>]", " ", s).split())
                said, done = say(ag, f"He hecho una prueba. {'Por privado' if kind == 'privado' else 'En un comentario'} te dicen: «{quote(text)}»\n"
                                     f"Has contestado: «{quote(bad) or 'nada'}»\nCorrección: {better}\nApúntalo para todas las parecidas. Yo lo vuelvo a probar ahora.",
                                 kept=f"Corrección al probar un {'mensaje privado' if kind == 'privado' else 'comentario'} de verdad: {better}" if real else "")
                got = {"text": said, "done": done}
            else:
                got = run()
        except social_ia.IAError as e:
            db.session.rollback()
            why = str(e)
    return jsonify(ok=not why, error=why, **got)


@app.route("/admin/respuestas/agente/<int:aid>/probar", methods=["POST"])
@admin_required
@test_panel_only
def admin_agent_try(aid):
    """Probar al agente escribiéndole como un seguidor, sin mandar nada a nadie."""
    ag, form = agent_or_404(aid), request.form
    text, kind = (form.get("texto") or "").strip()[:600], "privado" if form.get("tipo") == "privado" else "comentario"
    return try_out(ag, kind, text, lambda: rehearse(ag, text, kind, _thread(form.get("hilo"))))


@app.route("/admin/respuestas/agente/<int:aid>/accion", methods=["POST"])
@admin_required
@test_panel_only
def admin_agent_act(aid):
    ag, act = agent_or_404(aid), request.form.get("act")
    camp, why = ag.campaign, ""
    if act == "encender":
        why = "Está leyendo su web. Espera a que termine." if ag.busy else missing(ag)
        if not why:
            switch_on(ag)
            flash("Encendido: contesta a lo que escriban desde ahora.", "ok")
    elif act == "parar":
        switch_off(ag)
        ag.stop_until = None
        flash("Parado. Ya no contesta a nadie.", "ok")
    elif act == "seguir":
        ag.stop_until = None
    elif act == "deshacer":
        why = "" if undo(ag) else "No hay nada que deshacer."
    elif act == "modelo":                                              # desde el chat, sin recargar la página
        ag.ai_model = request.form.get("modelo") if request.form.get("modelo") in social_ia.MODELS else abort(400)
        audit("agente_modelo", f"{camp.artist} · {social_ia.model(ag.ai_model)['model']}")
        db.session.commit()
        return jsonify(ok=True, name=social_ia.model(ag.ai_model)["model"])
    else:
        abort(400)
    if why:
        flash(why, "error")
    else:
        audit("agente_" + act, camp.artist)
    db.session.commit()
    A._ttl.pop("auto_alerts", None)
    return home(camp.id)

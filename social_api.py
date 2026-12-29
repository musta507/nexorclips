"""Leer y contestar comentarios y mensajes con las APIs oficiales de cada red (28 dic, Felipe: «un ManyChat propio»).

Aquí solo se habla con las redes: nada de base de datos ni de páginas. Lo usan social.py y social_auto.py.
"""
import json
import re
from datetime import datetime, timezone

import requests

import official
from official import ApiError, FB_GRAPH, _ig, ig_via_fb

TIMEOUT = official.TIMEOUT
YT = "https://www.googleapis.com/youtube/v3"

# Permisos de más que hacen falta para contestar (los de leer están en official.SCOPES)
COMMENT = {"instagram": ("instagram_manage_comments",), "facebook": ("pages_manage_engagement", "pages_read_user_content"),
           "youtube": ("https://www.googleapis.com/auth/youtube.force-ssl",), "tiktok": None}
MESSAGE = {"instagram": ("instagram_manage_messages", "pages_messaging"), "facebook": ("pages_messaging",), "youtube": None, "tiktok": None}
# Con el inicio de sesión propio de Instagram los permisos se llaman de otra manera
IG_LOGIN = {"instagram_manage_comments": "instagram_business_manage_comments",
            "instagram_manage_messages": "instagram_business_manage_messages", "pages_messaging": None}


def _names(table, platform):
    need = table.get(platform)
    if need is None:
        return None
    if platform == "instagram" and not ig_via_fb():
        return tuple(x for x in (IG_LOGIN.get(n, n) for n in need) if x)
    return need


def extra_scopes(platform):
    """Los permisos que se añaden a los de leer cuando se pide también contestar."""
    out = []
    for table in (COMMENT, MESSAGE):
        out += [n for n in _names(table, platform) or () if n not in out]
    return out


def can(what, platform, scopes):
    """¿Deja esta conexión contestar comentarios / escribir? «scopes»: los permisos que se dieron al conectar."""
    need = _names({"comment": COMMENT, "message": MESSAGE}[what], platform)
    return need is not None and bool(need) and set(need) <= set(scopes or ())


# ---------------------------------------------------------------- comentarios y mensajes privados
class SocialError(ApiError):
    """Fallo de una red con su número, para saber qué hacer (parar, saltar a esa persona o seguir)."""

    def __init__(self, msg, code=0, sub=0):
        super().__init__(msg)
        self.code, self.sub = code, sub


def _talk(resp, what):
    """Como _check, pero guardando el número del error."""
    if resp.status_code < 400:
        try:
            return resp.json()
        except ValueError as e:
            raise SocialError(f"{what}: respuesta no válida") from e
    try:
        err = (resp.json() or {}).get("error") or {}
    except ValueError:
        err = {}
    if not isinstance(err, dict):
        err = {"message": str(err)}
    why = (err.get("errors") or [{}])[0].get("reason") if isinstance(err.get("errors"), list) else ""
    raise SocialError(f"{what}: {why or err.get('error_user_msg') or err.get('message') or resp.status_code}"[:300],
                      int(err.get("code") or resp.status_code or 0), int(err.get("error_subcode") or 0))


def trouble(e):
    """Qué clase de fallo es: «spam» (la red avisa de abuso: se para un día), «ritmo» (demasiadas peticiones: se para un rato),
    «cerrado» (a esa persona ya no se le puede contestar: se salta), «permiso» (esa cuenta no deja) u «otro»."""
    code, sub, s = getattr(e, "code", 0), getattr(e, "sub", 0), str(e).lower()
    if code == 368 or "spam" in s or "temporarily blocked" in s:
        return "spam"
    if code in (4, 17, 32, 613, 80002, 80006, 429) or "quotaexceeded" in s or "ratelimit" in s:
        return "ritmo"
    if code == 10900 or sub in (2534022, 2534025, 2018278, 2534037, 2018028) or "commentsdisabled" in s or code == 551:
        return "cerrado"
    if code in (3, 10, 190, 200, 230, 401, 403) or sub == 2534041:
        return "permiso"
    return "otro"


def _when(s):
    """La hora de un comentario o mensaje, en UTC."""
    s = (s or "").replace("Z", "+00:00")
    if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
        s = s[:-2] + ":" + s[-2:]
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def profile(platform, access, account):
    """Lo que la cuenta dice de sí misma en su perfil: (texto, web)."""
    base, node, token = _ig(access) if platform == "instagram" else (FB_GRAPH, account, access)
    d = _talk(requests.get(f"{base}/{node}", timeout=TIMEOUT, params={
        "fields": "biography,website" if platform == "instagram" else "about,description,website", "access_token": token}), official.LABELS[platform])
    text = "\n".join(dict.fromkeys(d[k].strip() for k in ("biography", "about", "description") if d.get(k)))
    return text, next(iter((d.get("website") or "").replace(",", " ").split()), "")


def face(platform, access, person, who="", wrote=False):
    """El enlace a la foto de perfil de quien escribe; vacío si la red no la da. Solo lee.
    Las dos la dan de quien ha escrito por privado (wrote); Instagram, además, de las cuentas profesionales, y Facebook, de quien dice quién es."""
    if platform not in ("facebook", "instagram"):
        return ""
    base, node, token = _ig(access) if platform == "instagram" else (FB_GRAPH, "", access)
    if wrote and person.isdigit():
        try:
            pic = _talk(requests.get(f"{base}/{person}", timeout=TIMEOUT, params={"fields": "profile_pic", "access_token": token}),
                        official.LABELS[platform]).get("profile_pic")
        except SocialError as e:
            if trouble(e) in ("spam", "ritmo"):
                raise
            pic = ""
        if pic:
            return pic
    if platform == "facebook":
        if not person.isdigit():
            return ""
        d = _talk(requests.get(f"{FB_GRAPH}/{person}/picture", timeout=TIMEOUT, params={"redirect": "false", "width": 160, "access_token": access}), "Facebook")
        d = d.get("data") or {}
        return "" if d.get("is_silhouette") else d.get("url") or ""
    if not access.startswith(official.IG_VIA_FB) or not re.fullmatch(r"[A-Za-z0-9._]{1,30}", who or ""):
        return ""
    d = _talk(requests.get(f"{base}/{node}", timeout=TIMEOUT, params={
        "fields": f"business_discovery.username({who}){{profile_picture_url}}", "access_token": token}), "Instagram")
    return (d.get("business_discovery") or {}).get("profile_picture_url") or ""


def recent_comments(platform, access, account, handle):
    """Los últimos comentarios de los vídeos recientes de una cuenta, con una sola petición.
    [{id, text, at, person, who, media, url, caption, done, talk, parent}]; done: la cuenta ya ha contestado a ese comentario;
    talk: sus respuestas [{id, text, at, mine, who}]; parent: el comentario al que contesta, si es una respuesta."""
    me, out = (handle or "").lower(), []
    if platform == "instagram":
        base, node, token = _ig(access)
        d = _talk(requests.get(f"{base}/{node}/media", timeout=TIMEOUT, params={
            "fields": "id,permalink,caption,comments.limit(50){id,text,timestamp,username,from,replies.limit(10){id,text,timestamp,username}}", "limit": 25,
            "access_token": token}), "Instagram")
        for m in d.get("data") or []:
            for c in (m.get("comments") or {}).get("data") or []:
                who = c.get("username") or (c.get("from") or {}).get("username") or ""
                if who.lower() == me:
                    continue
                said = (c.get("replies") or {}).get("data") or []
                out.append({"id": c["id"], "text": c.get("text") or "", "at": _when(c.get("timestamp")), "who": who,
                            "person": str((c.get("from") or {}).get("id") or who), "media": m["id"], "url": m.get("permalink") or "", "caption": m.get("caption") or "",
                            "done": any((r.get("username") or "").lower() == me for r in said), "parent": "",
                            "talk": [{"id": r["id"], "text": r.get("text") or "", "at": _when(r["timestamp"]), "mine": (r.get("username") or "").lower() == me,
                                      "who": r.get("username") or ""} for r in said if r.get("id") and _when(r.get("timestamp"))]})
    elif platform == "facebook":
        d = _talk(requests.get(f"{FB_GRAPH}/{account}/video_reels", timeout=TIMEOUT, params={
            "fields": "id,permalink_url,description,comments.limit(50).filter(stream).order(reverse_chronological){id,message,from,created_time,parent}",
            "limit": 25, "access_token": access}), "Facebook")
        for m in d.get("data") or []:
            rows = (m.get("comments") or {}).get("data") or []
            mine = {(c.get("parent") or {}).get("id") for c in rows if str((c.get("from") or {}).get("id")) == str(account)}
            link = m.get("permalink_url") or ""
            for c in rows:
                f = c.get("from") or {}
                # Facebook esconde a menudo quién escribe: una respuesta sin autor puede ser de la propia página, así que no se toca
                if str(f.get("id")) == str(account) or c.get("parent") and not f.get("id"):
                    continue
                out.append({"id": c["id"], "text": c.get("message") or "", "at": _when(c.get("created_time")), "who": f.get("name") or "",
                            "person": str(f.get("id") or ""), "media": m["id"], "done": c["id"] in mine, "caption": m.get("description") or "",
                            "parent": str((c.get("parent") or {}).get("id") or ""),
                            "talk": [{"id": r["id"], "text": r.get("message") or "", "at": _when(r["created_time"]), "who": (r.get("from") or {}).get("name") or "",
                                      "mine": str((r.get("from") or {}).get("id")) == str(account)} for r in rows
                                     if (r.get("parent") or {}).get("id") == c["id"] and _when(r.get("created_time"))],
                            "url": "https://www.facebook.com" + link if link.startswith("/") else link})
    elif platform == "youtube":
        d = _talk(requests.get(f"{YT}/commentThreads", timeout=TIMEOUT, headers={"Authorization": f"Bearer {access}"}, params={
            "part": "snippet", "allThreadsRelatedToChannelId": account, "order": "time", "maxResults": 50, "textFormat": "plainText"}), "YouTube")
        for t in d.get("items") or []:
            sn = t.get("snippet") or {}
            c = (sn.get("topLevelComment") or {})
            s = c.get("snippet") or {}
            who = (s.get("authorChannelId") or {}).get("value") or ""
            if who == account or not sn.get("videoId"):
                continue
            out.append({"id": c.get("id") or t["id"], "text": s.get("textOriginal") or "", "at": _when(s.get("publishedAt")), "person": who,
                        "who": (s.get("authorDisplayName") or "").lstrip("@"), "media": sn["videoId"], "done": bool(sn.get("totalReplyCount")),
                        "url": f"https://www.youtube.com/shorts/{sn['videoId']}"})
    return [c for c in out if c["at"]]


def _chats(platform, access, account, handle, messages, **more):
    """Conversaciones recientes: [(persona, nombre, [{id, text, at, mine}] de la más antigua a la más nueva)]."""
    base, _node, token = _ig(access) if platform == "instagram" else (FB_GRAPH, account, access)
    q = {"fields": f"id,updated_time,messages.limit({messages}){{id,created_time,from,to,message}}", "limit": 25, "access_token": token, **more}
    if platform == "instagram":
        q["platform"] = "instagram"
    d = _talk(requests.get(f"{base}/me/conversations", params=q, timeout=TIMEOUT), official.LABELS[platform])
    ours = lambda f: str(f.get("id") or "") == str(account) or bool(handle) and (f.get("username") or "").lower() == handle.lower()
    out = []
    for c in d.get("data") or []:
        rows, person, who = [], "", ""
        for m in (c.get("messages") or {}).get("data") or []:
            f, at = m.get("from") or {}, _when(m.get("created_time"))
            if not m.get("id") or not f.get("id") or not at:
                continue
            other = ((m.get("to") or {}).get("data") or [{}])[0] if ours(f) else f
            if other.get("id") and not person:
                person, who = str(other["id"]), other.get("username") or other.get("name") or ""
            rows.append({"id": m["id"], "text": m.get("message") or "", "at": at, "mine": ours(f)})
        if rows and person:
            rows.sort(key=lambda m: m["at"])
            out.append((person, who, rows))
    return out


def threads(platform, access, account, handle, messages=10):
    """Las conversaciones privadas recientes con sus últimos mensajes: [(persona, nombre, [{id, text, at, mine}])]."""
    return _chats(platform, access, account, handle, messages)


def inbox(platform, access, account, handle):
    """El último mensaje de cada conversación reciente, si lo ha escrito la otra persona: [{id, text, at, person, who}]."""
    return [{"id": r[-1]["id"], "text": r[-1]["text"], "at": r[-1]["at"], "person": p, "who": w, "media": "", "url": "", "done": False}
            for p, w, r in _chats(platform, access, account, handle, 1) if not r[-1]["mine"]]


def chats(platform, access, account, handle):
    """Las conversaciones recientes, las haya cerrado quien las haya cerrado: [{person, who, at}]."""
    return [{"person": p, "who": w, "at": r[-1]["at"]} for p, w, r in _chats(platform, access, account, handle, 1)]


def talk(platform, access, account, handle, person, messages=12):
    """La conversación con una persona, de lo más antiguo a lo más nuevo: [{id, text, at, mine}]."""
    for p, _w, rows in _chats(platform, access, account, handle, messages, user_id=person):
        if p == str(person):
            return rows
    return []


def reply(platform, access, comment_id, text):
    """Contesta en público a un comentario. Devuelve el número de la respuesta."""
    if platform == "instagram":
        base, _node, token = _ig(access)
        return str(_talk(requests.post(f"{base}/{comment_id}/replies", data={"message": text, "access_token": token}, timeout=TIMEOUT), "Instagram").get("id", ""))
    if platform == "facebook":
        return str(_talk(requests.post(f"{FB_GRAPH}/{comment_id}/comments", data={"message": text, "access_token": access}, timeout=TIMEOUT), "Facebook").get("id", ""))
    d = _talk(requests.post(f"{YT}/comments", params={"part": "snippet"}, timeout=TIMEOUT,
                            data=json.dumps({"snippet": {"parentId": comment_id, "textOriginal": text}}).encode(),
                            headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json; charset=UTF-8"}), "YouTube")
    return str(d.get("id", ""))


def message(platform, access, text, comment_id="", person=""):
    """Un mensaje privado: a quien escribió un comentario (comment_id) o a quien ya ha escrito por privado (person)."""
    base, _node, token = _ig(access) if platform == "instagram" else (FB_GRAPH, "", access)
    to = {"comment_id": comment_id} if comment_id else {"id": person}
    d = _talk(requests.post(f"{base}/me/messages", params={"access_token": token}, timeout=TIMEOUT,
                            json={"recipient": to, "message": {"text": text}, **({} if comment_id else {"messaging_type": "RESPONSE"})}),
              official.LABELS[platform])
    return str(d.get("message_id", ""))

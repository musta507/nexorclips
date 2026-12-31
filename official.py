"""APIs oficiales de TikTok, Instagram, YouTube y Facebook (páginas) (cambio 87).

Cuando el clipper conecta su cuenta (OAuth), la web lee sus vídeos, sus cifras y los datos de su audiencia
(país, edad y sexo) directamente de cada red, sin Apify. Si no hay permisos o algo falla, se sigue usando Apify.

Todo lo que se devuelve de un vídeo tiene la misma forma que lo que da Apify (views.py → parse_item):
{url, vid, author, views, likes, comments, shares, posted_at, thumb, caption, avatar}.
Las funciones no tocan la base de datos: app.py guarda los tokens (cifrados) y los resultados.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlencode

import requests

TIMEOUT = 20

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
TIKTOK_CLIENT_KEY = os.environ.get("TIKTOK_CLIENT_KEY", "")
TIKTOK_CLIENT_SECRET = os.environ.get("TIKTOK_CLIENT_SECRET", "")
# 20 dic, Mustapha: mientras TikTok revisa la app, cada sandbox admite solo 10 cuentas. Cada sandbox tiene sus claves:
# la 1 en TIKTOK_CLIENT_KEY/SECRET y las demás en TIKTOK_CLIENT_KEY_2/SECRET_2 … _5. El permiso de renovar se guarda
# con «sbN|» delante para saber con qué claves renovarlo; leer vídeos no necesita las claves.
TT_SLOT_MAX = 5
TT_TEST = 9               # la sandbox de probar permisos sin aprobar (31 dic): solo la usa la cuenta de prueba de «Programar»


def tiktok_keys(slot=1):
    """(clave, secreto) de la sandbox «slot»; vacío si no está puesta."""
    if int(slot or 1) <= 1:
        return TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET
    if int(slot) == TT_TEST:
        return os.environ.get("TIKTOK_CLIENT_KEY_TEST", ""), os.environ.get("TIKTOK_CLIENT_SECRET_TEST", "")
    return os.environ.get(f"TIKTOK_CLIENT_KEY_{int(slot)}", ""), os.environ.get(f"TIKTOK_CLIENT_SECRET_{int(slot)}", "")


def tiktok_slots():
    """Las sandbox de TikTok con claves puestas: [1, 2, …]."""
    return [i for i in range(1, TT_SLOT_MAX + 1) if all(tiktok_keys(i))]


def _tt_split(refresh):
    """«sb2|rft…» → (2, «rft…»)."""
    if refresh and refresh.startswith("sb") and "|" in refresh[:5]:
        n, r = refresh[2:].split("|", 1)
        if n.isdigit():
            return int(n), r
    return 1, refresh


def _tt_join(slot, refresh):
    return f"sb{slot}|{refresh}" if refresh and int(slot or 1) > 1 else refresh
INSTAGRAM_APP_ID = os.environ.get("INSTAGRAM_APP_ID", "")
INSTAGRAM_APP_SECRET = os.environ.get("INSTAGRAM_APP_SECRET", "")
FACEBOOK_APP_ID = os.environ.get("FACEBOOK_APP_ID", "")
FACEBOOK_APP_SECRET = os.environ.get("FACEBOOK_APP_SECRET", "")
# «Inicio de sesión con Facebook para empresas» puede pedir una configuración en vez de la lista de permisos
FACEBOOK_CONFIG_ID = os.environ.get("FACEBOOK_CONFIG_ID", "")

IG_GRAPH = "https://graph.instagram.com/v21.0"
FB_GRAPH = "https://graph.facebook.com/v21.0"

# Qué pide cada red (lo que sale en la pantalla de permisos)
SCOPES = {
    "youtube": ["https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/yt-analytics.readonly"],
    "tiktok": ["user.info.basic", "user.info.profile", "user.info.stats", "video.list"],
    "instagram": ["instagram_business_basic", "instagram_business_manage_insights"],
    # Facebook: solo páginas (Meta no deja leer los perfiles personales). Se usa la primera página que el clipper elija.
    "facebook": ["pages_show_list", "pages_read_engagement", "read_insights"],
}
# Instagram entrando con Facebook (las apps de Meta nuevas ya no tienen «inicio de sesión con Instagram», 18 dic):
# la cuenta de Instagram tiene que estar unida a una página de Facebook que administre quien conecta.
IG_FB_SCOPES = ["instagram_basic", "instagram_manage_insights", "pages_show_list", "pages_read_engagement", "business_management"]
IG_VIA_FB = "fbig:"            # así empieza el permiso guardado de un Instagram conectado por Facebook


def ig_via_fb():
    """Instagram se conecta por Facebook si no hay app propia de Instagram (lo normal en las apps de Meta nuevas)."""
    return not (INSTAGRAM_APP_ID and INSTAGRAM_APP_SECRET)


def scopes_for(platform):
    """Los permisos que se piden de verdad a cada red."""
    return IG_FB_SCOPES if platform == "instagram" and ig_via_fb() else SCOPES[platform]


def _ig(access):
    """(dirección de la API, cuenta, permiso) para leer un Instagram, venga por Instagram o por Facebook."""
    if access.startswith(IG_VIA_FB):
        ig_id, token = access[len(IG_VIA_FB):].split(":", 1)
        return FB_GRAPH, ig_id, token
    return IG_GRAPH, "me", access


LABELS = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram", "facebook": "Facebook"}
ENV_NEEDED = {"youtube": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"],
              "tiktok": ["TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"],
              "instagram": ["FACEBOOK_APP_ID", "FACEBOOK_APP_SECRET"] if ig_via_fb() else ["INSTAGRAM_APP_ID", "INSTAGRAM_APP_SECRET"],
              "facebook": ["FACEBOOK_APP_ID", "FACEBOOK_APP_SECRET"]}


class ApiError(Exception):
    """Fallo de una API oficial. `expired` = hay que volver a conectar la cuenta."""
    def __init__(self, msg, expired=False):
        super().__init__(msg)
        self.expired = expired


def configured(platform):
    return {"youtube": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
            "tiktok": bool(TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET),
            "instagram": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET) if ig_via_fb() else True,
            "facebook": bool(FACEBOOK_APP_ID and FACEBOOK_APP_SECRET)}.get(platform, False)


def _ts(v):
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            return datetime.fromtimestamp(int(v), tz=timezone.utc).replace(tzinfo=None)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00").replace("+0000", "+00:00"))
        return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo else d
    except (ValueError, OverflowError, OSError):
        return None


def _int(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _check(resp, what):
    if resp.status_code in (401, 403):
        # el texto de la red dice el motivo exacto (API sin activar, permiso no dado, cuenta sin canal…)
        raise ApiError(f"{what}: permiso caducado o retirado ({resp.status_code}) {resp.text[:300]}", expired=True)
    if resp.status_code >= 400:
        raise ApiError(f"{what}: {resp.status_code} {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError as exc:
        raise ApiError(f"{what}: respuesta no válida") from exc


# ---------------------------------------------------------------- 1) conectar la cuenta (OAuth)
def auth_url(platform, state, redirect_uri, slot=1, extra=()):
    """Adónde mandar al clipper para que dé permiso. «slot»: la sandbox de TikTok. «extra»: permisos para contestar
    (solo cuentas de clientes y solo si están encendidos en Ajustes)."""
    extra = list(extra)
    if platform == "youtube":
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": " ".join(SCOPES["youtube"] + extra), "access_type": "offline", "prompt": "consent",
            "include_granted_scopes": "true", "state": state})
    if platform == "tiktok":
        return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode({
            "client_key": tiktok_keys(slot)[0], "redirect_uri": redirect_uri, "response_type": "code",
            "scope": ",".join(SCOPES["tiktok"] + extra), "state": state})
    if platform == "instagram" and ig_via_fb():
        return _fb_dialog(IG_FB_SCOPES + [x for x in extra if x not in IG_FB_SCOPES], state, redirect_uri)
    if platform == "instagram":
        return "https://www.instagram.com/oauth/authorize?" + urlencode({
            "client_id": INSTAGRAM_APP_ID, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": ",".join(SCOPES["instagram"] + extra), "state": state, "enable_fb_login": "0", "force_authentication": "1"})
    if platform == "facebook":
        return _fb_dialog(SCOPES["facebook"] + extra, state, redirect_uri)
    raise ApiError("Red no soportada")


def _fb_dialog(scopes, state, redirect_uri):
    q = {"client_id": FACEBOOK_APP_ID, "redirect_uri": redirect_uri, "response_type": "code", "state": state}
    if FACEBOOK_CONFIG_ID:                      # en este modo los permisos se eligen en la configuración de Meta, no aquí
        q["config_id"] = FACEBOOK_CONFIG_ID
    else:
        q["scope"] = ",".join(scopes)
    return "https://www.facebook.com/v21.0/dialog/oauth?" + urlencode(q)


def _fb_user_token(code, redirect_uri):
    """Código de la vuelta → permiso largo de la persona en Facebook."""
    d = _check(requests.get(f"{FB_GRAPH}/oauth/access_token", params={
        "client_id": FACEBOOK_APP_ID, "client_secret": FACEBOOK_APP_SECRET, "redirect_uri": redirect_uri, "code": code},
        timeout=TIMEOUT), "Facebook")
    long_ = _check(requests.get(f"{FB_GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": FACEBOOK_APP_ID, "client_secret": FACEBOOK_APP_SECRET,
        "fb_exchange_token": d.get("access_token", "")}, timeout=TIMEOUT), "Facebook")
    return long_.get("access_token", "")


def _fb_granted(user_token, asked):
    """Los permisos que la persona ha dado de verdad (en Facebook se pueden desmarcar). Si no se puede saber, los de leer."""
    try:
        d = _check(requests.get(f"{FB_GRAPH}/me/permissions", params={"access_token": user_token}, timeout=TIMEOUT), "Facebook")
        got = [x["permission"] for x in d.get("data") or [] if x.get("status") == "granted"]
    except (ApiError, requests.RequestException, KeyError, TypeError):
        got = []
    return ",".join(got or asked)


def _ig_from_pages(user_token):
    """Todas las cuentas de Instagram unidas a páginas que administra la persona: [(id de Instagram, permiso de la página)].
    19 dic, Mustapha: con un perfil se conectan todas sus cuentas, no solo la primera."""
    pages = _check(requests.get(f"{FB_GRAPH}/me/accounts", params={
        "fields": "id,name,access_token,instagram_business_account{id,username}", "limit": 100,
        "access_token": user_token}, timeout=TIMEOUT), "Facebook")
    out, seen = [], set()
    for p in pages.get("data") or []:
        ig = p.get("instagram_business_account") or {}
        if ig.get("id") and p.get("access_token") and ig["id"] not in seen:
            seen.add(ig["id"])
            out.append((ig["id"], p["access_token"]))
    if out:
        return out
    if not pages.get("data"):
        raise ApiError("Instagram: esta cuenta de Facebook no administra ninguna página. La cuenta de Instagram tiene que "
                       "estar unida a una página de Facebook que administres.")
    raise ApiError("Instagram: ninguna de tus páginas de Facebook tiene una cuenta de Instagram profesional unida. "
                   "Únela en Instagram → Editar perfil → Página.")


def exchange_code(platform, code, redirect_uri, slot=1):
    """Cambia el código de la vuelta por los tokens. Devuelve {access, refresh, expires_in, refresh_expires_in}."""
    if platform == "youtube":
        d = _check(requests.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code"}, timeout=TIMEOUT), "Google")
        return {"access": d.get("access_token", ""), "refresh": d.get("refresh_token", ""),
                "expires_in": d.get("expires_in"), "scope": d.get("scope", "")}
    if platform == "tiktok":
        d = _check(requests.post("https://open.tiktokapis.com/v2/oauth/token/", data={
            "client_key": tiktok_keys(slot)[0], "client_secret": tiktok_keys(slot)[1], "code": code,
            "grant_type": "authorization_code", "redirect_uri": redirect_uri},
            headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=TIMEOUT), "TikTok")
        if d.get("error"):
            raise ApiError(f"TikTok: {d.get('error_description') or d['error']}")
        return {"access": d.get("access_token", ""), "refresh": _tt_join(slot, d.get("refresh_token", "")),
                "expires_in": d.get("expires_in"), "refresh_expires_in": d.get("refresh_expires_in"), "scope": d.get("scope", ""), "open_id": d.get("open_id", "")}
    if platform == "instagram" and ig_via_fb():
        user_token = _fb_user_token(code, redirect_uri)
        found = _ig_from_pages(user_token)
        granted = _fb_granted(user_token, IG_FB_SCOPES)
        # el permiso de una página sacado de un permiso largo no caduca
        one = [{"access": f"{IG_VIA_FB}{ig_id}:{page_token}", "refresh": "", "expires_in": 60 * 24 * 3600,
                "scope": granted} for ig_id, page_token in found]
        return {**one[0], "extra": one[1:]}               # «extra»: las demás cuentas del mismo perfil
    if platform == "instagram":
        d = _check(requests.post("https://api.instagram.com/oauth/access_token", data={
            "client_id": INSTAGRAM_APP_ID, "client_secret": INSTAGRAM_APP_SECRET, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri, "code": code}, timeout=TIMEOUT), "Instagram")
        short = d.get("access_token") or ((d.get("data") or [{}])[0].get("access_token"))
        long_ = _check(requests.get("https://graph.instagram.com/access_token", params={
            "grant_type": "ig_exchange_token", "client_secret": INSTAGRAM_APP_SECRET, "access_token": short},
            timeout=TIMEOUT), "Instagram")
        # Instagram no tiene «refresh token»: el token largo (60 días) se renueva a sí mismo
        perms = d.get("permissions") or ((d.get("data") or [{}])[0].get("permissions")) or ""
        return {"access": long_.get("access_token", ""), "refresh": "", "expires_in": long_.get("expires_in"),
                "scope": ",".join(perms) if isinstance(perms, list) else str(perms)}
    if platform == "facebook":
        user_token = _fb_user_token(code, redirect_uri)
        pages = _check(requests.get(f"{FB_GRAPH}/me/accounts", params={
            "fields": "id,name,access_token", "limit": 100, "access_token": user_token},
            timeout=TIMEOUT), "Facebook")
        found = [p for p in pages.get("data") or [] if p.get("access_token")]
        if not found:
            raise ApiError("Facebook: esta cuenta no tiene ninguna página (los perfiles personales no se pueden leer)")
        # el token de una página sacado de un token largo no caduca: se guarda ese. Todas las páginas del perfil (19 dic)
        granted = _fb_granted(user_token, SCOPES["facebook"])
        one = [{"access": p["access_token"], "refresh": "", "expires_in": 60 * 24 * 3600, "scope": granted,
                "page_id": p.get("id", "")} for p in found]
        return {**one[0], "extra": one[1:]}
    raise ApiError("Red no soportada")


def refresh_token(platform, refresh, access=""):
    """Renueva el token antes de que caduque. Devuelve lo mismo que exchange_code."""
    if platform == "youtube":
        d = _check(requests.post("https://oauth2.googleapis.com/token", data={
            "client_id": GOOGLE_CLIENT_ID, "client_secret": GOOGLE_CLIENT_SECRET, "refresh_token": refresh,
            "grant_type": "refresh_token"}, timeout=TIMEOUT), "Google")
        return {"access": d.get("access_token", ""), "refresh": refresh, "expires_in": d.get("expires_in")}
    if platform == "tiktok":
        slot, raw = _tt_split(refresh)
        key, secret = tiktok_keys(slot)
        d = _check(requests.post("https://open.tiktokapis.com/v2/oauth/token/", data={
            "client_key": key, "client_secret": secret, "grant_type": "refresh_token",
            "refresh_token": raw}, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=TIMEOUT), "TikTok")
        if d.get("error"):
            raise ApiError(f"TikTok: {d.get('error_description') or d['error']}", expired=True)
        return {"access": d.get("access_token", ""), "refresh": _tt_join(slot, d.get("refresh_token") or raw),
                "expires_in": d.get("expires_in"), "refresh_expires_in": d.get("refresh_expires_in")}
    if platform == "instagram" and access.startswith(IG_VIA_FB):    # permiso de página: no caduca, se comprueba
        base, node, token = _ig(access)
        _check(requests.get(f"{base}/{node}", params={"fields": "id", "access_token": token}, timeout=TIMEOUT), "Instagram")
        return {"access": access, "refresh": "", "expires_in": 60 * 24 * 3600}
    if platform == "instagram":
        d = _check(requests.get("https://graph.instagram.com/refresh_access_token", params={
            "grant_type": "ig_refresh_token", "access_token": access}, timeout=TIMEOUT), "Instagram")
        return {"access": d.get("access_token", access), "refresh": "", "expires_in": d.get("expires_in")}
    if platform == "facebook":                    # el token de la página no caduca: se comprueba que sigue valiendo
        _check(requests.get(f"{FB_GRAPH}/me", params={"fields": "id", "access_token": access}, timeout=TIMEOUT), "Facebook")
        return {"access": access, "refresh": "", "expires_in": 60 * 24 * 3600}
    raise ApiError("Red no soportada")


# ---------------------------------------------------------------- 2) quién es (para comprobar que la cuenta es la suya)
def profile(platform, access):
    """{handle, name, avatar, id}: la cuenta que ha dado permiso."""
    if platform == "youtube":
        d = _check(requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet,statistics", "mine": "true"},
                                headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT), "YouTube")
        it = (d.get("items") or [{}])[0]
        sn, st = it.get("snippet") or {}, it.get("statistics") or {}
        subs_n = None if st.get("hiddenSubscriberCount") else st.get("subscriberCount")
        return {"id": it.get("id", ""), "handle": (sn.get("customUrl") or "").lstrip("@"), "name": sn.get("title", ""),
                "avatar": ((sn.get("thumbnails") or {}).get("default") or {}).get("url", ""),
                "followers": int(subs_n) if subs_n not in (None, "") else None}
    if platform == "tiktok":
        d = _check(requests.get("https://open.tiktokapis.com/v2/user/info/",
                                params={"fields": "open_id,username,display_name,avatar_url,follower_count"},
                                headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT), "TikTok")
        u = (d.get("data") or {}).get("user") or {}
        return {"id": u.get("open_id", ""), "handle": u.get("username", ""), "name": u.get("display_name", ""),
                "avatar": u.get("avatar_url", ""), "followers": u.get("follower_count")}
    if platform == "instagram":
        base, node, token = _ig(access)
        fields = "id,username,name,profile_picture_url,followers_count" + ("" if node != "me" else ",user_id")
        d = _check(requests.get(f"{base}/{node}", params={"fields": fields, "access_token": token}, timeout=TIMEOUT), "Instagram")
        return {"id": str(d.get("user_id") or d.get("id") or ""), "handle": d.get("username", ""), "name": d.get("name", ""),
                "avatar": d.get("profile_picture_url", ""), "followers": d.get("followers_count")}
    if platform == "facebook":
        d = _check(requests.get(f"{FB_GRAPH}/me", params={"fields": "id,name,username,picture.type(large){url},followers_count",
                                                          "access_token": access}, timeout=TIMEOUT), "Facebook")
        return {"id": str(d.get("id", "")), "handle": d.get("username") or d.get("id", ""), "name": d.get("name", ""),
                "avatar": ((d.get("picture") or {}).get("data") or {}).get("url", ""), "followers": d.get("followers_count")}
    raise ApiError("Red no soportada")


def account_info(platform, access):
    """Perfil y cifras de la cuenta para «Ver tus vídeos» (TikTok e Instagram)."""
    if platform == "instagram":
        base, node, token = _ig(access)
        u = _check(requests.get(f"{base}/{node}", params={
            "fields": "username,name,profile_picture_url,followers_count,follows_count,media_count",
            "access_token": token}, timeout=TIMEOUT), "Instagram")
        return {"handle": u.get("username", ""), "name": u.get("name", ""), "avatar": u.get("profile_picture_url", ""),
                "link": f"https://www.instagram.com/{u['username']}/" if u.get("username") else "",
                "followers": u.get("followers_count"), "following": u.get("follows_count"), "videos": u.get("media_count")}
    if platform != "tiktok":
        return {}
    d = _check(requests.get("https://open.tiktokapis.com/v2/user/info/", params={
        "fields": "open_id,username,display_name,avatar_url,profile_web_link,is_verified,"
                  "follower_count,following_count,likes_count,video_count"},
        headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT), "TikTok")
    u = (d.get("data") or {}).get("user") or {}
    return {"handle": u.get("username", ""), "name": u.get("display_name", ""), "avatar": u.get("avatar_url", ""),
            "link": u.get("profile_web_link", ""), "verified": bool(u.get("is_verified")),
            "followers": u.get("follower_count"), "following": u.get("following_count"),
            "likes": u.get("likes_count"), "videos": u.get("video_count")}


# ---------------------------------------------------------------- 3) sus vídeos con cifras (sustituye a Apify)
SINCE_MAX = 300          # con «since»: como mucho estos vídeos por cuenta (19 dic: traer los últimos 30 días al conectar)


def videos(platform, access, handle="", limit=30, since=None):
    """Últimos vídeos de la cuenta con vistas, me gusta, comentarios, compartidos, portada y texto.
    Con «since» (fecha UTC) va pidiendo páginas hasta tener todo lo publicado desde esa fecha (tope SINCE_MAX)."""
    if since is not None:
        limit = SINCE_MAX
    if platform == "youtube":
        out = _yt_videos(access, handle, limit, since)
    elif platform == "tiktok":
        out = _tt_videos(access, handle, limit, since)
    elif platform == "instagram":
        out = _ig_videos(access, handle, limit, since)
    elif platform == "facebook":
        out = _fb_videos(access, handle, limit, since)
    else:
        raise ApiError("Red no soportada")
    if since is not None:
        out = [v for v in out if v.get("posted_at") and v["posted_at"] >= since]
    return out


def _old(ts, since):
    t = _ts(ts) if not isinstance(ts, datetime) else ts
    return since is not None and t is not None and t < since


def _yt_videos(access, handle, limit, since=None):
    h = {"Authorization": f"Bearer {access}"}
    ch = _check(requests.get("https://www.googleapis.com/youtube/v3/channels",
                             params={"part": "contentDetails,snippet", "mine": "true"}, headers=h, timeout=TIMEOUT), "YouTube")
    items = ch.get("items") or []
    if not items:
        return []
    uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    avatar = (((items[0].get("snippet") or {}).get("thumbnails") or {}).get("default") or {}).get("url", "")
    ids, page = [], None
    while len(ids) < limit:
        params = {"part": "contentDetails", "playlistId": uploads, "maxResults": min(limit - len(ids), 50)}
        if page:
            params["pageToken"] = page
        pl = _check(requests.get("https://www.googleapis.com/youtube/v3/playlistItems", params=params,
                                 headers=h, timeout=TIMEOUT), "YouTube")
        stop = False
        for x in pl.get("items") or []:
            cd = x.get("contentDetails") or {}
            if not cd.get("videoId"):
                continue
            if _old(cd.get("videoPublishedAt"), since):
                stop = True
                break
            ids.append(cd["videoId"])
        page = pl.get("nextPageToken")
        if stop or not page or since is None:
            break
    if not ids:
        return []
    items = []
    for k in range(0, len(ids), 50):
        vs = _check(requests.get("https://www.googleapis.com/youtube/v3/videos",
                                 params={"part": "snippet,statistics", "id": ",".join(ids[k:k + 50])}, headers=h, timeout=TIMEOUT), "YouTube")
        items += vs.get("items") or []
    out = []
    for v in items:
        st, sn = v.get("statistics") or {}, v.get("snippet") or {}
        thumbs = sn.get("thumbnails") or {}
        out.append({"url": f"https://www.youtube.com/shorts/{v['id']}", "vid": v["id"], "author": handle,
                    "views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")), "comments": _int(st.get("commentCount")),
                    "shares": None, "posted_at": _ts(sn.get("publishedAt")), "caption": sn.get("title", "")[:300],
                    "thumb": (thumbs.get("medium") or thumbs.get("default") or {}).get("url", ""), "avatar": avatar, "video_url": ""})
    return out


def _tt_videos(access, handle, limit, since=None):
    raw, cursor = [], None
    while len(raw) < limit:
        body = {"max_count": min(limit - len(raw), 20)}
        if cursor:
            body["cursor"] = cursor
        d = _check(requests.post("https://open.tiktokapis.com/v2/video/list/",
                                 params={"fields": "id,title,video_description,cover_image_url,share_url,view_count,like_count,"
                                                   "comment_count,share_count,create_time"},
                                 json=body, headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
                                 timeout=TIMEOUT), "TikTok")
        if (d.get("error") or {}).get("code") not in (None, "ok"):
            raise ApiError(f"TikTok: {d['error'].get('message', d['error'].get('code'))}")
        data = d.get("data") or {}
        got = data.get("videos") or []
        raw += got
        if since is None or not data.get("has_more") or not got or any(_old(v.get("create_time"), since) for v in got):
            break
        cursor = data.get("cursor")
        if not cursor:
            break
    out = []
    for v in raw:
        vid = str(v.get("id", ""))
        out.append({"url": v.get("share_url") or f"https://www.tiktok.com/@{handle}/video/{vid}", "vid": vid, "author": handle,
                    "views": _int(v.get("view_count")), "likes": _int(v.get("like_count")),
                    "comments": _int(v.get("comment_count")), "shares": _int(v.get("share_count")),
                    "posted_at": _ts(v.get("create_time")), "caption": (v.get("video_description") or v.get("title") or "")[:300],
                    "thumb": v.get("cover_image_url", ""), "avatar": "", "video_url": ""})
    return out


def _ig_videos(access, handle, limit, since=None):
    base, node, token = _ig(access)
    url, params, media = f"{base}/{node}/media", {
        "fields": "id,caption,media_type,media_product_type,permalink,thumbnail_url,media_url,timestamp,like_count,comments_count",
        "limit": min(limit, 50), "access_token": token}, []
    while url and len(media) < limit:
        d = _check(requests.get(url, params=params, timeout=TIMEOUT), "Instagram")
        got = d.get("data") or []
        media += got
        if since is None or not got or any(_old(m.get("timestamp"), since) for m in got):
            break
        url, params = (d.get("paging") or {}).get("next"), None      # la dirección «next» ya lleva todo
    out = []
    for m in media:
        if m.get("media_type") != "VIDEO" or _old(m.get("timestamp"), since):
            continue
        views = shares = None
        try:                                     # vistas y compartidos vienen de las estadísticas de cada vídeo
            ins = _check(requests.get(f"{base}/{m['id']}/insights", params={"metric": "views,shares",
                                                                             "access_token": token}, timeout=TIMEOUT), "Instagram")
            vals = {x.get("name"): (x.get("values") or [{}])[0].get("value") for x in ins.get("data") or []}
            views, shares = _int(vals.get("views")), _int(vals.get("shares"))
        except ApiError as exc:
            if exc.expired:
                raise
        code = (m.get("permalink") or "").rstrip("/").split("/")[-1]
        out.append({"url": m.get("permalink", ""), "vid": code or m["id"], "author": handle, "views": views,
                    "likes": _int(m.get("like_count")), "comments": _int(m.get("comments_count")), "shares": shares,
                    "posted_at": _ts(m.get("timestamp")), "caption": (m.get("caption") or "")[:300],
                    "thumb": m.get("thumbnail_url", ""), "avatar": "", "video_url": m.get("media_url", "")})
    return out


FB_FIELDS = "id,description,created_time,permalink_url,picture,likes.summary(true).limit(0),comments.summary(true).limit(0)"


def _fb_views(access, vid):
    """Reproducciones de un vídeo o reel de una página (Meta las da en sus estadísticas)."""
    try:
        d = _check(requests.get(f"{FB_GRAPH}/{vid}/video_insights", params={
            "metric": "fb_reels_total_plays,blue_reels_play_count,total_video_views", "access_token": access}, timeout=TIMEOUT), "Facebook")
    except ApiError as exc:
        if exc.expired:
            raise
        return None
    vals = {x.get("name"): (x.get("values") or [{}])[0].get("value") for x in d.get("data") or []}
    for k in ("fb_reels_total_plays", "blue_reels_play_count", "total_video_views"):
        if vals.get(k) is not None:
            return _int(vals[k])
    return None


def _fb_item(v, access, handle):
    vid = str(v.get("id", ""))
    return {"url": f"https://www.facebook.com/reel/{vid}", "vid": vid, "author": handle, "views": _fb_views(access, vid),
            "likes": _int(((v.get("likes") or {}).get("summary") or {}).get("total_count")),
            "comments": _int(((v.get("comments") or {}).get("summary") or {}).get("total_count")), "shares": None,
            "posted_at": _ts(v.get("created_time")), "caption": (v.get("description") or "")[:300],
            "thumb": v.get("picture", ""), "avatar": "", "video_url": ""}


def _fb_videos(access, handle, limit, since=None):
    """Reels y vídeos de la página (los dos sitios donde se publican), sin repetir."""
    out, seen = [], set()
    for edge in ("video_reels", "videos"):
        url, params, n = f"{FB_GRAPH}/me/{edge}", {"fields": FB_FIELDS, "limit": min(limit, 50), "access_token": access}, 0
        while url and n < limit:
            try:
                d = _check(requests.get(url, params=params, timeout=TIMEOUT), "Facebook")
            except ApiError as exc:
                if exc.expired:
                    raise
                break
            got = d.get("data") or []
            for v in got:
                n += 1
                if _old(v.get("created_time"), since):
                    continue
                if str(v.get("id")) not in seen:
                    seen.add(str(v.get("id")))
                    out.append(_fb_item(v, access, handle))
            if since is None or not got or any(_old(v.get("created_time"), since) for v in got):
                break
            url, params = (d.get("paging") or {}).get("next"), None
    return out[:limit]


# ---------------------------------------------------------------- 4) audiencia: país, edad y sexo
def audience(platform, access, video_ids=()):
    """Datos de audiencia que permite cada red.
    Devuelve {"account": {country, age, gender}, "videos": {vid: {country, age, gender}}} con porcentajes (0-100).
    - YouTube: por vídeo (País, edad y sexo) con YouTube Analytics.
    - Instagram: de la cuenta entera (Meta no da la audiencia de cada reel).
    - TikTok: la API normal no da audiencia; hace falta TikTok for Business (se añade cuando haya permisos)."""
    if platform == "youtube":
        return {"account": _yt_audience(access, None), "videos": {v: _yt_audience(access, v) for v in list(video_ids)[:20]}}
    if platform == "instagram":
        return {"account": _ig_audience(access), "videos": {}}
    return {"account": {}, "videos": {}}


def _pct(rows):
    tot = sum(v for _k, v in rows) or 0
    return {k: round(v * 100 / tot, 1) for k, v in sorted(rows, key=lambda kv: -kv[1])} if tot else {}


def _yt_audience(access, vid):
    h = {"Authorization": f"Bearer {access}"}
    base = {"ids": "channel==MINE", "startDate": "2020-01-01", "endDate": datetime.utcnow().strftime("%Y-%m-%d")}
    if vid:
        base["filters"] = f"video=={vid}"
    out = {}
    try:
        c = _check(requests.get("https://youtubeanalytics.googleapis.com/v2/reports",
                                params={**base, "dimensions": "country", "metrics": "views", "sort": "-views", "maxResults": 10},
                                headers=h, timeout=TIMEOUT), "YouTube Analytics")
        out["country"] = _pct([(r[0], r[1]) for r in c.get("rows") or []])
        g = _check(requests.get("https://youtubeanalytics.googleapis.com/v2/reports",
                                params={**base, "dimensions": "ageGroup,gender", "metrics": "viewerPercentage"},
                                headers=h, timeout=TIMEOUT), "YouTube Analytics")
        age, gender = {}, {}
        for a, s, pct in g.get("rows") or []:
            age[a.replace("age", "")] = age.get(a.replace("age", ""), 0) + pct
            gender[s] = gender.get(s, 0) + pct
        out["age"] = {k: round(v, 1) for k, v in sorted(age.items())}
        out["gender"] = {k: round(v, 1) for k, v in gender.items()}
    except ApiError as exc:
        if exc.expired:
            raise
    return out


IG_GENDER = {"F": "female", "M": "male", "U": "unknown"}     # Instagram da el sexo en letras


def _ig_audience(access):
    base, node, token = _ig(access)
    out = {}
    for key, breakdown in (("country", "country"), ("age", "age"), ("gender", "gender")):
        try:
            d = _check(requests.get(f"{base}/{node}/insights", params={
                "metric": "follower_demographics", "period": "lifetime", "metric_type": "total_value",
                "breakdown": breakdown, "access_token": token}, timeout=TIMEOUT), "Instagram")
            res = (((d.get("data") or [{}])[0].get("total_value") or {}).get("breakdowns") or [{}])[0].get("results") or []
            out[key] = _pct([(IG_GENDER.get(v, v) if key == "gender" else v, r.get("value") or 0)
                             for r in res for v in [(r.get("dimension_values") or ["?"])[0]]])
        except ApiError as exc:
            if exc.expired:
                raise
    return out


# ---------------------------------------------------------------- 5) cifras de vídeos concretos (los que ya no salen entre los últimos)
def stats_by_ids(platform, access, ids, handle=""):
    """Vistas y demás de vídeos concretos por su id. Devuelve {id: {views, likes, comments, shares, thumb, caption}}."""
    ids = [str(i) for i in ids if i]
    out = {}
    if not ids:
        return out
    if platform == "youtube":
        for i in range(0, len(ids), 50):
            d = _check(requests.get("https://www.googleapis.com/youtube/v3/videos",
                                    params={"part": "snippet,statistics", "id": ",".join(ids[i:i + 50])},
                                    headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT), "YouTube")
            for v in d.get("items") or []:
                st, sn = v.get("statistics") or {}, v.get("snippet") or {}
                out[v["id"]] = {"views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
                                "comments": _int(st.get("commentCount")), "shares": None, "author": handle,
                                "thumb": ((sn.get("thumbnails") or {}).get("medium") or {}).get("url", ""), "caption": sn.get("title", "")[:300]}
    elif platform == "tiktok":
        for i in range(0, len(ids), 20):
            d = _check(requests.post("https://open.tiktokapis.com/v2/video/query/",
                                     params={"fields": "id,video_description,cover_image_url,view_count,like_count,comment_count,share_count"},
                                     json={"filters": {"video_ids": ids[i:i + 20]}},
                                     headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json"},
                                     timeout=TIMEOUT), "TikTok")
            for v in (d.get("data") or {}).get("videos") or []:
                out[str(v.get("id"))] = {"views": _int(v.get("view_count")), "likes": _int(v.get("like_count")),
                                         "comments": _int(v.get("comment_count")), "shares": _int(v.get("share_count")),
                                         "author": handle, "thumb": v.get("cover_image_url", ""),
                                         "caption": (v.get("video_description") or "")[:300]}
    elif platform == "facebook":
        for vid in ids[:50]:
            try:
                v = _check(requests.get(f"{FB_GRAPH}/{vid}", params={"fields": FB_FIELDS, "access_token": access},
                                        timeout=TIMEOUT), "Facebook")
            except ApiError as exc:
                if exc.expired:
                    raise
                continue
            it = _fb_item(v, access, handle)
            out[vid] = {k: it[k] for k in ("views", "likes", "comments", "shares", "author", "thumb", "caption")}
    elif platform == "instagram":
        # Instagram identifica los reels por su código del enlace; se buscan en la lista de la cuenta (hasta 200)
        base, node, token = _ig(access)
        want, url = set(ids), f"{base}/{node}/media"
        params = {"fields": "id,permalink,thumbnail_url,media_url,like_count,comments_count,caption", "limit": 50, "access_token": token}
        for _page in range(4):
            d = _check(requests.get(url, params=params, timeout=TIMEOUT), "Instagram")
            for m in d.get("data") or []:
                code = (m.get("permalink") or "").rstrip("/").split("/")[-1]
                if code in want:
                    views = shares = None
                    try:
                        ins = _check(requests.get(f"{base}/{m['id']}/insights", params={"metric": "views,shares",
                                                  "access_token": token}, timeout=TIMEOUT), "Instagram")
                        vals = {x.get("name"): (x.get("values") or [{}])[0].get("value") for x in ins.get("data") or []}
                        views, shares = _int(vals.get("views")), _int(vals.get("shares"))
                    except ApiError as exc:
                        if exc.expired:
                            raise
                    out[code] = {"views": views, "likes": _int(m.get("like_count")), "comments": _int(m.get("comments_count")),
                                 "shares": shares, "author": handle, "thumb": m.get("thumbnail_url", ""),
                                 "caption": (m.get("caption") or "")[:300], "video_url": m.get("media_url", "")}
            nxt = (d.get("paging") or {}).get("next")
            if not nxt or want <= set(out):
                break
            url, params = nxt, None
    return out


# ---------------------------------------------------------------- 6) todo lo que la red cuenta de UN vídeo (desplegable de cada clip, 28 dic)
def video_extra(platform, access, vid):
    """Lo que solo sabe la propia red: alcance, guardados, tiempo de visionado, retención, de dónde llega la gente…
    Devuelve solo lo que la red ha dado (puede venir vacío). Claves posibles:
    reach, saves, reposts, follows, avg_s, total_s, avg_pct, skip_pct, retention [(% del vídeo, % que sigue viendo)], sources [(clave, visitas)].
    - Instagram: alcance, guardados, republicados, tiempos y los que se van en los 3 primeros segundos. No da la curva de retención.
    - Facebook: alcance, tiempos y curva de retención, si la página tiene esos permisos.
    - YouTube: tiempos, retención, suscriptores ganados y de dónde llega la gente (con 2 o 3 días de retraso).
    - TikTok: nada (su API solo da visitas, me gusta, comentarios y compartidos)."""
    fn = {"youtube": _yt_extra, "instagram": _ig_extra, "facebook": _fb_extra}.get(platform)
    return {k: v for k, v in (fn(access, vid) if fn else {}).items() if v not in (None, [], "")}


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _ask_metrics(url, names, token, what, **extra):
    """Pide varias métricas de una vez y, si la red no deja alguna, de una en una: un dato que falte no tumba los demás."""
    def ask(ms):
        d = _check(requests.get(url, params={"metric": ",".join(ms), "access_token": token, **extra}, timeout=TIMEOUT), what)
        return {x.get("name"): (x.get("values") or [{}])[0].get("value", (x.get("total_value") or {}).get("value")) for x in d.get("data") or []}

    def alone(m):
        try:
            return ask([m])
        except (ApiError, requests.RequestException):
            return {}
    try:
        return ask(names)
    except ApiError:
        out = {}
        with ThreadPoolExecutor(max_workers=5) as pool:
            for r in pool.map(alone, names):
                out.update(r)
        return out


def _ms(v):
    """Tiempo de Meta en segundos. Lo da en milésimas; un valor suelto muy pequeño solo puede ser de segundos."""
    v = _float(v)
    return None if v is None else round(v / 1000, 1) if v >= 300 else round(v, 1)


def _ig_media_id(access, code):
    """El número interno de un reel a partir del código de su enlace (se busca en los últimos 200 de la cuenta)."""
    base, node, token = _ig(access)
    url, params = f"{base}/{node}/media", {"fields": "id,permalink", "limit": 50, "access_token": token}
    for _page in range(4):
        d = _check(requests.get(url, params=params, timeout=TIMEOUT), "Instagram")
        for m in d.get("data") or []:
            if (m.get("permalink") or "").rstrip("/").split("/")[-1] == code or m.get("id") == code:
                return m["id"]
        url, params = (d.get("paging") or {}).get("next"), None
        if not url:
            return None
    return None


def _ig_extra(access, vid):
    base, _node, token = _ig(access)
    mid = _ig_media_id(access, vid)
    if not mid:
        return {}
    v = _ask_metrics(f"{base}/{mid}/insights", ["reach", "saved", "reposts", "ig_reels_avg_watch_time",
                                                "ig_reels_video_view_total_time", "reels_skip_rate"], token, "Instagram")
    skip = _float(v.get("reels_skip_rate"))
    return {"reach": _int(v.get("reach")), "saves": _int(v.get("saved")), "reposts": _int(v.get("reposts")),
            "avg_s": _ms(v.get("ig_reels_avg_watch_time")), "total_s": _ms(v.get("ig_reels_video_view_total_time")),
            "skip_pct": None if skip is None else round(skip, 1)}


def _fb_curve(g):
    """La curva de retención de Facebook, venga como lista o como {posición: valor}: [(% del vídeo, % que sigue viendo)]."""
    if isinstance(g, dict):
        rows = sorted(((_float(k), _float(v)) for k, v in g.items()), key=lambda r: r[0] if r[0] is not None else -1)
    elif isinstance(g, list):
        rows = [(i, _float(v)) for i, v in enumerate(g)]
    else:
        return []
    rows = [(k, v) for k, v in rows if k is not None and v is not None]
    if len(rows) < 3 or not rows[-1][0]:
        return []
    k = 100 if max(v for _, v in rows) <= 1.5 else 1       # viene de 0 a 1
    return [(round(x * 100 / rows[-1][0], 1), round(v * k, 1)) for x, v in rows]


def _fb_extra(access, vid):
    url = f"{FB_GRAPH}/{vid}/video_insights"
    v = _ask_metrics(url, ["post_impressions_unique", "post_video_avg_time_watched", "post_video_view_time",
                           "post_video_retention_graph", "post_video_followers"], access, "Facebook")
    if not any(v.get(k) is not None for k in ("post_video_avg_time_watched", "post_impressions_unique")):   # vídeo normal, no reel
        w = _ask_metrics(url, ["total_video_views_unique", "total_video_avg_time_watched", "total_video_view_total_time",
                               "total_video_retention_graph"], access, "Facebook")
        v = {"post_impressions_unique": w.get("total_video_views_unique"), "post_video_avg_time_watched": w.get("total_video_avg_time_watched"),
             "post_video_view_time": w.get("total_video_view_total_time"), "post_video_retention_graph": w.get("total_video_retention_graph")}
    return {"reach": _int(v.get("post_impressions_unique")), "avg_s": _ms(v.get("post_video_avg_time_watched")),
            "total_s": _ms(v.get("post_video_view_time")), "follows": _int(v.get("post_video_followers")),
            "retention": _fb_curve(v.get("post_video_retention_graph"))}


def _yt_extra(access, vid):
    base = {"ids": "channel==MINE", "startDate": "2020-01-01", "endDate": datetime.utcnow().strftime("%Y-%m-%d"), "filters": f"video=={vid}"}

    def ask(extra):
        try:
            return _check(requests.get("https://youtubeanalytics.googleapis.com/v2/reports", params={**base, **extra},
                                       headers={"Authorization": f"Bearer {access}"}, timeout=TIMEOUT), "YouTube Analytics").get("rows") or []
        except (ApiError, requests.RequestException):
            return []
    with ThreadPoolExecutor(max_workers=3) as pool:
        tot, ret, src = pool.map(ask, (
            {"metrics": "estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,shares"},
            {"metrics": "audienceWatchRatio", "dimensions": "elapsedVideoTimeRatio", "sort": "elapsedVideoTimeRatio"},
            {"metrics": "views", "dimensions": "insightTrafficSourceType", "sort": "-views"}))
    out = {}
    if tot and len(tot[0]) >= 5:
        mins, dur, pct, subs, shares = tot[0][:5]
        out = {"total_s": (_float(mins) or 0) * 60, "avg_s": _float(dur), "avg_pct": round(_float(pct) or 0, 1),
               "follows": _int(subs), "shares": _int(shares)}
    out["retention"] = [(round(_float(r[0]) * 100, 1), round(_float(r[1]) * 100, 1)) for r in ret
                        if len(r) >= 2 and _float(r[0]) is not None and _float(r[1]) is not None]
    out["sources"] = [(str(r[0]), _int(r[1]) or 0) for r in src if len(r) >= 2]
    return out

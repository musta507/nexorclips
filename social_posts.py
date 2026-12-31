"""Programador de publicaciones (28 dic, Felipe: «un Metricool propio»; 29 dic, Mustapha: «lo de programar publicaciones con todas las funciones posibles»).

Crear, editar y aprobar publicaciones y lo que las publica a su hora. El calendario y lo de alrededor (ideas, listas automáticas, etiquetas…), en
social_plan.py, que es quien arranca el proceso del reloj. Los modelos (SocialFile, SocialPost, SocialTarget, SocialText) están en app.py;
lo que habla con las redes, en social_publish.py; los permisos y el estado de cada cuenta, en social.py.

Reglas:
- Nace apagado: en qué redes se puede publicar se marca en Ajustes. Con una red sin marcar no se le pide el permiso ni sale nada; se pueden preparar borradores.
- Solo se publica en cuentas conectadas que dieron permiso para publicar.
- Vídeos y fotos se guardan en Bunny Storage hasta que salen en todas sus redes y se borran a los KEEP_DAYS días.
- Cada paso se guarda: si la web se reinicia a mitad de una subida, se sigue donde iba y no se publica dos veces.
- Si la web estuvo parada a la hora de publicar, no se publica con horas de retraso: se avisa (LATE).
- En TikTok y YouTube (MUST_ASK) no sale nada sin el sí del cliente, dado por él desde su enlace: es lo que se les ha dicho a TikTok y a Google para
  que dejen publicar (31 dic). Nadie del equipo puede darlo por él, y si se cambia el contenido o la hora se le vuelve a pedir.
- Ninguna red deja fijar un comentario desde fuera: el primer comentario se pone solo y el panel recuerda fijarlo.
"""
import base64
import io
import json
import os
import re
import secrets
import shutil
import tempfile
import unicodedata
from datetime import datetime, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

import requests
from flask import Response, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.orm import contains_eager, selectinload

import app as A
import official
import social
import social_api
import social_auto
import social_ia
import social_publish as SP
from app import (AutoAgent, CampaignAccount, ClipperPost, SocialFile, SocialLabel, SocialNote, SocialPost, SocialTarget, SocialText, Submission, admin_required, app, audit, db,
                 get_setting, log, set_setting, test_panel_only)
from social import NETS, account_state, nice_error, plan_or_404

MANY = 60                       # archivos de una vez en «Varias a la vez»
MAX_MB = 300                    # vídeos: lo que admite Instagram, la red con el tope más bajo
CHUNK = 4 * 1024 * 1024         # el archivo llega al servidor a trozos de este tamaño
KEEP_DAYS = 7                   # días que se guarda un archivo después de publicarlo
ORPHAN_DAYS = 2                 # archivos subidos que no se llegaron a usar
TRIES = 3
STUCK = timedelta(hours=3)      # más tiempo procesando en la red: se da por fallida
LATE = timedelta(hours=2)       # con más retraso que esto ya no se publica sola
STATUS = {"borrador": ("Borrador", ""), "programada": ("Programada", "warn"), "publicando": ("Publicando", "warn"),
          "publicada": ("Publicada", "ok"), "parcial": ("Falta alguna red", "bad"), "error": ("No ha salido", "bad")}
T_STATUS = {"pendiente": "Esperando su hora", "publicando": "Subiendo", "publicada": "Publicada", "en_app": "En la app de TikTok", "error": "No ha salido"}
EVERY = ((0, "No repetir"), (1, "Cada día"), (7, "Cada semana"), (14, "Cada dos semanas"), (28, "Cada cuatro semanas"))
TEXTS = {"ig_collab": 120, "ig_tags": 400, "ig_poll": 120, "ig_audio": 80, "yt_tags": 400,       # opciones que son texto, con su largo
         "ig_song": 40, "ig_song_name": 160, "ig_song_vol": 3, "ig_video_vol": 3}               # la canción de Instagram: su número, cómo se llama y cuánto suena cada cosa
PICKS = {**({"tt_modo": ("app",)} if SP.DRAFTS else {}), "ig_trial": ("mano", "auto"), "ig_fit": ("recortar",), "yt_priv": ("unlisted", "private")}      # las que son una elección; lo demás, lo normal
MARKS = ("ig_nofeed", "yt_kids", "yt_callado", "ia", "pago")                                                 # las que se marcan
NO_COMMENT = ("tiktok", "youtube")                                                                           # sin primer comentario: TikTok no deja y en YouTube pide un permiso de más
MUST_ASK = ("tiktok", "youtube")                                                                             # sin el visto bueno del cliente, no sale
TMP = os.path.join(tempfile.gettempdir(), "clipprofit-publicar")


def must_ask(post):
    return any(t.platform in MUST_ASK for t in post.targets)


def tt_live(post):
    """Sus cuentas de TikTok donde sale directamente: en ellas el cliente elige cómo al dar el visto bueno. Vacío si va a los borradores de la app."""
    return [] if post.opts.get("tt_modo") == "app" else [t for t in post.targets if t.platform == "tiktok"]


def post_or_404(pid):
    post = db.session.get(SocialPost, pid)
    if not post:
        abort(404)
    plan_or_404(post.campaign_id)
    return post


# ---------------------------------------------------------------- dónde se guardan los archivos hasta que se publican
def _local_dir():
    """Sin Bunny (en el ordenador o en las pruebas), una carpeta. En la web real no vale: se borra en cada despliegue."""
    d = os.environ.get("SOCIAL_DIR") or os.path.join(TMP, "guardados")
    os.makedirs(d, exist_ok=True)
    return d


def storage_ok():
    return A.storage_ready() or not A.PRODUCTION


def _bunny(key):
    return f"https://{A.BUNNY_STORAGE_HOST}/{A.BUNNY_STORAGE_ZONE}/publicar/{key}"


def file_put(key, path):
    if not A.storage_ready():
        shutil.copyfile(path, os.path.join(_local_dir(), key))
        return
    with open(path, "rb") as f:
        r = requests.put(_bunny(key), data=f, timeout=600, headers={"AccessKey": A.BUNNY_STORAGE_KEY, "Content-Type": "application/octet-stream"})
    if r.status_code >= 300:
        raise RuntimeError(f"Bunny Storage respondió {r.status_code}: {r.text[:150]}")


def file_get(key, path):
    if not A.storage_ready():
        shutil.copyfile(os.path.join(_local_dir(), key), path)
        return
    with requests.get(_bunny(key), headers={"AccessKey": A.BUNNY_STORAGE_KEY}, stream=True, timeout=600) as r:
        if r.status_code >= 300:
            raise RuntimeError(f"El archivo no está en Bunny ({r.status_code})")
        with open(path, "wb") as f:
            for part in r.iter_content(1 << 20):
                f.write(part)


def file_part(key, a, b):
    """Un trozo de un archivo guardado, de la posición «a» a la «b» (las dos incluidas)."""
    if not A.storage_ready():
        with open(os.path.join(_local_dir(), key), "rb") as f:
            f.seek(a)
            return f.read(b - a + 1)
    with requests.get(_bunny(key), headers={"AccessKey": A.BUNNY_STORAGE_KEY, "Range": f"bytes={a}-{b}"}, stream=True, timeout=60) as r:
        if r.status_code != 206:                             # sin trozos habría que bajarlo entero cada vez
            raise RuntimeError(f"Bunny Storage respondió {r.status_code}")
        return r.raw.read(b - a + 1, decode_content=True)


def file_del(key):
    if not A.storage_ready():
        try:
            os.remove(os.path.join(_local_dir(), key))
        except OSError:
            pass
        return True
    return requests.delete(_bunny(key), headers={"AccessKey": A.BUNNY_STORAGE_KEY}, timeout=30).status_code in (200, 201, 204, 404)


def _tmp(name):
    os.makedirs(TMP, exist_ok=True)
    return os.path.join(TMP, name)


def _image(raw, box=(1440, 2560)):
    """Una imagen cualquiera → foto en RGB, derecha y de un tamaño que admiten todas las redes. None si no es una imagen."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        Image.open(io.BytesIO(raw), formats=A.IMG_FORMATS).verify()
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw), formats=A.IMG_FORMATS))
        if img.mode in ("RGBA", "LA", "P"):                      # lo transparente, sobre blanco
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) + A.IMG_BOMB:
        return None
    img.thumbnail(box)
    return img


def _jpg(img, quality=90):
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, optimize=True)
    return out.getvalue()


def fit(img, crop=False):
    """Una foto más alta o más ancha de lo que admite Instagram: con bandas blancas o recortada por el centro."""
    from PIL import Image
    w, h = img.size
    r = min(max(w / h, SP.TALL), SP.WIDE)
    if abs(r - w / h) < 0.005:
        return img
    tall = w / h < r
    if crop:
        nw, nh = (w, round(w / r)) if tall else (round(h * r), h)
        return img.crop(((w - nw) // 2, (h - nh) // 2, (w - nw) // 2 + nw, (h - nh) // 2 + nh))
    nw, nh = (round(h * r), h) if tall else (w, round(w / r))
    out = Image.new("RGB", (nw, nh), "white")
    out.paste(img, ((nw - w) // 2, (nh - h) // 2))
    out.thumbnail((1440, 1800))
    return out


def _shot(text):
    """La imagen que manda el navegador dentro del formulario («data:image/jpeg;base64,…»), o nada."""
    if not (text or "").startswith("data:image/jpeg;base64,"):
        return b""
    try:
        return base64.b64decode(text.split(",", 1)[1])
    except ValueError:
        return b""


def save_file(path, name, uid=None, clip=False):
    """Comprueba un archivo que ya está en el disco, lo deja como piden las redes y lo guarda. Devuelve SocialFile. «clip»: es de un clipper (solo vídeos)."""
    with open(path, "rb") as f:
        head = f.read(16)
    use, info, small = path, None, None             # la miniatura de un vídeo llega después: la saca el navegador
    if head[4:8] != b"ftyp":
        if clip:
            raise ValueError("Ese archivo no es un vídeo MP4 o MOV.")
        with open(path, "rb") as f:
            img = _image(f.read()) if os.path.getsize(path) <= 40 * 1024 * 1024 else None
        if not img:
            raise ValueError("Ese archivo no vale. Vídeos en MP4 o MOV y fotos en JPG, PNG o WEBP.")
        use, info = path + ".jpg", {"kind": "foto", "seconds": 0, "width": img.width, "height": img.height}
        with open(use, "wb") as f:
            f.write(_jpg(img, 92))
        small = img
    else:
        v = SP.video_info(path)
        if not v:
            raise ValueError("Ese archivo no es un vídeo MP4 o MOV que se pueda publicar." if head[8:12] not in (b"heic", b"mif1", b"heix")
                             else "Las fotos HEIC del iPhone no valen. Guárdala como JPG y súbela otra vez.")
        info = {"kind": "video", "seconds": v["seconds"], "width": v["width"], "height": v["height"]}
        if not v["front"]:
            use = path + ".ok"
            SP.index_first(path, use)
    if small:
        small = small.copy()
        small.thumbnail((400, 400))
    key = secrets.token_hex(16) + (".jpg" if info["kind"] == "foto" else ".mp4")
    try:
        file_put(key, use)
        f = SocialFile(key=key, name=(name or "archivo")[:200], size=os.path.getsize(use), created_by=uid, clip=clip, mini=_jpg(small, 82) if small else None, **info)
    finally:
        if use != path:
            os.remove(use)
    db.session.add(f)
    db.session.commit()
    return f


def shown(f):
    """Un archivo, como lo pinta la pantalla de crear."""
    return {"id": f.id, "kind": f.kind, "name": f.name, "seconds": round(f.seconds or 0, 1), "w": f.width, "h": f.height, "mb": round((f.size or 0) / 1048576, 1),
            "mini": url_for("admin_post_mini", fid=f.id) if f.mini else "", "src": url_for("admin_post_video", fid=f.id) if f.kind == "video" else ""}


@app.route("/admin/publicaciones/subir", methods=["POST"])
@admin_required
@test_panel_only
def admin_post_upload():
    return take_part(shown)


def take_part(show, clip=False):
    """El archivo llega a trozos (el servidor no acepta más de 8 MB de una vez). El último trozo lo comprueba y lo guarda."""
    def no(msg, code=400):
        return jsonify(ok=False, error=msg), code
    if not storage_ok():
        return no("Falta conectar Bunny Storage: ahí se guardan los archivos hasta que se publican.")
    part, form = request.files.get("trozo"), request.form
    key, raw = form.get("id", ""), part.read(CHUNK + 1) if part else None
    at, size = form.get("desde", type=int), form.get("total", type=int) or 0
    if not re.fullmatch(r"[a-f0-9]{16,40}", key) or raw is None or at is None or at < 0:
        return no("La subida no es válida.")
    if size > MAX_MB * 1024 * 1024:
        return no(f"Pesa más de {MAX_MB} MB. Expórtalo un poco más ligero.")
    path = _tmp(f"{current_user.id}-{key}.part")
    have = os.path.getsize(path) if os.path.exists(path) else 0
    if at > have:
        return jsonify(ok=False, error="Falta un trozo.", desde=have), 409
    if len(raw) > CHUNK or at + len(raw) > size:
        return no("La subida no es válida.")
    with open(path, "r+b" if have else "wb") as f:
        f.seek(at)
        f.write(raw)
        f.truncate()
    if at + len(raw) < size:
        return jsonify(ok=True, desde=at + len(raw))
    try:
        f = save_file(path, form.get("nombre", ""), current_user.id, clip)
    except ValueError as e:
        return no(str(e))
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo guardar el archivo para publicar")
        return no(f"No se ha podido guardar: {str(e)[:120]}", 502)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return jsonify(ok=True, file=show(f))


@app.route("/admin/publicaciones/mini/<int:fid>", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_post_mini(fid):
    """La miniatura de un archivo. La de un vídeo la saca el navegador, ya subido, y la manda aquí una vez."""
    f = db.session.get(SocialFile, fid, options=[db.undefer(SocialFile.mini)])
    return mini_of(None if f and f.clip else f)                          # lo que sube un clipper en «Programar» no lo ve el equipo


def mini_of(f):
    if request.method == "POST":
        img = _image(_shot(request.form.get("mini")) or b"") if f and f.kind == "video" and not f.mini else None
        if not img:
            return jsonify(ok=False), 400
        img.thumbnail((400, 400))
        f.mini = _jpg(img, 82)
        db.session.commit()
        return jsonify(ok=True)
    if not f or not f.mini:
        abort(404)
    return Response(f.mini, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


def _public(data):
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "public, max-age=86400", "X-Robots-Tag": "noindex"})


@app.route("/publicar/<token>.jpg")
def post_cover(token):
    """La portada de una publicación. Pública porque Instagram la descarga por enlace; la dirección no se puede adivinar."""
    p = SocialPost.query.options(db.undefer(SocialPost.cover)).filter_by(token=token).first() if re.fullmatch(r"[a-f0-9]{32}", token) else None
    if not p or not p.cover:
        abort(404)
    return _public(p.cover)


@app.route("/publicar/foto/<key>.jpg")
def post_photo(key):
    """Una foto para publicar. Pública por lo mismo que la portada. «ig»: ajustada a lo que admite Instagram."""
    f = SocialFile.query.filter_by(key=key + ".jpg", kind="foto", gone_at=None).first() if re.fullmatch(r"[a-f0-9]{32}", key) else None
    if not f:
        abort(404)
    path = _tmp(f"foto-{secrets.token_hex(6)}.jpg")
    try:
        file_get(f.key, path)
        with open(path, "rb") as fh:
            data = fh.read()
    except (OSError, RuntimeError, requests.RequestException):
        abort(404)
    finally:
        if os.path.exists(path):
            os.remove(path)
    if request.args.get("ig"):
        data = _jpg(fit(_image(data), request.args["ig"] == "recortar"), 92)
    return _public(data)


def _watch(f):
    """Un vídeo guardado, para verlo: a trozos de 2 MB como mucho, que es como lo piden los navegadores, para no tener el servidor ocupado."""
    if not f or f.kind != "video" or f.gone_at or not f.size:
        abort(404)
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("Range", "bytes=0-"))
    if not m or not (m[1] or m[2]):
        abort(416)
    a = int(m[1]) if m[1] else max(0, f.size - int(m[2]))
    b = min(int(m[2]) if m[1] and m[2] else f.size - 1, a + 2 * 1024 * 1024 - 1, f.size - 1)
    if a > b:
        abort(416)
    try:
        data = file_part(f.key, a, b)
    except (OSError, RuntimeError, requests.RequestException):
        abort(404)
    return Response(data, 206, mimetype="video/mp4", headers={"Content-Range": f"bytes {a}-{b}/{f.size}", "Accept-Ranges": "bytes",
                                                              "Cache-Control": "private, max-age=3600", "X-Robots-Tag": "noindex"})


@app.route("/admin/publicaciones/video/<int:fid>")
@admin_required
@test_panel_only
def admin_post_video(fid):
    f = db.session.get(SocialFile, fid)
    return _watch(None if f and f.clip else f)


# ---------------------------------------------------------------- crear y editar
def text_for(post, net):
    return ((post.texts.get(net) or "").strip() or (post.caption or "").strip()) if post.kind != "historia" else ""


def when_utc(day, hour, tz=None):
    """Día y hora de España (del formulario), o de otra zona → UTC. None si no son válidos."""
    try:
        loc = datetime.strptime(f"{day} {hour}", "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(tz or A.APP_TZ))
    except (ValueError, TypeError):
        return None
    return loc.astimezone(timezone.utc).replace(tzinfo=None)


def same_hour(at, days):
    """Los mismos minutos del reloj, unos días después (aunque por medio cambie la hora)."""
    loc = A._local(at)
    return when_utc(f"{loc.date() + timedelta(days=days):%Y-%m-%d}", f"{loc:%H:%M}")


def files_of(post):
    """Los archivos de una publicación, en su orden."""
    got = {f.id: f for f in SocialFile.query.filter(SocialFile.id.in_(post.files or [0]))}
    return [got[i] for i in post.files if i in got]


def _as_net(files):
    return [{"kind": f.kind, "seconds": f.seconds or 0, "size": f.size or 0, "w": f.width or 0, "h": f.height or 0} for f in files]


def who(acc):
    return acc.display_name if acc.handle.isdigit() and acc.display_name else f"@{acc.handle}"


def check_post(post, accounts, at=None):
    """Lo que impide publicarla, en claro. Lista vacía si está todo."""
    out, files, kind = [], files_of(post), post.kind
    ready = [f for f in files if not f.gone_at]
    if len(ready) < len(post.files):
        out.append("Los archivos ya no están guardados: súbelos otra vez.")
    elif kind == "video" and [f.kind for f in files] != ["video"]:
        out.append("Falta el vídeo.")
    elif kind == "foto" and [f.kind for f in files] != ["foto"]:
        out.append("Falta la foto.")
    elif kind == "historia" and len(files) != 1:
        out.append("Falta la foto o el vídeo de la historia.")
    elif kind == "carrusel" and not 2 <= len(files) <= SP.MAX_ITEMS:
        out.append(f"Un carrusel lleva entre 2 y {SP.MAX_ITEMS} fotos o vídeos.")
    elif kind == "texto" and not (post.caption or "").strip():
        out.append("Falta el texto.")
    if not accounts:
        out.append("Elige al menos una cuenta.")
    for p in dict.fromkeys(a.platform for a in accounts):
        name, text = official.LABELS[p], text_for(post, p)
        out += SP.problems(p, kind, _as_net(ready))
        if len(text) > SP.CAPTION[p]:
            out.append(f"El texto es demasiado largo para {name}: {len(text)} letras de {SP.CAPTION[p]}.")
        if p == "instagram" and len(re.findall(r"#\w+", text)) > 30:
            out.append("Instagram admite como mucho 30 hashtags.")
        if p == "instagram" and post.opts.get("ig_poll") and not text and kind != "historia":
            out.append("La encuesta de Instagram necesita un texto: es la pregunta.")
        if p == "youtube" and not (post.title or "").strip():
            out.append("YouTube necesita un título.")
    for a in accounts:
        ok, why = account_state(a, "publish") if a.platform in social.publish_on() else (False, "publicar está apagado en Ajustes")
        if ok and post.first_comment and kind != "historia" and a.platform not in NO_COMMENT:
            ok, why = account_state(a, "comment")
            why = f"para poner el primer comentario, {why[0].lower() + why[1:]}" if why else ""
        if ok and at and a.platform in SP.DAY:
            near = SocialTarget.query.join(SocialPost).filter(
                SocialTarget.platform == a.platform, SocialTarget.handle == a.handle, SocialPost.id != (post.id or 0), SocialPost.status.notin_(("borrador", "error")),
                SocialPost.publish_at > at - timedelta(hours=24), SocialPost.publish_at < at + timedelta(hours=24)).count()
            if near >= (SP.TT_DRAFTS if a.platform == "tiktok" and post.opts.get("tt_modo") == "app" else SP.DAY[a.platform]):
                ok, why = False, f"ya tiene {near} publicaciones ese día y la red no admite más"
        if not ok:
            out.append(f"{who(a)} ({official.LABELS[a.platform]}): {why[0].lower() + why[1:]}.")
    return list(dict.fromkeys(out))


def set_targets(post, accounts):
    """Deja como destinos exactamente estas cuentas, sin tocar los que ya se han empezado a publicar."""
    want = {(a.platform, a.handle.lower()): a for a in accounts}
    for t in list(post.targets):
        if (t.platform, t.handle.lower()) in want:
            want.pop((t.platform, t.handle.lower()))
        elif t.status in ("pendiente", "error") and not t.ext_id:
            post.targets.remove(t)
    for a in want.values():
        post.targets.append(SocialTarget(platform=a.platform, handle=a.handle))


def schedule(post, at, same=False):
    """La pone en hora. Los destinos que fallaron vuelven a intentarlo desde donde se quedaron.
    En TikTok y YouTube hay que volver a pedir el visto bueno, salvo que sea repetir lo mismo que ya aprobó («same»)."""
    post.publish_at, post.status = at, "programada"
    if must_ask(post) and not (same and post.ask == "ok"):
        post.ask, post.ask_note = "pedido", ""
        for t in post.targets:
            t.choice_js = ""
    for t in post.targets:
        if t.status in ("pendiente", "error"):
            st = json.loads(t.state or "{}")
            st.pop("try", None)                              # lo ha mirado una persona y ha decidido repetir
            t.status, t.next_at, t.tries, t.error, t.started_at, t.state = "pendiente", at, 0, "", None, json.dumps(st)
            t.comment_state = "pendiente" if post.first_comment and t.platform not in NO_COMMENT and post.kind != "historia" else ""


def new_post(camp, uid=None):
    p = SocialPost(token=secrets.token_hex(16), campaign_id=camp.id, created_by=uid, status="borrador")
    db.session.add(p)
    return p


def _files_from(text, top=SP.MAX_ITEMS):
    ids = [int(x) for x in (text or "").split(",") if x.isdigit()][:top]
    have = {f.id for f in SocialFile.query.filter(SocialFile.id.in_(ids or [0]), SocialFile.clip.isnot(True))}
    return [i for i in dict.fromkeys(ids) if i in have]


def read_opts(form, files):
    o = {k: form.get(k, "").strip()[:n] for k, n in TEXTS.items()}
    o.update({k: form.get(k) for k, v in PICKS.items() if form.get(k) in v})
    o.update({k: True for k in MARKS if form.get(k)})
    o["alt"] = {str(i): form.get(f"alt_{i}", "").strip()[:1000] for i in files if form.get(f"alt_{i}", "").strip()}
    return {k: v for k, v in o.items() if v}


def fill(post, form):
    """Pone en una publicación lo que viene del formulario."""
    post.kind = form.get("kind") if form.get("kind") in SP.KINDS else "video"
    post.files = _files_from(form.get("files")) if post.kind != "texto" else []
    post.caption = form.get("caption", "").strip().replace("\r\n", "\n")[:5000]
    post.texts = {n: t for n in NETS for t in [form.get(f"txt_{n}", "").strip().replace("\r\n", "\n")[:5000]] if t and form.get("porred")}
    post.title, post.first_comment = " ".join(form.get("title", "").split())[:100], form.get("first_comment", "").strip()[:2000]
    link = form.get("link", "").strip()[:500]
    post.link = link if not link or link.startswith(("http://", "https://")) else "https://" + link
    post.opts, tags = read_opts(form, post.files), {t.id for t in SocialLabel.query}
    post.labels = [int(x) for x in dict.fromkeys(form.getlist("etiqueta")) if x.isdigit() and int(x) in tags]


def clone(post, at=None, serie=""):
    """Otra publicación igual, en las mismas cuentas."""
    n = SocialPost(token=secrets.token_hex(16), status="borrador", serie=serie, created_by=current_user.id if current_user else None,
                   **{k: getattr(post, k) for k in ("campaign_id", "kind", "files_js", "title", "caption", "texts_js", "link", "first_comment", "opts_js", "labels_js", "cover", "cover_ok", "cover_ms")})
    db.session.add(n)
    for t in post.targets:
        n.targets.append(SocialTarget(platform=t.platform, handle=t.handle))
    if at:
        schedule(n, at)
        n.ask = "pedido" if post.ask else n.ask or ""
    return n


def groups():
    """Las cuentas de cada cliente, con el motivo si aún no se puede publicar en ellas."""
    out, on = social.plan_accounts(), social.publish_on()
    for g in out:
        for r in g["accs"]:
            r["ok"], r["why"] = account_state(r["a"], "publish") if r["a"].platform in on else (False, "Apagado en Ajustes")
        g["accs"].sort(key=lambda r: not r["ok"])
        g["ready"] = sum(r["ok"] for r in g["accs"])
    return out


def brands(rows):
    """Las cuentas de un cliente juntas por nombre: la misma marca en varias redes es una sola fila. [{id, name, photo, accs}]"""
    out = {}
    for r in rows:
        a, name = r["a"], who(r["a"])
        key = re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", name).lower()) or str(a.id)
        while any(x["a"].platform == a.platform for x in out.get(key, {"accs": ()})["accs"]):      # dos de la misma red con casi el mismo nombre: cada una en su fila
            key += "+"
        b = out.setdefault(key, {"id": a.id, "name": name, "photo": None, "accs": []})
        b["accs"].append(r)
        b["photo"] = b["photo"] or (a.id if a.avatar_ok or a.avatar_url else None)
        if name.startswith("@") and not b["name"].startswith("@"):
            b["name"] = name
    for b in out.values():
        b["accs"].sort(key=lambda r: NETS.index(r["a"].platform))
    return list(out.values())


def busy_days(ids):
    """Los días que ya tienen algo puesto, para los puntos al elegir el día: {cliente: {"2026-12-30": 2}}."""
    out = {}
    for cid, at in db.session.query(SocialPost.campaign_id, SocialPost.publish_at).filter(
            SocialPost.campaign_id.in_(ids or [0]), SocialPost.status != "borrador", SocialPost.publish_at > datetime.utcnow() - timedelta(days=14)):
        day = f"{A._local(at):%Y-%m-%d}"
        out.setdefault(cid, {})[day] = out.get(cid, {}).get(day, 0) + 1
    return out


def day_text(iso):
    """«2026-12-30» → «Mié 30 dic»."""
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
    except ValueError:                                       # un día que no existe, escrito a mano en la dirección
        return "Elige el día"
    return f"{A.DIAS[d.weekday()][:3].capitalize()} {d.day} {A.MESES_ES[d.month - 1]}"


def usual(groups_):
    """Las cuentas que salen marcadas al crear una: las de la última publicación de cada cliente o, si es la primera, las de las redes con una sola
    cuenta (con varias se elige a mano, para no publicar en la que no es). {cliente: {(red, cuenta)}}"""
    out = {}
    for g in groups_:
        ready = [(r["a"].platform, r["a"].handle.lower()) for r in g["accs"] if r["ok"]]
        last = SocialPost.query.filter(SocialPost.campaign_id == g["plan"].id, SocialPost.status != "borrador", SocialPost.targets.any()).order_by(SocialPost.id.desc()).first() if ready else None
        out[g["plan"].id] = {k for k in ready if k in {(t.platform, t.handle.lower()) for t in last.targets}} if last else {k for k in ready if sum(p == k[0] for p, _ in ready) == 1}
    return out


def best_hours(cid, n=3):
    """A qué horas le han funcionado mejor los vídeos a un cliente: [(hora, visitas normales, vídeos)]. Vacío si aún hay pocos para saberlo."""
    def work():
        rows = db.session.query(Submission.posted_at, Submission.views).filter(
            Submission.campaign_id == cid, Submission.posted_at.isnot(None), Submission.posted_at > datetime.utcnow() - timedelta(days=180),
            Submission.status != "rechazado").all()
        by = {}
        for at, views in rows:
            by.setdefault(A._local(at).hour, []).append(views or 0)
        good = sorted(((h, int(median(v)), len(v)) for h, v in by.items() if len(v) >= 3), key=lambda x: -x[1])
        return sorted(good[:n]) if len(rows) >= 10 and len(good) >= 2 else []
    return A.ttl_cache(f"horas:{cid}", 600, work)


def _accounts(camp, form):
    ids = [int(x) for x in form.getlist("acc") if x.isdigit()]
    return CampaignAccount.query.filter(CampaignAccount.id.in_(ids or [0]), CampaignAccount.campaign_id == camp.id).all()


def _state(groups_):
    """Por qué no se puede publicar todavía: "" · almacen · apagado · cuentas."""
    return "almacen" if not storage_ok() else "apagado" if not social.publish_on() else "cuentas" if not any(g["ready"] for g in groups_) else ""


@app.route("/admin/publicaciones/nueva", methods=["GET", "POST"])
@app.route("/admin/publicaciones/<int:pid>", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_post(pid=None):
    post = post_or_404(pid) if pid else None
    locked = bool(post) and any(t.ext_id or t.status == "publicando" for t in post.targets)
    if request.method == "POST":
        if locked:
            flash("Esta publicación ya ha salido: no se puede cambiar desde aquí.", "error")
            return redirect(url_for("admin_post", pid=pid))
        return save_post(post)
    gs = groups()
    cli = post.campaign_id if post else request.args.get("cliente", type=int)
    if not cli or all(g["plan"].id != cli for g in gs):
        cli = next((g["plan"].id for g in gs if g["ready"]), next((g["plan"].id for g in gs if g["accs"]), gs[0]["plan"].id if gs else None))
    files = [f for f in files_of(post) if not f.gone_at] if post else []
    day, hour = (request.args.get(k, "") if re.fullmatch(x, request.args.get(k, "")) else "" for k, x in (("dia", r"\d{4}-\d\d-\d\d"), ("hora", r"([01]\d|2[0-3]):[0-5]\d")))
    at, soon = A._local(post.publish_at) if post and post.publish_at else None, A._local(datetime.utcnow() + timedelta(hours=1))
    if post and post.status != "borrador" or at and not day:
        day = hour = ""
    day = day or f"{at or soon:%Y-%m-%d}"
    for g in gs:
        g["brands"] = brands(g["accs"])
    texts, on = {}, usual(gs)
    if post:
        on[post.campaign_id] = {(t.platform, t.handle.lower()) for t in post.targets}
    for t in SocialText.query.filter(SocialText.campaign_id.in_([g["plan"].id for g in gs] or [0])).order_by(SocialText.name):
        texts.setdefault(t.campaign_id, []).append({"id": t.id, "name": t.name, "text": t.text})
    return render_template("admin/post.html", post=post, groups=gs, cli=cli, files=[shown(f) for f in files], locked=locked, kinds=SP.KINDS, where=SP.WHERE,
                           on=on, t_status=T_STATUS, status=STATUS, every=EVERY,
                           o=post.opts if post else {}, own=post.texts if post else {}, texts=texts, hours={g["plan"].id: best_hours(g["plan"].id) for g in gs},
                           busy=busy_days([g["plan"].id for g in gs]), day=day, day_txt=day_text(day), hour=hour or (f"{at:%H:%M}" if at else f"{soon:%H}:00"),
                           today=f"{A._local():%Y-%m-%d}", chunk=CHUNK, max_mb=MAX_MB, musica=social_publish_song(), tags=SocialLabel.query.order_by(SocialLabel.name).all(),
                           notes=notes_of(post), res=RESULTS([post]).get(post.id) if post and RESULTS else None,
                           no=_state(gs), limits=SP.CAPTION, ia=social_ia.ready(), debe=bool(post) and must_ask(post), debe_nets=MUST_ASK, series=SocialPost.query.filter_by(serie=post.serie).count() if post and post.serie else 0)


def notes_of(post):
    """Las notas del equipo en una publicación: [(nota, quién)]."""
    rows = SocialNote.query.filter_by(post_id=post.id).order_by(SocialNote.id).all() if post else []
    names = dict(db.session.query(A.User.id, A.User.name).filter(A.User.id.in_([n.user_id for n in rows] or [0])))
    return [(n, names.get(n.user_id) or "") for n in rows]


def social_publish_song():
    """¿Se pueden poner canciones de Instagram? Solo cuando se publica por la app de Facebook."""
    return official.ig_via_fb()


RESULTS = None                  # las pone social_plan.py: lo que llevan hecho las publicaciones que ya han salido


def save_post(post):
    """Guarda lo que viene de la pantalla de crear: borrador, programada (con copias si se repite) o para ya."""
    form = request.form
    camp, act, now = plan_or_404(form.get("did", type=int)), form.get("act"), datetime.utcnow()
    accs = _accounts(camp, form)
    post = post or new_post(camp, current_user.id)
    post.campaign_id = camp.id
    fill(post, form)
    up = request.files.get("cover")
    raw = up.read() if up and up.filename else _shot(form.get("cover_shot"))
    img = _image(raw, (1080, 1920)) if raw else None
    if raw and not img:
        flash("La portada tiene que ser una imagen JPG, PNG o WEBP.", "error")
    if img:
        post.cover, post.cover_ok = _jpg(img), True
    elif form.get("sin_portada") or post.kind != "video":
        post.cover, post.cover_ok = None, False
    post.cover_ms = max(0, form.get("cover_ms", type=int) or 0)
    set_targets(post, accs)
    at = now if act == "ya" else when_utc(form.get("dia"), form.get("hora"))
    db.session.flush()
    probs = []
    if act in ("ya", "programar"):
        probs = ["Pon el día y la hora."] if not at else ["Esa hora ya ha pasado."] if at < now - timedelta(minutes=2) else check_post(post, accs, at)
        if act == "ya" and must_ask(post):
            probs.append("En TikTok y YouTube hace falta el visto bueno del cliente: ponle día y hora.")
    if probs or act not in ("ya", "programar"):
        post.status, post.publish_at, post.ask = "borrador", at if act != "ya" else None, ""
        db.session.commit()
        flash("Guardada como borrador. " + " ".join(probs) if probs else "Borrador guardado.", "error" if probs else "ok")
        return redirect(url_for("admin_post", pid=post.id) if probs else url_for("admin_posts", cliente=camp.id))
    schedule(post, at)
    post.ask = "pedido" if must_ask(post) or (form.get("visto") and act == "programar") else ""
    n, every = 1, form.get("repetir", type=int) or 0
    if act == "programar" and every in dict(EVERY) and every:
        n = min(max(form.get("veces", type=int) or 2, 2), 30)
        post.serie = post.serie or secrets.token_hex(6)
        for i in range(1, n):
            clone(post, same_hour(at, every * i), post.serie)
    audit("publicacion_" + ("ya" if act == "ya" else "programada"), f"{camp.artist} · {len(post.targets)} cuentas" + (f" · {n} veces" if n > 1 else ""))
    db.session.commit()
    if act == "ya":
        flash("Publicando. Tarda unos minutos: aquí verás cuándo sale en cada red.", "ok")
        return redirect(url_for("admin_post", pid=post.id))
    if post.ask:
        flash(f"Programada {n} veces. Falta el visto bueno del cliente en cada una: mándale su calendario." if n > 1 else "Programada. Falta el visto bueno del cliente: copia el enlace y mándaselo.", "ok")
        return redirect(url_for("admin_post", pid=post.id))
    flash(f"Programada {n} veces." if n > 1 else "Publicación programada.", "ok")
    return redirect(url_for("admin_posts", dia=f"{A._local(at):%Y-%m-%d}", cliente=camp.id))


@app.route("/admin/publicaciones/varias", methods=["GET", "POST"])
@admin_required
@test_panel_only
def admin_posts_many():
    """Varios vídeos o fotos de una vez: se reparten solos por los días y horas que se elijan."""
    if request.method == "GET":
        gs, cli = groups(), request.args.get("cliente", type=int)
        cli = cli if any(g["plan"].id == cli for g in gs) else next((g["plan"].id for g in gs if g["ready"]), next((g["plan"].id for g in gs if g["accs"]), gs[0]["plan"].id if gs else None))
        return render_template("admin/posts_varias.html", groups=gs, cli=cli, chunk=CHUNK, max_mb=MAX_MB, no=_state(gs), where=SP.WHERE, on=usual(gs),
                               day=f"{A._local() + timedelta(days=1):%Y-%m-%d}", today=f"{A._local():%Y-%m-%d}", hours={g["plan"].id: best_hours(g["plan"].id) for g in gs})
    form, now = request.form, datetime.utcnow()
    camp = plan_or_404(form.get("did", type=int))
    accs, go = _accounts(camp, form), form.get("act") == "programar"
    files = [db.session.get(SocialFile, i) for i in _files_from(form.get("files"), MANY)]
    hours = sorted({h for h in re.findall(r"\b(?:[01]\d|2[0-3]):[0-5]\d\b", " ".join(form.getlist("horas")))})
    days = {int(x) for x in form.getlist("dias") if x.isdigit()} or set(range(7))
    start = when_utc(form.get("dia"), "00:00")
    if not files or not hours or not start:
        flash("Sube algún archivo, y elige desde qué día y a qué horas.", "error")
        return redirect(url_for("admin_posts_many", cliente=camp.id))
    own = {f.id: when_utc(form.get(f"dia_{f.id}"), form.get(f"hora_{f.id}") or hours[0]) for f in files}      # las que traen su propio día
    slots, d, bad, done = [], A._local(start).date(), [], 0
    while len(slots) < len(files):
        if d.weekday() in days:
            slots += [x for h in hours for x in [when_utc(d.isoformat(), h)] if x and x > now]
        d += timedelta(days=1)
    free = iter(slots)
    slots = [own[f.id] or next(free) for f in files]
    if go and min(slots) < now:
        bad.append("Alguna tiene un día y una hora que ya han pasado.")
    for f, at in zip(files, slots):
        p = new_post(camp, current_user.id)
        p.kind, p.files, p.publish_at = f.kind, [f.id], at
        p.caption, p.title = form.get(f"txt_{f.id}", "").strip().replace("\r\n", "\n")[:5000] or form.get("caption", "").strip().replace("\r\n", "\n")[:5000], " ".join(form.get(f"tit_{f.id}", "").split())[:100]
        set_targets(p, [a for a in accs if p.kind in SP.WHERE[a.platform]])
        db.session.flush()
        probs = check_post(p, [a for a in accs if p.kind in SP.WHERE[a.platform]], at) if go else []
        if go and not probs and at > now:
            schedule(p, at)
            done += 1
        bad += probs
    audit("publicaciones_varias", f"{camp.artist} · {done} programadas de {len(files)}")
    db.session.commit()
    if bad:
        flash(f"{done} programadas y {len(files) - done} en borrador. " + " ".join(dict.fromkeys(bad)), "error")
    else:
        ask = " Falta el visto bueno del cliente: mándale su calendario." if go and any(a.platform in MUST_ASK for a in accs) else ""
        flash(f"{done} publicaciones programadas.{ask}" if go else f"{len(files)} borradores guardados, cada uno con su día y su hora.", "ok")
    return redirect(url_for("admin_posts", cliente=camp.id, dia=f"{A._local(min(slots)):%Y-%m-%d}"))


@app.route("/admin/publicaciones/<int:pid>/accion", methods=["POST"])
@admin_required
@test_panel_only
def admin_post_act(pid):
    post, form = post_or_404(pid), request.form
    act, tid = form.get("act"), form.get("tid", type=int)
    t = next((x for x in post.targets if x.id == tid), None)
    if act == "mover":                                       # arrastrar a otro día en el calendario, o a otra hora en la semana
        at = when_utc(form.get("dia"), form.get("hora") or (f"{A._local(post.publish_at):%H:%M}" if post.publish_at else ""))
        if post.status not in ("programada", "borrador") or not at:
            return jsonify(ok=False, error="Solo se pueden mover las que están programadas."), 400
        if at < datetime.utcnow():
            return jsonify(ok=False, error="Ese día y esa hora ya han pasado."), 400
        if post.status == "programada":
            schedule(post, at)
        else:
            post.publish_at = at
        audit("publicacion_movida", f"{post.campaign.artist} · {post.id}")
        db.session.commit()
        return jsonify(ok=True)
    if act in ("borrar", "borrar_serie"):
        if any(x.status == "publicando" for x in post.targets):
            flash("Se está publicando ahora mismo. Espera a que termine.", "error")
            return redirect(url_for("admin_post", pid=pid))
        out, gone = any(x.ext_id for x in post.targets), [post]
        if act == "borrar_serie" and post.serie:
            gone = [p for p in SocialPost.query.filter_by(serie=post.serie, campaign_id=post.campaign_id) if p.status in ("programada", "borrador")]
        audit("publicacion_borrada", f"{post.campaign.artist} · {post.id}" + (f" · {len(gone)} de la serie" if len(gone) > 1 else ""))
        for p in gone:
            db.session.delete(p)
        SocialNote.query.filter(SocialNote.post_id.in_([p.id for p in gone])).delete(synchronize_session=False)
        db.session.commit()
        flash("Quitada del panel. En las redes sigue publicada." if out else f"{len(gone)} publicaciones borradas." if len(gone) > 1 else "Publicación borrada.", "ok")
        return redirect(url_for("admin_posts_ideas" if form.get("volver") == "ideas" else "admin_posts"))
    if act == "duplicar":
        n = clone(post)
        db.session.commit()
        flash("Copia hecha, en borrador. Cámbiale lo que quieras y prográmala.", "ok")
        return redirect(url_for("admin_post", pid=n.id))
    if act == "borrador" and post.status == "programada":
        post.status, post.ask = "borrador", ""
        flash("Ya no se publicará: vuelve a ser un borrador.", "ok")
    elif act == "reintentar" and post.status in ("error", "parcial"):
        left = {(x.platform, x.handle.lower()) for x in post.targets if x.status == "error"}
        probs = check_post(post, [a for a in CampaignAccount.query.filter_by(campaign_id=post.campaign_id) if (a.platform, a.handle.lower()) in left])
        if must_ask(post) and post.ask != "ok":
            probs = ["Falta el visto bueno del cliente. Haz una copia, ponle día y hora y mándale el enlace."]
        if probs:
            flash(" ".join(probs), "error")
        else:
            schedule(post, datetime.utcnow(), same=True)
            post.ask = post.ask if must_ask(post) else ""
            flash("Se vuelve a intentar ahora.", "ok")
    elif act == "visto" and post.ask and must_ask(post):
        flash("En TikTok y YouTube el visto bueno lo tiene que dar el cliente desde su enlace.", "error")
    elif act == "visto" and post.ask:                        # el cliente lo ha dicho por otro lado
        post.ask, post.ask_note = "ok", ""
        flash("Apuntado: el cliente le ha dado el visto bueno.", "ok")
    elif act == "fijado" and t:
        t.pinned = True
        flash("Apuntado: comentario fijado.", "ok")
    elif act == "terminado" and t and t.status == "en_app":
        t.status = "publicada"
        settle(post)
        flash("Apuntado: publicado en TikTok.", "ok")
    elif act == "comentario" and t and t.comment_state == "error":
        t.comment_state, t.error, t.next_at, t.tries = "pendiente", "", datetime.utcnow(), 0
        flash("Se vuelve a intentar poner el comentario.", "ok")
    else:
        abort(400)
    db.session.commit()
    return redirect(url_for("admin_post", pid=pid))


@app.route("/admin/publicaciones/escribir", methods=["POST"])
@admin_required
@test_panel_only
def admin_post_write():
    """«Escribir con IA»: el texto de la publicación, a partir de una idea o mejorando el que hay. Cuenta para el tope diario de la IA."""
    form = request.form
    camp, idea, text = plan_or_404(form.get("did", type=int)), form.get("idea", "").strip()[:900], form.get("texto", "").strip()[:2500]
    if not idea and not text:
        return jsonify(ok=False, error="Cuéntale en una frase de qué va la publicación."), 400
    why = "Falta la clave de la IA." if not social_ia.ready() else social_ia.blocked()
    if why:
        return jsonify(ok=False, error=why), 400
    ag = AutoAgent.query.filter_by(campaign_id=camp.id).first()
    know = social_auto.know(ag) if ag else {"facts": [], "orders": [], "tone": "", "links": [], "ai": ""}
    kind = {"video": "un vídeo corto vertical", "foto": "una foto", "carrusel": "un carrusel de fotos", "texto": "una publicación de solo texto"}.get(form.get("kind"), "una publicación")
    try:
        got = social_ia.post_text(camp.artist, know, kind, [n for n in form.get("redes", "").split(",") if n in NETS], idea, text)
    except social_ia.IAError as e:
        return jsonify(ok=False, error=str(e)), 502
    db.session.commit()
    if not got["text"]:
        return jsonify(ok=False, error="La IA no ha podido con esto. Cuéntaselo de otra forma."), 502
    return jsonify(ok=True, **got)


@app.route("/admin/publicaciones/textos", methods=["POST"])
@admin_required
@test_panel_only
def admin_post_texts():
    """Guardar o borrar un texto de un cliente. Devuelve los que quedan."""
    form = request.form
    camp = plan_or_404(form.get("did", type=int))
    if form.get("act") == "borrar":
        SocialText.query.filter_by(campaign_id=camp.id, id=form.get("id", type=int) or 0).delete()
    else:
        text = form.get("texto", "").strip()[:5000]
        if not text:
            return jsonify(ok=False, error="Escribe primero el texto."), 400
        if not SocialText.query.filter_by(campaign_id=camp.id, text=text).first():
            db.session.add(SocialText(campaign_id=camp.id, name=(" ".join(form.get("nombre", "").split()) or " ".join(text.split()))[:60], text=text))
    db.session.commit()
    return jsonify(ok=True, texts=[{"id": t.id, "name": t.name, "text": t.text} for t in SocialText.query.filter_by(campaign_id=camp.id).order_by(SocialText.name)])


# ---------------------------------------------------------------- el visto bueno del cliente
def client_says(p, ok, note=""):
    """El cliente aprueba o pide cambios, desde su página o desde su Claude. Devuelve lo que falta, o nada si está bien."""
    note = (note or "").strip()[:1000]
    if not p.ask or p.status != "programada" or not p.publish_at or p.publish_at <= datetime.utcnow():
        return "Esa publicación ya no espera el visto bueno."
    if not ok and not note:
        return "Escribe qué quieres cambiar."
    if ok and any(not t.choice.get("priv") for t in tt_live(p)):
        return "En TikTok tienes que elegir quién puede ver el vídeo. Hazlo desde la página de la publicación."
    p.ask, p.ask_note = ("ok", "") if ok else ("cambios", note)
    return ""


TT_BAD = "TikTok no responde ahora mismo. Vuelve a cargar esta página en un minuto."


def tt_accounts(p):
    """Lo que TikTok deja ahora en cada cuenta donde va a salir: [{t, c: su cuenta, bad: por qué no se puede}]. Se le pregunta cada vez, como pide TikTok."""
    secs = max([f.seconds or 0 for f in files_of(p)] or [0])
    return [tt_ask(t, A.api_token_for(t.platform, t.handle), secs, "Hay que volver a conectar esta cuenta. Díselo a tu equipo.",
                   "Esta cuenta no admite vídeos tan largos. Díselo a tu equipo.") for t in tt_live(p)]


def tt_ask(t, tok, secs, lost, long):
    """Una cuenta de TikTok, preguntada ahora: {t, c, bad}. «lost» y «long»: qué se dice si no hay permiso o si el vídeo no le cabe."""
    x = {"t": t, "c": {"name": f"@{t.handle}", "user": t.handle, "privs": [], "off": [], "max": 0}, "bad": ""}
    try:
        if not tok or not SP.can(t.platform, tok.scope_set):
            raise SP.Final(lost)
        x["c"] = SP.tt_creator(A.api_access(tok), 8)
        if x["c"]["max"] and secs > x["c"]["max"] + 0.5:
            x["bad"] = long
        elif not x["c"]["privs"]:
            x["bad"] = TT_BAD
    except SP.Final as e:
        x["bad"] = str(e)
    except (official.ApiError, requests.RequestException) as e:
        log.warning("TikTok no dice cómo está @%s: %s", t.handle, nice_error(e))
        x["bad"] = TT_BAD
    return x


def tt_choose(x, form):
    """Lo que ha elegido el dueño de una cuenta de TikTok. Devuelve (lo elegido, qué falta)."""
    k, c = f"tt{x['t'].id}_", x["c"]
    sold = bool(form.get(k + "promo"))
    got = {"text": form.get(k + "text", "").strip().replace("\r\n", "\n")[:SP.CAPTION["tiktok"]], "priv": form.get(k + "priv", ""),
           **{n: bool(form.get(k + n)) and n not in c["off"] for n in ("comment", "duet", "stitch")}, "mine": sold and bool(form.get(k + "mine")), "paid": sold and bool(form.get(k + "paid"))}
    if x["bad"]:
        return got, x["bad"]
    if got["priv"] not in c["privs"]:
        return got, "Elige quién puede ver el vídeo en TikTok."
    if sold and not (got["mine"] or got["paid"]):
        return got, "Di si el vídeo promociona tu marca, a otra marca o las dos cosas."
    if got["paid"] and got["priv"] == "SELF_ONLY":
        return got, "TikTok no deja que un vídeo de una colaboración pagada lo veas solo tú."
    return got, ""


@app.route("/visto-bueno/<token>", methods=["GET", "POST"])
def post_ok(token):
    """La página que ve el cliente, sin entrar en la web: la publicación y dos botones. La dirección no se puede adivinar.
    Si sale en TikTok, aquí elige el dueño de la cuenta quién lo ve y lo demás que TikTok obliga a preguntarle, sin nada marcado de antemano."""
    p = SocialPost.query.filter_by(token=token).first() if re.fullmatch(r"[a-f0-9]{32}", token) else None
    if not p or not p.ask:
        abort(404)
    late, form, tts = p.status != "programada" or p.publish_at <= datetime.utcnow(), request.form, []
    if request.method == "POST" and not late:
        yes, bad = form.get("act") == "ok", ""
        if yes and p.ask != "ok":
            tts = tt_accounts(p)
            for x in tts:
                got, no = tt_choose(x, form)
                x["t"].choice, bad = got if not no else {}, bad or no
        bad = bad or client_says(p, yes, form.get("nota", ""))
        if not bad:
            db.session.commit()
            return redirect(url_for("post_ok", token=token))
        db.session.rollback()
        flash(bad, "error")
        if not yes or not tts:
            return redirect(url_for("post_ok", token=token))      # si falta algo de TikTok, se queda en la página con lo que ya había puesto
    elif request.method == "POST":
        return redirect(url_for("post_ok", token=token))
    if not late and p.ask != "ok" and not tts:
        tts = tt_accounts(p)
    files = [f for f in files_of(p) if not f.gone_at]
    pics = [url_for("post_photo", key=f.key[:-4]) for f in files if f.kind == "foto"] or ([url_for("post_cover", token=p.token)] if p.cover_ok else [])
    return render_template("post_ok.html", p=p, pics=pics, video=any(f.kind == "video" for f in files), nets=list(dict.fromkeys(t.platform for t in p.targets)),
                           late=late, kinds=SP.KINDS, tts=tts, f=form, priv=SP.TT_PRIV, tt_text=text_for(p, "tiktok"), app_tt=p.opts.get("tt_modo") == "app")


@app.route("/visto-bueno/<token>/video")
def post_ok_video(token):
    p = SocialPost.query.filter_by(token=token).first() if re.fullmatch(r"[a-f0-9]{32}", token) else None
    if not p or not p.ask:
        abort(404)
    return _watch(next((f for f in files_of(p) if f.kind == "video"), None))


# ---------------------------------------------------------------- calendario
def todo_items(plan_ids):
    """Lo que tiene que hacer una persona: mirar lo que no ha salido, lo que el cliente quiere cambiar, terminar los vídeos que están en los borradores de
    TikTok y fijar los comentarios (ninguna red deja hacerlo desde fuera). Solo lo usa el conector de Claude. [(qué, publicación, destino)]"""
    T, since = SocialTarget, datetime.utcnow() - timedelta(days=14)
    bad = db.and_(T.status == "error", SocialPost.status.in_(("error", "parcial")))
    late = db.and_(T.done_at >= since, db.or_(T.status == "en_app", T.comment_state == "error", db.and_(T.comment_state == "hecho", T.pinned.is_(False))))
    rows = (T.query.join(SocialPost).filter(SocialPost.campaign_id.in_(plan_ids or [0]), db.or_(bad, late)).order_by(T.id)      # todo en una pregunta: eran cuatro
            .options(contains_eager(T.post)).all())
    fresh = [t for t in rows if t.done_at and t.done_at >= since]
    out = [("error", t.post, t) for t in rows if t.status == "error" and t.post.status in ("error", "parcial")]
    out += [("cambios", p, None) for p in SocialPost.query.filter(SocialPost.campaign_id.in_(plan_ids or [0]), SocialPost.ask == "cambios", SocialPost.status == "programada")]
    out += [("en_app", t.post, t) for t in fresh if t.status == "en_app"]
    out += [("comentario", t.post, t) for t in fresh if t.comment_state == "error"]
    return out + [("fijar", t.post, t) for t in fresh if t.comment_state == "hecho" and t.pinned is False]


def target_name(t):
    """El nombre de la cuenta de un destino: el de la página si es de Facebook (su dirección es un número)."""
    acc = CampaignAccount.query.filter_by(platform=t.platform, handle=t.handle, campaign_id=t.post.campaign_id).first() if t.handle.isdigit() else None
    return who(acc) if acc else f"@{t.handle}"


app.jinja_env.globals.update(target_name=target_name, NETS=official.LABELS, tt_drafts=SP.DRAFTS)


# ---------------------------------------------------------------- publicar a su hora
def settle(post):
    """El estado de la publicación según cómo ha ido en cada red."""
    st = [t.status for t in post.targets]
    if any(x in ("pendiente", "publicando") for x in st):
        post.status = "publicando"
    elif all(x == "error" for x in st):
        post.status = "error"
    else:
        post.status = "parcial" if "error" in st else "publicada"


def _final(e):
    """¿Es un fallo que no se arregla reintentando? (falta un permiso, la cuenta se ha desconectado…)"""
    return isinstance(e, SP.Final) or getattr(e, "expired", False) or bool(re.search(
        r"\((401|403)\)|OAuthException.{0,40}\"code\":\s?(10|190|200)\b|#(10|200)\)|scope_not_authorized|insufficientPermissions", str(e)))


class Held(dict):
    """Un archivo que solo se baja de Bunny si de verdad hace falta (mirar si la red ha terminado no lo necesita)."""

    def __init__(self, f, local, **kw):
        super().__init__(kind=f.kind, size=f.size, seconds=f.seconds or 0, w=f.width or 0, h=f.height or 0, **kw)
        self.f, self.local = f, local

    def __missing__(self, key):
        if key != "path":
            raise KeyError(key)
        if self.f.id not in self.local:
            path = _tmp(f"salida-{secrets.token_hex(6)}{os.path.splitext(self.f.key)[1]}")
            self.local[self.f.id] = path
            file_get(self.f.key, path)
        self["path"] = self.local[self.f.id]
        return self["path"]


def run_target(t, now=None, local=None, tok=None):
    """Da un paso en una cuenta. Devuelve True si ha terminado (bien o mal). «tok»: la conexión de un clipper, que es solo suya."""
    now, local, post = now or datetime.utcnow(), {} if local is None else local, t.post

    def fail(msg):
        t.status, t.error, t.done_at = "error", msg[:400], now
        return True
    if t.platform not in social.publish_on() and not (isinstance(t, ClipperPost) and clipper_posts.trying(t.user_id)):
        return fail("Publicar en esta red está apagado en Ajustes.")
    if t.platform in MUST_ASK and post.ask != "ok":
        return fail("Falta el visto bueno del cliente.")
    if t in tt_live(post) and not t.choice.get("priv"):
        return fail("El cliente no ha elegido quién ve el vídeo en TikTok: vuelve a pedirle el visto bueno.")
    if t.status == "pendiente" and not t.tries and now - post.publish_at > LATE:
        return fail("La web estaba parada a esa hora y no se ha publicado con retraso. Ponle otra hora.")
    if not tok:                                            # el permiso que da un clipper en «Programar» no vale para las publicaciones del equipo
        tok = A.api_token_for(t.platform, t.handle)
        tok = None if tok and clipper_posts.only_theirs(tok) else tok
    if not tok or not SP.can(t.platform, tok.scope_set):
        return fail("Hay que volver a conectar la cuenta y dar permiso para publicar.")
    files = files_of(post)
    if len(files) < len(post.files) or any(f.gone_at for f in files):
        return fail("El archivo ya no está guardado: súbelo otra vez.")
    t.status, t.started_at = "publicando", t.started_at or now
    st, o = json.loads(t.state or "{}"), post.opts
    db.session.commit()

    def save(s):
        t.state = json.dumps(s)
        db.session.commit()
    ig = "?ig=" + ("recortar" if o.get("ig_fit") else "bandas") if t.platform == "instagram" and post.kind != "historia" else ""
    m = {"kind": post.kind, "caption": text_for(post, t.platform), "title": post.title, "link": post.link, "opts": o,
         "files": [Held(f, local, alt=(o.get("alt") or {}).get(str(f.id), ""), url=A.public_url(f"/publicar/foto/{f.key[:-4]}.jpg{ig}") if f.kind == "foto" else "") for f in files],
         "handle": t.handle, "tt": t.choice if t in tt_live(post) else None,
         "cover": post.cover if post.cover_ok else None, "cover_ms": post.cover_ms, "cover_url": A.public_url(f"/publicar/{post.token}.jpg") if post.cover_ok else ""}
    try:
        r = SP.publish(t.platform, A.api_access(tok), tok.ext_id, m, st, save)
    except Exception as e:  # noqa: BLE001 — un fallo en una red no para las demás
        db.session.rollback()
        why = str(e)[:380] if isinstance(e, SP.Final) else nice_error(e)
        log.warning("No se pudo publicar %s en %s @%s: %s", t.post_id, t.platform, t.handle, why)
        t.tries, t.error = (t.tries or 0) + 1, why
        if t.tries >= TRIES or _final(e):
            return fail(why)
        t.next_at = now + timedelta(minutes=2 * 3 ** (t.tries - 1))
        return False
    if "wait" in r:
        if now - t.started_at > STUCK:
            return fail(f"{official.LABELS[t.platform]} lleva demasiado tiempo procesándolo.")
        t.next_at = now + timedelta(seconds=r["wait"])
        return False
    t.ext_id, t.url, t.done_at, t.next_at = str(r.get("id") or "")[:120], (r.get("url") or "")[:500], now, now
    t.error, t.status, t.tries = st.get("note", "")[:400], "en_app" if r.get("draft") else "publicada", 0
    return True


def run_comment(t, now=None):
    """El primer comentario, en cuanto está publicado."""
    now = now or datetime.utcnow()
    tok = A.api_token_for(t.platform, t.handle)
    if not tok or not social_api.can("comment", t.platform, tok.scope_set):
        t.comment_state, t.error = "error", "Falta el permiso para comentar: vuelve a conectar la cuenta."
        return
    try:
        t.comment_id = SP.comment(t.platform, A.api_access(tok), t.ext_id, t.post.first_comment)[:120]
        t.comment_state = "hecho"
    except Exception as e:  # noqa: BLE001
        t.tries = (t.tries or 0) + 1
        t.error = f"Primer comentario: {nice_error(e)}"[:400]
        # si se corta esperando la respuesta, puede que esté puesto: mejor mirarlo que ponerlo dos veces
        if isinstance(e, requests.RequestException) or t.tries >= TRIES or _final(e):
            t.comment_state = "error"
        else:
            t.next_at = now + timedelta(minutes=2)


def tell_fail(post):
    """Un correo a cada admin que ve «Publicaciones» cuando algo no ha salido."""
    if not A.mail_ready():
        return
    name, link = post.campaign.artist, A.public_url(f"/admin/publicaciones/{post.id}")
    lines = [f"{official.LABELS[t.platform]} · {target_name(t)}: {t.error}" for t in post.targets if t.status == "error"]
    html = A.mail_html("Una publicación no ha salido", lines, ("Verlo en el panel", link))
    for u in A.User.query.filter_by(is_admin=True).order_by(A.User.id):
        if u.email and not A.is_demo(u) and A.admin_can("admin_posts", u) and post.campaign.private_to in (None, u.id):
            A.send_mail(u.email, f"{name}: una publicación no ha salido", "\n".join(lines + ["", link]), html=html, kind="publicar", user_id=u.id)


def run_posts(now=None):
    """Una pasada: publica lo que ya toca y pone los comentarios pendientes. La llama el proceso del reloj cada 20 segundos."""
    now, n, local = now or datetime.utcnow(), 0, {}
    for p in SocialPost.query.filter(SocialPost.status == "programada", SocialPost.ask.in_(("pedido", "cambios")), SocialPost.publish_at <= now).all():
        for t in p.targets:
            t.status, t.error, t.done_at = "error", "El cliente no le dio el visto bueno a tiempo.", now
        settle(p)
        db.session.commit()
        tell_fail(p)
    due = (SocialTarget.query.join(SocialPost).filter(SocialTarget.status.in_(("pendiente", "publicando")), SocialTarget.next_at <= now,
                                                      SocialPost.status.in_(("programada", "publicando")), db.or_(SocialPost.ask.is_(None), SocialPost.ask.in_(("", "ok"))))
           .order_by(SocialTarget.next_at, SocialTarget.post_id, SocialTarget.id).limit(20).all())
    try:
        for t in due:
            run_target(t, now, local)
            settle(t.post)
            db.session.commit()
            n += 1
            if t.post.status in ("error", "parcial"):        # ya han terminado todas sus redes y alguna no ha podido
                tell_fail(t.post)
    finally:
        for path in local.values():
            if os.path.exists(path):
                os.remove(path)
    for t in SocialTarget.query.filter(SocialTarget.comment_state == "pendiente", SocialTarget.status == "publicada", SocialTarget.next_at <= now).limit(20).all():
        run_comment(t, now)
        db.session.commit()
        n += 1
    return n


def clean_files(now=None):
    """Borra de Bunny lo ya publicado (a los KEEP_DAYS días) y lo que se subió y no se usó."""
    now, n = now or datetime.utcnow(), 0
    old = SocialFile.query.filter(SocialFile.gone_at.is_(None), SocialFile.created_at < now - timedelta(days=ORPHAN_DAYS)).all()
    keep = set()
    for p in SocialPost.query.options(selectinload(SocialPost.targets)) if old else ():
        if p.status in ("borrador", "programada", "publicando") or any((t.done_at or p.created_at) > now - timedelta(days=KEEP_DAYS) for t in p.targets):
            keep.update(p.files)
    for p in ClipperPost.query if old else ():
        if p.status in ("pendiente", "publicando") or (p.done_at or p.created_at) > now - timedelta(days=KEEP_DAYS):
            keep.add(p.file_id)
    for f in old:
        if f.id not in keep and file_del(f.key):
            f.gone_at = now
            n += 1
    db.session.commit()
    return n


def _daily_clean():
    day = f"{datetime.utcnow():%Y-%m-%d}"
    if get_setting("social_clean") != day:
        set_setting("social_clean", day)
        db.session.commit()
        clean_files()


import clipper_posts  # noqa: E402 — al final: usa todo lo de arriba

"""Publicar con las APIs oficiales de cada red (28 dic, Felipe: «un Metricool propio»; 29 dic, Mustapha: «con todas las funciones posibles»).

Aquí solo se habla con las redes: nada de base de datos ni de páginas. Lo usa social_posts.py.
Publicar va por pasos y cada paso se guarda (`save`): si la web se reinicia a mitad, se sigue donde iba y no se publica dos veces.
`publish(red, access, cuenta, m, st, save)` devuelve:
- {"wait": segundos}                 → la red está procesando; se vuelve a mirar luego.
- {"id": número, "url": enlace}      → publicado.
- {"id": número, "draft": True}      → TikTok: el vídeo está en los borradores de la app y lo publica la persona.
En TikTok hay dos maneras: directo a la cuenta, con lo que eligió su dueño al dar el visto bueno (m["tt"]), o a los borradores de la app.
«m» es lo que se publica: kind (video · foto · carrusel · historia · texto), files [{kind, path, url, size, seconds, w, h, alt}], caption, title, link,
cover (bytes JPEG), cover_url, cover_ms y opts (las opciones de cada red). Los vídeos se mandan directamente a la red; las fotos, Instagram las
descarga de su enlace («url»), que no se puede adivinar.
"""
import json
import struct

import requests

import official
from official import ApiError, FB_GRAPH, _check, _ig, ig_via_fb

UP_TIMEOUT = (15, 900)          # subir un vídeo puede tardar
TIMEOUT = official.TIMEOUT
GRAPH = "https://graph.facebook.com/v27.0"          # publicar usa lo más nuevo de Meta: las encuestas y los reels de prueba no están en versiones viejas
YT = "https://www.googleapis.com/youtube/v3"
YT_UP = "https://www.googleapis.com/upload/youtube/v3"
TT = "https://open.tiktokapis.com/v2"

# Permisos de más que hacen falta para publicar (los de leer están en official.SCOPES)
SCOPES = {"instagram": ("instagram_content_publish",), "facebook": ("pages_manage_posts",),
          "youtube": ("https://www.googleapis.com/auth/youtube.upload",), "tiktok": ("video.publish",)}      # lo mínimo: es lo que miran al revisar la app (31 dic)
YT_ALL = "https://www.googleapis.com/auth/youtube.force-ssl"        # el de contestar comentarios: también deja subir
DRAFTS = "video.upload" in SCOPES["tiktok"]                          # TikTok a los borradores de la app: Mustapha no los quiere (31 dic: «nada de borradores»)
KINDS = {"video": "Vídeo", "foto": "Foto", "carrusel": "Carrusel", "historia": "Historia", "texto": "Texto"}
WHERE = {"instagram": ("video", "foto", "carrusel", "historia"), "facebook": tuple(KINDS), "youtube": ("video",), "tiktok": ("video",)}
CAPTION = {"instagram": 2200, "facebook": 5000, "youtube": 4900, "tiktok": 2200}
DAY = {"instagram": 100, "facebook": 30, "tiktok": 15}            # publicaciones por cuenta que admite cada red en 24 horas
TT_DRAFTS = 5                                                     # en TikTok, cuando van a los borradores
MAX_ITEMS = 20                                                    # fotos y vídeos de un carrusel
TALL, WIDE = 4 / 5, 1.91                                          # lo más alto y lo más ancho que admite una foto en Instagram


class Final(ApiError):
    """Un fallo que no se arregla volviendo a intentarlo solo: lo tiene que mirar una persona."""


def scopes(platform):
    if platform == "instagram" and not ig_via_fb():
        return ("instagram_business_content_publish",)
    return SCOPES.get(platform, ())


def can(platform, given):
    """¿Deja esta conexión publicar? «given»: los permisos que se dieron al conectar."""
    need, given = scopes(platform), set(given or ())
    return bool(need) and (set(need) <= given or platform == "youtube" and YT_ALL in given)


def _long(n):
    return f"{n} segundos" if n < 120 else f"{n // 60} minutos"


def problems(platform, kind, files):
    """Por qué algo no cabe en una red, dicho en claro. Lista vacía si cabe."""
    name, out = official.LABELS[platform], []
    if kind not in WHERE[platform]:
        return [f"{name} no admite {'fotos sueltas' if kind == 'foto' else 'carruseles' if kind == 'carrusel' else 'historias' if kind == 'historia' else 'publicaciones de solo texto'} desde fuera."]
    vids = [f for f in files if f["kind"] == "video"]
    if platform == "facebook" and kind == "carrusel" and vids:
        out.append("Facebook no admite vídeos dentro de un carrusel: deja solo fotos o quita Facebook.")
    lo, hi, mb = {"instagram": (3, 60 if kind != "video" else 900, 100 if kind == "historia" else 300), "facebook": (3, 60 if kind == "historia" else 1200, 1000),
                  "youtube": (1, 900, 4000), "tiktok": (3, 600, 4000)}[platform]
    for f in vids:
        if f["seconds"] and f["seconds"] < lo:
            out.append(f"{name} pide vídeos de {lo} segundos o más.")
        elif f["seconds"] and f["seconds"] > hi + 0.5:
            out.append(f"{name} no admite {'historias' if kind == 'historia' else 'vídeos'} de más de {_long(hi)}{' en un carrusel' if kind == 'carrusel' else ''}.")
        if f["size"] > mb * 1024 * 1024:
            out.append(f"{name} no admite {'historias' if kind == 'historia' else 'archivos'} de más de {mb} MB.")
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- el archivo de vídeo
def _boxes(f, start, end):
    """Las cajas de un MP4 entre dos posiciones: (tipo, dónde empieza, dónde empieza su contenido, tamaño)."""
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        size, kind = struct.unpack(">I4s", f.read(8))
        body = pos + 8
        if size == 1:
            size, body = struct.unpack(">Q", f.read(8))[0], pos + 16
        elif size == 0:
            size = end - pos
        if size < 8 or pos + size > end:
            return
        yield kind, pos, body, size
        pos += size


def video_info(path):
    """{seconds, width, height, front} de un MP4 o MOV; None si no es un vídeo válido. front: el índice va al principio."""
    import os
    n = os.path.getsize(path)
    with open(path, "rb") as f:
        top = {}
        for kind, pos, body, size in _boxes(f, 0, n):
            top.setdefault(kind, (pos, body, size))
        if b"ftyp" not in top or b"moov" not in top or b"mdat" not in top:
            return None
        out = {"seconds": 0.0, "width": 0, "height": 0, "front": top[b"moov"][0] < top[b"mdat"][0]}
        pos, body, size = top[b"moov"]
        for kind, p, b, s in _boxes(f, body, pos + size):
            if kind == b"mvhd":
                f.seek(b)
                h = f.read(32)
                scale, ticks = struct.unpack(">IQ", h[20:32]) if h[0] == 1 else struct.unpack(">II", h[12:20])
                out["seconds"] = round(ticks / scale, 2) if scale else 0.0
            elif kind == b"trak":
                for k2, p2, b2, s2 in _boxes(f, b, p + s):
                    if k2 == b"tkhd":
                        f.seek(p2 + s2 - 8)
                        w, hgt = (x >> 16 for x in struct.unpack(">II", f.read(8)))
                        f.seek(b2)
                        ver = f.read(1)[0]
                        f.seek(b2 + (52 if ver == 1 else 40))
                        a, bb = struct.unpack(">ii", f.read(8))          # vídeo de móvil guardado tumbado y girado 90°
                        if w and hgt and w * hgt > out["width"] * out["height"]:
                            out["width"], out["height"] = (hgt, w) if a == 0 and bb != 0 else (w, hgt)
        return out if out["seconds"] else None


def index_first(src, dst):
    """Copia un MP4 poniendo el índice (moov) al principio, como piden Instagram y los navegadores. No toca la imagen."""
    import os
    import shutil
    n = os.path.getsize(src)
    with open(src, "rb") as f:
        top = [(k, p, b, s) for k, p, b, s in _boxes(f, 0, n)]
        moov = next(x for x in top if x[0] == b"moov")
        f.seek(moov[1])
        data = bytearray(f.read(moov[3]))
        head = [x for x in top if x[0] == b"ftyp"]
        mdat = min(x[1] for x in top if x[0] == b"mdat")
        if moov[1] < mdat:
            shutil.copyfile(src, dst)
            return
        shift = len(data)

        def fix(a, b):                                       # las posiciones de cada trozo se corren lo que ocupa el índice
            pos = a
            while pos + 8 <= b:
                size, kind = struct.unpack(">I4s", data[pos:pos + 8])
                if size < 8 or pos + size > b:
                    return
                if kind in (b"trak", b"mdia", b"minf", b"stbl"):
                    fix(pos + 8, pos + size)
                elif kind in (b"stco", b"co64"):
                    fmt, step = (">I", 4) if kind == b"stco" else (">Q", 8)
                    count = struct.unpack(">I", data[pos + 12:pos + 16])[0]
                    for i in range(count):
                        at = pos + 16 + i * step
                        old = struct.unpack(fmt, data[at:at + step])[0]
                        data[at:at + step] = struct.pack(fmt, old + shift)
                pos += size
        fix(8 if struct.unpack(">I", data[:4])[0] != 1 else 16, len(data))
        with open(dst, "wb") as g:
            end = 0
            if head:
                f.seek(head[0][1])
                g.write(f.read(head[0][3]))
                end = head[0][1] + head[0][3]
            g.write(data)
            for a, b in ((end, moov[1]), (moov[1] + moov[3], n)):
                f.seek(a)
                left = b - a
                while left > 0:
                    part = f.read(min(1 << 20, left))
                    if not part:
                        break
                    g.write(part)
                    left -= len(part)


# ---------------------------------------------------------------- publicar
def _post(url, what, **kw):
    kw.setdefault("timeout", TIMEOUT)
    return _check(requests.post(url, **kw), what)


def _get(url, what, token, **q):
    return _check(requests.get(url, params={**q, "access_token": token}, timeout=TIMEOUT), what)


def _rupload(url, token, f, what):
    with open(f["path"], "rb") as fh:
        return _post(url, what, data=fh, timeout=UP_TIMEOUT,
                     headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(f["size"]), "Content-Type": "application/octet-stream"})


def _once(st, save, step, name, fn):
    """Un paso que publica de verdad y que la red no deja comprobar después. Si se corta esperando la respuesta, no se repite: podría salir dos veces."""
    if st.get("try") == step:
        raise Final(f"{name}: se cortó justo al publicar y puede que haya salido. Míralo en la cuenta antes de volver a intentarlo.")
    st["try"] = step
    save(st)
    try:
        out = fn()
    except ApiError:                                         # la red ha dicho que no: no ha salido
        st.pop("try", None)
        save(st)
        raise
    st.pop("try", None)
    return out


def _again(st, save, msg):
    """La red no ha podido con el archivo: si alguien vuelve a intentarlo, se empieza de cero."""
    st.clear()
    save(st)
    raise Final(msg)


def _names(text, n):
    """«@ana, luis» → ["ana", "luis"]"""
    return [x.strip().lstrip("@") for x in (text or "").replace("\n", ",").replace(" ", ",").split(",") if x.strip().lstrip("@")][:n]


def _ig_opts(kind, video, m):
    """Las opciones de Instagram que valen para este tipo de publicación."""
    o, q = m["opts"], {}
    tags, friends = _names(o.get("ig_tags"), 20), _names(o.get("ig_collab"), 3)
    if tags:                                                 # en una foto hay que decir dónde va cada etiqueta: en fila, abajo
        q["user_tags"] = json.dumps([{"username": t, **({} if video else {"x": round((i + 1) / (len(tags) + 1), 2), "y": 0.85})} for i, t in enumerate(tags)])
    if kind == "historia":
        return q
    q["caption"] = m["caption"]
    if o.get("ia"):
        q["is_ai_generated"] = "true"
    if friends:
        q["collaborators"] = json.dumps(friends)
    if ig_via_fb():                                          # solo entrando con Facebook
        if o.get("pago"):
            q["is_paid_partnership"] = "true"
        poll = [x.strip()[:25] for x in (o.get("ig_poll") or "").split("\n") if x.strip()][:4]
        if len(poll) > 1 and m["caption"]:
            q["poll_attachment"] = json.dumps({f"option_{'abcd'[i]}": x for i, x in enumerate(poll)}, ensure_ascii=False)
    if kind == "video":
        q["share_to_feed"] = "false" if o.get("ig_nofeed") else "true"
        if ig_via_fb() and str(o.get("ig_song") or "").isdigit():      # una canción de la biblioteca de Instagram
            loud = {k: min(100, max(1, int(o[f]))) for k, f in (("audio_volume", "ig_song_vol"), ("video_volume", "ig_video_vol")) if str(o.get(f) or "").isdigit()}
            q["audio_configuration"] = json.dumps({"audio_id": o["ig_song"], **loud})
        elif o.get("ig_audio"):
            q["audio_name"] = o["ig_audio"][:80]
        if o.get("ig_trial"):
            q["trial_params"] = json.dumps({"graduation_strategy": "SS_PERFORMANCE" if o["ig_trial"] == "auto" else "MANUAL"})
            q.pop("collaborators", None)
        if m.get("cover_url"):
            q["cover_url"] = m["cover_url"]
        elif m.get("cover_ms"):
            q["thumb_offset"] = int(m["cover_ms"])
    return q


def _instagram(access, account, m, st, save):
    base, node, token = _ig(access)
    base = GRAPH if base == FB_GRAPH else base
    kind, many = m["kind"], m["kind"] == "carrusel"

    def box(q):
        return _post(f"{base}/{node}/media", "Instagram", data={**q, "access_token": token})

    def done(bid):
        """¿Lista para publicar? None: ya está publicada."""
        d = _get(f"{base}/{bid}", "Instagram", token, fields="status_code,status")
        code = d.get("status_code")
        if code in ("ERROR", "EXPIRED"):
            _again(st, save, f"Instagram: no ha podido procesar {'la foto' if kind == 'foto' else 'el archivo'} ({d.get('status') or code})")
        return None if code == "PUBLISHED" else code == "FINISHED"
    boxes = st.setdefault("boxes", [])
    while len(boxes) < len(m["files"]):
        f = m["files"][len(boxes)]
        video = f["kind"] == "video"
        q = {"upload_type": "resumable"} if video else {"image_url": f["url"]}
        if video or kind == "historia":
            q["media_type"] = "STORIES" if kind == "historia" else "VIDEO" if many else "REELS"
        if not video and f.get("alt") and kind != "historia":
            q["alt_text"] = f["alt"][:1000]
        q.update({"is_carousel_item": "true"} if many else _ig_opts(kind, video, m))
        if many and not boxes:                               # en un carrusel las etiquetas van foto a foto: en la primera
            q.update(_ig_opts("historia", video, m))
        d = box(q)
        boxes.append({"id": d["id"], "uri": d.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH.rsplit('/', 1)[-1]}/{d['id']}", "sent": not video})
        save(st)
    for b, f in zip(boxes, m["files"]):
        if not b["sent"]:
            _rupload(b["uri"], token, f, "Instagram")
            b["sent"] = True
            save(st)
    if many and not st.get("box"):
        if not all([done(b["id"]) for b in boxes]):
            return {"wait": 20}
        q = _ig_opts(kind, False, m)
        q.pop("user_tags", None)
        st["box"] = box({"media_type": "CAROUSEL", "children": ",".join(b["id"] for b in boxes), **q})["id"]
        save(st)
    bid = st.get("box") or boxes[0]["id"]
    ok = done(bid)
    if ok is None:                                           # se publicó, pero nos quedamos sin la respuesta: es lo más nuevo
        last = (_get(f"{base}/{node}/{'stories' if kind == 'historia' else 'media'}", "Instagram", token, fields="id,permalink", limit=1).get("data") or [{}])[0]
        return {"id": last.get("id", ""), "url": last.get("permalink", "")}
    if not ok:
        return {"wait": 30 if any(f["kind"] == "video" for f in m["files"]) else 5}
    mid = _post(f"{base}/{node}/media_publish", "Instagram", data={"creation_id": bid, "access_token": token}, timeout=(15, 90))["id"]
    st["id"] = mid
    save(st)
    try:
        link = _get(f"{base}/{mid}", "Instagram", token, fields="permalink").get("permalink", "")
    except (ApiError, requests.RequestException):
        link = ""
    return {"id": mid, "url": link}


def _fb_photo(account, access, f, **q):
    with open(f["path"], "rb") as fh:
        return _post(f"{GRAPH}/{account}/photos", "Facebook", data={**q, "access_token": access}, files={"source": ("foto.jpg", fh.read(), "image/jpeg")}, timeout=(15, 120))


def _facebook(access, account, m, st, save):
    kind, page = m["kind"], f"{GRAPH}/{account}"
    if kind == "video":
        f = m["files"][0]
        return (_fb_reel if f["seconds"] <= 90 and f["h"] >= f["w"] else _fb_video)(access, page, m, st, save)
    if kind == "historia":
        f = m["files"][0]
        if f["kind"] == "video":
            return _fb_story(access, page, f, st, save)
        if not st.get("photo"):
            st["photo"] = _fb_photo(account, access, f, published="false")["id"]
            save(st)
        d = _once(st, save, "historia", "Facebook", lambda: _post(f"{page}/photo_stories", "Facebook", data={"photo_id": st["photo"], "access_token": access}))
        return {"id": str(d.get("post_id") or st["photo"]), "url": ""}
    if kind == "foto":
        f = m["files"][0]
        d = _once(st, save, "foto", "Facebook", lambda: _fb_photo(account, access, f, message=m["caption"], **({"alt_text_custom": f["alt"]} if f.get("alt") else {})))
        pid = str(d.get("post_id") or d["id"])
        return {"id": pid, "url": f"https://www.facebook.com/{pid}"}
    q = {"message": m["caption"], "access_token": access}
    if kind == "carrusel":
        ids = st.setdefault("photos", [])
        while len(ids) < len(m["files"]):
            f = m["files"][len(ids)]
            ids.append(_fb_photo(account, access, f, published="false", **({"alt_text_custom": f["alt"]} if f.get("alt") else {}))["id"])
            save(st)
        q.update({f"attached_media[{i}]": json.dumps({"media_fbid": x}) for i, x in enumerate(ids)})
    elif m.get("link"):
        q["link"] = m["link"]
    pid = str(_once(st, save, "texto", "Facebook", lambda: _post(f"{page}/feed", "Facebook", data=q, timeout=(15, 90)))["id"])
    return {"id": pid, "url": f"https://www.facebook.com/{pid}"}


def _fb_status(access, vid, st, save):
    """¿Ha terminado Facebook con el vídeo? Devuelve sus datos, o None si aún no."""
    d = _get(f"{GRAPH}/{vid}", "Facebook", access, fields="status,permalink_url")
    s = d.get("status") or {}
    for step in ("uploading_phase", "processing_phase", "publishing_phase"):
        if (s.get(step) or {}).get("status") == "error":
            why = ((s[step].get("errors") or [s[step].get("error") or {}])[0] or {}).get("message", "")
            _again(st, save, f"Facebook: no ha podido procesar el vídeo {why}".strip())
    if s.get("video_status") == "error":
        _again(st, save, "Facebook: no ha podido procesar el vídeo")
    return d if s.get("video_status") == "ready" or (s.get("publishing_phase") or {}).get("status") == "complete" else None


def _fb_end(access, m, st, save, link):
    """Lo último de un vídeo de Facebook: esperar a que esté, ponerle la portada y dar su enlace."""
    d = _fb_status(access, st["vid"], st, save)
    if not d:
        return {"wait": 30}
    if m.get("cover") and not st.get("cover"):
        try:                                                 # sin la portada, el vídeo se queda publicado igual
            _post(f"{GRAPH}/{st['vid']}/thumbnails", "Facebook", data={"is_preferred": "true", "access_token": access},
                  files={"source": ("portada.jpg", m["cover"], "image/jpeg")}, timeout=(15, 60))
        except (ApiError, requests.RequestException):
            st["note"] = "Facebook no ha aceptado la portada: ha salido con la suya."
        st["cover"] = True
        save(st)
    p = d.get("permalink_url") or ""
    return {"id": st["vid"], "url": ("https://www.facebook.com" + p if p.startswith("/") else p) or link}


def _fb_reel(access, page, m, st, save):
    if not st.get("vid"):
        d = _post(f"{page}/video_reels", "Facebook", data={"upload_phase": "start", "access_token": access})
        st.update(vid=str(d["video_id"]), uri=d.get("upload_url") or f"https://rupload.facebook.com/video-upload/{GRAPH.rsplit('/', 1)[-1]}/{d['video_id']}")
        save(st)
    if not st.get("sent"):
        _rupload(st["uri"], access, m["files"][0], "Facebook")
        st["sent"] = True
        save(st)
    if not st.get("end"):
        now = _get(f"{GRAPH}/{st['vid']}", "Facebook", access, fields="status")
        phase = ((now.get("status") or {}).get("publishing_phase") or {}).get("status")
        if phase not in ("complete", "in_progress"):         # si se cortó justo al publicar, no se manda otra vez
            _post(f"{page}/video_reels", "Facebook", timeout=(15, 90), data={
                "upload_phase": "finish", "video_id": st["vid"], "video_state": "PUBLISHED", "description": m["caption"], "title": m.get("title") or "",
                "access_token": access, **({"is_ai_generated": "true"} if m["opts"].get("ia") else {})})
        st["end"] = True
        save(st)
        return {"wait": 20}
    return _fb_end(access, m, st, save, f"https://www.facebook.com/reel/{st['vid']}")


def _fb_video(access, page, m, st, save):
    """Un vídeo largo o apaisado: no cabe como reel y sale como vídeo normal. Se manda a los trozos que pide Facebook."""
    url, f = page.replace("graph.", "graph-video.", 1) + "/videos", m["files"][0]
    if not st.get("ses"):
        d = _post(url, "Facebook", data={"upload_phase": "start", "file_size": f["size"], "access_token": access})
        st.update(ses=str(d["upload_session_id"]), vid=str(d["video_id"]), a=int(d["start_offset"]), b=int(d["end_offset"]))
        save(st)
    with open(f["path"], "rb") as fh:
        while st["a"] < st["b"]:
            fh.seek(st["a"])
            d = _post(url, "Facebook", data={"upload_phase": "transfer", "upload_session_id": st["ses"], "start_offset": st["a"], "access_token": access},
                      files={"video_file_chunk": ("trozo", fh.read(st["b"] - st["a"]), "application/octet-stream")}, timeout=UP_TIMEOUT)
            st.update(a=int(d["start_offset"]), b=int(d["end_offset"]))
            save(st)
    if not st.get("end"):
        _once(st, save, "video", "Facebook", lambda: _post(url, "Facebook", timeout=(15, 90), data={
            "upload_phase": "finish", "upload_session_id": st["ses"], "title": m.get("title") or "", "description": m["caption"], "access_token": access}))
        st["end"] = True
        save(st)
        return {"wait": 30}
    return _fb_end(access, m, st, save, f"https://www.facebook.com/{st['vid']}")


def _fb_story(access, page, f, st, save):
    if not st.get("vid"):
        d = _post(f"{page}/video_stories", "Facebook", data={"upload_phase": "start", "access_token": access})
        st.update(vid=str(d["video_id"]), uri=d["upload_url"])
        save(st)
    if not st.get("sent"):
        _rupload(st["uri"], access, f, "Facebook")
        st["sent"] = True
        save(st)
    d = _once(st, save, "historia", "Facebook", lambda: _post(f"{page}/video_stories", "Facebook", timeout=(15, 90),
                                                              data={"upload_phase": "finish", "video_id": st["vid"], "access_token": access}))
    return {"id": str(d.get("post_id") or st["vid"]), "url": ""}


def _youtube(access, account, m, st, save):
    o, f0 = m["opts"], m["files"][0]
    head = {"Authorization": f"Bearer {access}"}
    if not st.get("id"):
        if not st.get("uri"):
            tags = [t.strip()[:60] for t in (o.get("yt_tags") or "").split(",") if t.strip()][:25]
            body = {"snippet": {"title": (m.get("title") or "Vídeo")[:100], "description": m["caption"][:4900], "categoryId": "22", **({"tags": tags} if tags else {})},
                    "status": {"privacyStatus": o.get("yt_priv") or "public", "selfDeclaredMadeForKids": bool(o.get("yt_kids")), "containsSyntheticMedia": bool(o.get("ia"))}}
            if o.get("pago"):
                body["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
            quiet = {"notifySubscribers": "false"} if o.get("yt_callado") else {}
            r = requests.post(f"{YT_UP}/videos", params={"uploadType": "resumable", "part": ",".join(body), **quiet}, data=json.dumps(body).encode(),
                              headers={**head, "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Length": str(f0["size"]),
                                       "X-Upload-Content-Type": "video/mp4"}, timeout=TIMEOUT)
            if r.status_code >= 400 or not r.headers.get("Location"):
                _check(r, "YouTube")
                raise ApiError("YouTube: no ha dado dónde subir el vídeo")
            st["uri"] = r.headers["Location"]
            save(st)
            start = 0
        else:                                                # se cortó: se pregunta cuánto llegó
            r = requests.put(st["uri"], headers={**head, "Content-Range": f"bytes */{f0['size']}"}, timeout=TIMEOUT)
            if r.status_code in (200, 201):
                st["id"] = r.json()["id"]
                save(st)
                start = None
            elif r.status_code == 308:
                got = r.headers.get("Range", "")
                start = int(got.rsplit("-", 1)[-1]) + 1 if got else 0
            else:
                st.pop("uri", None)
                save(st)
                raise ApiError(f"YouTube: la subida se cortó ({r.status_code})")
        if start is not None:
            with open(f0["path"], "rb") as f:
                f.seek(start)
                h = {**head, "Content-Type": "video/mp4", "Content-Length": str(f0["size"] - start)}
                if start:
                    h["Content-Range"] = f"bytes {start}-{f0['size'] - 1}/{f0['size']}"
                st["id"] = _check(requests.put(st["uri"], data=f, headers=h, timeout=UP_TIMEOUT), "YouTube")["id"]
            save(st)
    url = f"https://www.youtube.com/shorts/{st['id']}" if f0["h"] >= f0["w"] and f0["seconds"] <= 180 else f"https://www.youtube.com/watch?v={st['id']}"
    if m.get("cover") and not st.get("cover"):
        d = _check(requests.get(f"{YT}/videos", params={"part": "status,processingDetails", "id": st["id"]}, headers=head, timeout=TIMEOUT), "YouTube")
        v = (d.get("items") or [{}])[0]
        s = v.get("status") or {}
        if s.get("uploadStatus") in ("failed", "rejected"):
            raise Final(f"YouTube: ha rechazado el vídeo ({s.get('failureReason') or s.get('rejectionReason') or 'sin motivo'})")
        if s.get("uploadStatus") != "processed" and st.get("looks", 0) < 40:
            st["looks"] = st.get("looks", 0) + 1
            save(st)
            return {"wait": 30}
        try:
            _post(f"{YT_UP}/thumbnails/set", "YouTube", params={"videoId": st["id"], "uploadType": "media"}, data=m["cover"],
                  headers={**head, "Content-Type": "image/jpeg"}, timeout=(15, 60))
        except (ApiError, requests.RequestException):
            st["note"] = "YouTube no ha aceptado la portada: ha salido con la suya."
        st["cover"] = True
        save(st)
    return {"id": st["id"], "url": url}


def tt_chunks(size, part=32 * 1024 * 1024):
    """Cómo se parte el vídeo para TikTok: hasta 64 MB de una vez; si no, trozos iguales y el último se lleva lo que sobra."""
    if size <= 64 * 1024 * 1024:
        return size, [(0, size)]
    n = size // part
    return part, [(i * part, (i + 1) * part if i < n - 1 else size) for i in range(n)]


TT_PRIV = {"PUBLIC_TO_EVERYONE": "Todo el mundo", "MUTUAL_FOLLOW_FRIENDS": "Amigos (os seguís los dos)", "FOLLOWER_OF_CREATOR": "Seguidores", "SELF_ONLY": "Solo tú"}
TT_WHY = {      # fallos de TikTok que no se arreglan repitiendo, dichos en claro
    "unaudited_client_can_only_post_to_private_accounts": "todavía no ha aprobado la app para publicar en abierto",
    "spam_risk_too_many_posts": "esa cuenta ya ha publicado hoy todo lo que deja desde fuera",
    "spam_risk_user_banned_from_posting": "no deja publicar a esa cuenta",
    "reached_active_user_cap": "la app ha llegado hoy al máximo de cuentas que admite",
    "privacy_level_option_mismatch": "esa cuenta ya no admite que lo vea quien se eligió. El cliente tiene que volver a dar el visto bueno",
    "scope_not_authorized": "falta el permiso para publicar. Vuelve a conectar la cuenta",
}


def _tt(path, access, body, timeout=TIMEOUT):
    """Una pregunta a la parte de publicar de TikTok. Devuelve su «data»."""
    r = requests.post(f"{TT}/post/publish/{path}/", data=json.dumps(body), timeout=timeout,
                      headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json; charset=UTF-8"})
    try:
        e = (r.json() or {}).get("error") or {}
    except (ValueError, AttributeError):
        e = {}
    if e.get("code") in TT_WHY:
        raise Final(f"TikTok: {TT_WHY[e['code']]}.")
    d = _check(r, "TikTok")
    if e.get("code") not in (None, "", "ok"):
        raise ApiError(f"TikTok: {e.get('message') or e['code']}")
    return d.get("data") or {}


def tt_creator(access, timeout=TIMEOUT):
    """Lo que deja ahora mismo una cuenta de TikTok: su nombre, quién puede ver sus vídeos, qué tiene quitado y cuánto puede durar uno.
    TikTok obliga a preguntarlo cada vez que se enseña la pantalla de publicar."""
    d = _tt("creator_info/query", access, {}, timeout)
    return {"name": d.get("creator_nickname") or d.get("creator_username") or "", "user": d.get("creator_username") or "",
            "privs": [x for x in d.get("privacy_level_options") or [] if x in TT_PRIV], "off": [k for k in ("comment", "duet", "stitch") if d.get(f"{k}_disabled")],
            "max": int(d.get("max_video_post_duration_sec") or 0)}


def _tt_info(access, m):
    """Cómo sale un vídeo publicado directamente: solo lo que eligió el dueño de la cuenta, y nunca algo que su cuenta ya no deje."""
    c, now, secs = m["tt"], tt_creator(access), m["files"][0]["seconds"] or 0
    if c.get("priv") not in now["privs"]:
        raise Final(f"TikTok: {TT_WHY['privacy_level_option_mismatch']}.")
    if now["max"] and secs > now["max"] + 0.5:
        raise Final(f"TikTok: esa cuenta no admite vídeos de más de {_long(now['max'])}.")
    return {"title": (c.get("text") or "")[:CAPTION["tiktok"]], "privacy_level": c["priv"], **{f"disable_{k}": k in now["off"] or not c.get(k) for k in ("comment", "duet", "stitch")},
            "brand_organic_toggle": bool(c.get("mine")), "brand_content_toggle": bool(c.get("paid")), "is_aigc": bool(m["opts"].get("ia")),
            **({"video_cover_timestamp_ms": m["cover_ms"]} if m.get("cover_ms") else {})}


def _tiktok(access, account, m, st, save):
    """Directo a la cuenta si su dueño ya eligió cómo sale (m["tt"]); si no, a los borradores de TikTok y la persona lo termina en la app."""
    f0, live = m["files"][0], bool(m.get("tt"))
    look = lambda: _tt("status/fetch", access, {"publish_id": st["pid"]})  # noqa: E731
    if st.get("pid") and not st.get("sent"):                  # se cortó a mitad: si no llegó entero se empieza otra vez; si llegó, ya está saliendo
        d = look()
        if d.get("status") == "FAILED" or (d.get("status") == "PROCESSING_UPLOAD" and (d.get("uploaded_bytes") or 0) < f0["size"]):
            st.pop("pid")
        else:
            st["sent"] = True
        save(st)
    if not st.get("pid"):
        part, chunks = tt_chunks(f0["size"])
        body = {"source_info": {"source": "FILE_UPLOAD", "video_size": f0["size"], "chunk_size": part, "total_chunk_count": len(chunks)}}
        d = _tt("video/init" if live else "inbox/video/init", access, {"post_info": _tt_info(access, m), **body} if live else body)
        st["pid"] = d["publish_id"]
        save(st)                                              # antes de subir: con el vídeo entero TikTok lo publica solo, y no puede salir dos veces
        with open(f0["path"], "rb") as f:
            for a, b in chunks:
                f.seek(a)
                r = requests.put(d["upload_url"], data=f.read(b - a), timeout=UP_TIMEOUT,
                                 headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {a}-{b - 1}/{f0['size']}"})
                if r.status_code >= 400:
                    raise ApiError(f"TikTok: la subida se cortó ({r.status_code})")
        st["sent"] = True
        save(st)
    d = look()
    s, ids = d.get("status"), d.get("publicaly_available_post_id") or []      # así, mal escrito, lo llama TikTok
    if s == "FAILED":
        _again(st, save, f"TikTok: {d.get('fail_reason') or 'no ha podido procesar el vídeo'}")
    if s == "PUBLISH_COMPLETE" and live and not ids and m["tt"]["priv"] == "PUBLIC_TO_EVERYONE" and st.get("looks", 0) < 10:
        st["looks"] = st.get("looks", 0) + 1                  # ya está: TikTok da el enlace al acabar de revisarlo
        save(st)
        return {"wait": 30}
    if s in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"):
        return {"id": str(ids[0]) if ids else st["pid"], "url": f"https://www.tiktok.com/@{m['handle']}/video/{ids[0]}" if ids and m.get("handle") else "",
                "draft": s == "SEND_TO_USER_INBOX"}
    return {"wait": 20}


def publish(platform, access, account, m, st, save):
    return {"instagram": _instagram, "facebook": _facebook, "youtube": _youtube, "tiktok": _tiktok}[platform](access, account, m, st, save)


def comment(platform, access, media_id, text):
    """Escribe un comentario en algo propio (el primer comentario). Devuelve su número."""
    if platform == "instagram":
        base, _node, token = _ig(access)
        return str(_post(f"{base}/{media_id}/comments", "Instagram", data={"message": text, "access_token": token}).get("id", ""))
    if platform == "facebook":
        return str(_post(f"{GRAPH}/{media_id}/comments", "Facebook", data={"message": text, "access_token": access}).get("id", ""))
    if platform == "youtube":
        d = _post(f"{YT}/commentThreads", "YouTube", params={"part": "snippet"}, data=json.dumps(
            {"snippet": {"videoId": media_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}).encode(),
            headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json; charset=UTF-8"})
        return str(d.get("id", ""))
    raise ApiError("TikTok no deja comentar desde otras webs")

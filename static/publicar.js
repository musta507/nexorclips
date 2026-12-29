/* Publicaciones del panel (29 dic): crear una, subir varias a la vez y mover en el calendario. Solo se carga en el panel nuevo.
   Todo va con delegación para que siga funcionando al cambiar de página con Turbo. */
(function () {
  "use strict";
  var vivo = null;
  function q(s, r) { return (r || document).querySelector(s); }
  function qa(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function azar() { var b = new Uint8Array(12), o = ""; crypto.getRandomValues(b); b.forEach(function (x) { o += ("0" + x.toString(16)).slice(-2); }); return o; }
  function aviso(t, c) { if (window.toast) window.toast(t, c); }
  function tipo(f) { var k = q("[name=kind]:checked", f); return k ? k.value : ""; }
  function esVideo(x) { return x.kind === "video"; }
  function dura(s) { s = Math.round(s); return s < 60 ? s + " s" : Math.floor(s / 60) + ":" + ("0" + s % 60).slice(-2) + " min"; }
  function manda(url, datos) {
    var d = new FormData(); Object.keys(datos).forEach(function (k) { d.append(k, datos[k]); });
    return fetch(url, { method: "POST", body: d, credentials: "same-origin", headers: { "Accept": "application/json" } }).then(function (r) {
      return r.json().then(function (j) { j.status = r.status; return j; });
    });
  }
  function clave(f) { return q("[name=_csrf]", f).value; }

  // ---------- lo que se usa de lo subido, según el tipo (lo demás se guarda por si se vuelve a cambiar) ----------
  function usados(f) {
    var a = f._s.files.filter(function (x) { return !x.err; }), k = tipo(f);
    if (f._s.many) return a;
    if (k === "texto") return [];
    if (k === "carrusel") return a.slice(0, 20);
    if (k === "video") return a.filter(esVideo).slice(-1);
    if (k === "foto") return a.filter(function (x) { return !esVideo(x); }).slice(-1);
    return a.slice(-1);
  }
  function ocupado(f) { return f._s.files.some(function (x) { return x.pct != null && !x.err; }); }
  function redes(f) { return qa("[name=acc]:checked", f).filter(function (x) { return !x.disabled; }).map(function (x) { return x.dataset.net; }); }

  function botones(f) {
    var us = usados(f), no = ocupado(f) || (f._s.many && !us.length);
    qa("[data-so-go]", f).forEach(function (b) { b.disabled = no; });
    q("[name=files]", f).value = us.filter(function (x) { return x.id; }).map(function (x) { return x.id; }).join(",");
  }
  function mini(x) {
    var s = el("span", "so-cv"), u = x.see || x.mini;
    if (u) { var i = el("img"); i.src = u; i.alt = ""; s.appendChild(i); }
    return s;
  }
  function barra(x) { var p = el("span", "so-pg"), i = el("i"), s = el("s"); s.style.width = x.pct + "%"; i.appendChild(s); p.appendChild(i); x.bar = s; return p; }
  function datos(x) { return x.pct != null ? "Subiendo · " + x.pct + " %" : (esVideo(x) ? dura(x.seconds) + " · " : "") + (x.mb ? String(x.mb).replace(".", ",") + " MB" : "") + (esVideo(x) && x.w > x.h ? " · no es vertical" : ""); }
  function boton(txt, label, fn) { var b = el("button", "so-ib", txt); b.type = "button"; b.setAttribute("aria-label", label); b.addEventListener("click", fn); return b; }

  function pinta(f) {
    var S = f._s, k = tipo(f), us = usados(f), box = q("[data-so-items]", f); if (!box) return;
    if (S.many) { filas(f); botones(f); return; }
    var uno = k !== "carrusel";
    box.textContent = ""; box.classList.toggle("so-uno", uno);
    us.forEach(function (x, n) {
      var d = el("div", "so-f"); d.appendChild(mini(x));
      if (uno) { var t = el("span", "so-tx"); t.appendChild(el("b", "", x.name)); x.txt = el("small", "tnum", datos(x)); t.appendChild(x.txt); d.appendChild(t); }
      else d.appendChild(el("em", "tnum", n + 1));
      if (x.pct != null) d.appendChild(barra(x));
      var a = el("span", "so-fa");
      if (!uno && n) a.appendChild(boton("‹", "Mover antes", function () { cambia(f, x, us[n - 1]); }));
      if (!uno && n < us.length - 1) a.appendChild(boton("›", "Mover después", function () { cambia(f, x, us[n + 1]); }));
      a.appendChild(boton("×", "Quitar", function () { quita(f, x); })); d.appendChild(a); box.appendChild(d);
    });
    q("[data-so-media]", f).hidden = k === "texto";
    q("[data-so-drop]", f).classList.toggle("so-min", us.length > 0);
    q("[data-so-pick]", f).textContent = us.length ? (uno ? "Cambiar" : "Añadir más") : { video: "Elegir vídeo", foto: "Elegir foto", carrusel: "Elegir fotos o vídeos", historia: "Elegir foto o vídeo" }[k] || "";
    q("[data-so-hint]", f).textContent = us.length ? "" : { video: "MP4 o MOV, hasta " + f.dataset.max + " MB", foto: "JPG, PNG o WEBP", carrusel: "Entre 2 y 20", historia: "Vertical, vídeos de hasta 60 segundos" }[k] || "";
    alts(f, us); portada(f, us[0]); campos(f); botones(f); vista(f);
  }
  function cambia(f, a, b) { var l = f._s.files, i = l.indexOf(a), j = l.indexOf(b); l[i] = b; l[j] = a; pinta(f); }
  function quita(f, x) {
    var l = f._s.files; x.fuera = true; l.splice(l.indexOf(x), 1);
    if (!f._s.many && esVideo(x)) sinPortada(f);
    pinta(f);
  }
  function alts(f, us) {
    var box = q("[data-so-alts]", f), prev = f._s.data.alt || (f._s.data.alt = {});
    qa("input", box).forEach(function (i) { prev[i.name.slice(4)] = i.value; }); box.textContent = "";
    us.forEach(function (x, n) {
      if (esVideo(x) || !x.id) return;
      var d = el("div", "field"), l = el("label", "", "Descripción de la foto" + (us.length > 1 ? " " + (n + 1) : "") + " para quien no ve"), i = el("input");
      i.name = "alt_" + x.id; i.id = "so-alt" + x.id; i.maxLength = 1000; i.value = prev[x.id] || ""; l.htmlFor = i.id; d.appendChild(l); d.appendChild(i); box.appendChild(d);
    });
  }

  // ---------- qué se enseña según el tipo, el cliente y las cuentas marcadas ----------
  function campos(f) {
    var k = tipo(f), id = q("[data-so-cli]", f).value, S = f._s;
    qa("[data-so-accs]", f).forEach(function (g) {
      var on = g.dataset.soAccs === id; g.hidden = !on;
      qa("[name=acc]", g).forEach(function (i) {
        var cabe = S.many || i.dataset.kinds.split(" ").indexOf(k) >= 0, s = q("small", i.parentNode);
        i.disabled = !on || !cabe; i.parentNode.classList.toggle("so-nk", !cabe);
        s.textContent = cabe ? s.dataset.t : "No admite " + { foto: "fotos sueltas", carrusel: "carruseles", historia: "historias", texto: "solo texto" }[k];
      });
    });
    var nets = redes(f); S.nets = nets;
    if (!nets.length) nets = qa("[name=acc]", f).filter(function (x) { return !x.disabled; }).map(function (x) { return x.dataset.net; });
    var propio = q("[data-so-porred]", f);
    qa("[data-so-net],[data-so-kind]", f).forEach(function (x) {
      var n = x.dataset.soNet, t = x.dataset.soKind;
      x.hidden = !!(n && !n.split(" ").some(function (y) { return nets.indexOf(y) >= 0; })) || !!(t && t.split(" ").indexOf(k) < 0) || (x.hasAttribute("data-so-own") && !propio.checked);
    });
    var tx = q("[data-so-text]", f); if (tx) tx.hidden = k === "historia";
    var op = q("[data-so-opts]", f); if (op) op.hidden = !qa("[data-so-net],[data-so-kind]", op).some(function (x) { return !x.hidden; }) && !q("[data-so-alts]", op).children.length;
    horas(f, id); cuenta(f); if (S.many) plan(f);
  }
  function horas(f, id) {
    var b = q("[data-so-best]", f), h = (f._s.data.hours || {})[id] || []; b.textContent = ""; b.hidden = !h.length;
    if (!h.length) return;
    b.appendChild(el("span", "", "Mejores horas"));
    h.forEach(function (x) {
      var t = ("0" + x[0]).slice(-2) + ":00", c = el("button", "", t); c.type = "button"; c.title = "Sus vídeos de esa hora: " + x[1].toLocaleString("es-ES") + " visitas";
      c.addEventListener("click", function () { if (f._s.many) masHora(f, t); else q("[name=hora]", f).value = t; }); b.appendChild(c);
    });
  }
  function textoDe(f, net) { var p = q("[data-so-porred]", f), o = p && p.checked ? q("[name=txt_" + net + "]", f) : null; return (o && o.value.trim()) || q("[name=caption]", f).value.trim(); }
  function cuenta(f) {
    var n = q("[data-so-n]", f); if (!n) return;
    var L = f._s.data.limits, malas = [], len = q("[name=caption]", f).value.trim().length, top = 5000;
    (f._s.nets || []).forEach(function (x) { top = Math.min(top, L[x]); if (textoDe(f, x).length > L[x] && malas.indexOf(x) < 0) malas.push(x); });
    n.textContent = malas.length ? "No cabe en " + malas.map(function (x) { return f._s.data.names[x]; }).join(" ni en ") : len ? len.toLocaleString("es-ES") + " de " + top.toLocaleString("es-ES") : "";
    n.classList.toggle("bad", malas.length > 0);
  }

  // ---------- cómo queda ----------
  function vista(f) {
    var p = q("[data-so-pv]", f); if (!p) return;
    var S = f._s, k = tipo(f), nets = (S.nets || []).filter(function (x, i, a) { return a.indexOf(x) === i; }), us = usados(f).filter(function (x) { return x.see || x.src || x.mini; });
    p.hidden = !nets.length; if (!nets.length) return;
    if (nets.indexOf(S.net) < 0) S.net = nets[0];
    var tabs = q("[data-so-pvn]", p); tabs.textContent = ""; tabs.hidden = nets.length < 2;
    nets.forEach(function (n) {
      var b = el("button"); b.type = "button"; b.setAttribute("aria-label", S.data.names[n]); b.setAttribute("aria-pressed", String(n === S.net));
      b.innerHTML = q("[data-net=" + n + "] + i", f).outerHTML; b.addEventListener("click", function () { S.net = n; vista(f); }); tabs.appendChild(b);
    });
    var acc = qa("[name=acc]:checked", f).filter(function (x) { return !x.disabled && x.dataset.net === S.net; })[0];
    q("[data-so-pvi]", p).outerHTML = q("[data-net=" + S.net + "] + i", f).outerHTML.replace("<i ", "<i data-so-pvi ");
    q("[data-so-pvu]", p).textContent = acc.dataset.name;
    var m = q("[data-so-pvm]", p), alto = k === "video" || k === "historia", firma = [k, S.net, (q("[name=ig_fit]", f) || {}).value].concat(us.map(function (x) { return x.id || x.see; })).join("|");
    if (m.dataset.f !== firma) {                       // el vídeo no se vuelve a cargar por escribir una letra
      m.dataset.f = firma; m.textContent = ""; m.hidden = k === "texto" || !us.length;
      us.forEach(function (x) {
        var c = el("div"), r = alto ? 9 / 16 : (x.w / x.h) || 1, i;
        if (S.net === "instagram" && !alto) { r = Math.min(Math.max(r, 0.8), 1.91); c.className = q("[name=ig_fit]", f).value ? "cor" : ""; }
        c.style.aspectRatio = r;
        if (esVideo(x) && x.src) { i = el("video"); i.src = x.src; i.controls = true; i.playsInline = true; i.preload = "metadata"; if (x.see || x.mini) i.poster = x.see || x.mini; }
        else { i = el("img"); i.src = x.see || x.mini; i.alt = ""; }
        c.appendChild(i); m.appendChild(c);
      });
    }
    var t = q("[data-so-pvt]", p); t.textContent = k === "historia" ? "" : textoDe(f, S.net); t.hidden = !t.textContent;
  }

  // ---------- portada: un momento del vídeo o una imagen ----------
  function portada(f, x) {
    var c = q("[data-so-cov]", f), v = q("[data-so-vid]", f), si = tipo(f) === "video" && x && esVideo(x) && x.pct == null; c.hidden = !si;
    if (!si) return;
    var u = x.src || ""; if (v.dataset.u === u) return;
    v.dataset.u = u; q("[data-so-frame]", f).hidden = true; if (!u) return;
    v.onloadeddata = function () { q("[data-so-frame]", f).hidden = false; };
    v.onseeked = function () {
      if (!v.videoWidth || !f._s.moviendo) return;
      var l = el("canvas"), k = Math.min(1, 1080 / v.videoWidth); l.width = Math.round(v.videoWidth * k); l.height = Math.round(v.videoHeight * k);
      try { l.getContext("2d").drawImage(v, 0, 0, l.width, l.height); q("[name=cover_shot]", f).value = l.toDataURL("image/jpeg", 0.9); } catch (e) { return; }
      q("[name=cover_ms]", f).value = Math.round(v.currentTime * 1000); q("[name=cover]", f).value = ""; conPortada(f, "");
    };
    v.src = u;
  }
  function conPortada(f, src) {
    var i = q("[data-so-img]", f), v = q("[data-so-vid]", f); q("[name=sin_portada]", f).value = "";
    q("[data-so-nocov]", f).hidden = true; q("[data-so-nc]", f).hidden = false;
    i.hidden = !src; v.hidden = !!src; if (src) i.src = src;
  }
  function sinPortada(f) {
    if (!q("[data-so-nc]", f)) return;
    q("[name=sin_portada]", f).value = "1"; q("[name=cover_shot]", f).value = ""; q("[name=cover]", f).value = ""; q("[name=cover_ms]", f).value = 0; f._s.moviendo = false;
    q("[data-so-img]", f).hidden = q("[data-so-vid]", f).hidden = q("[data-so-nc]", f).hidden = true; q("[data-so-nocov]", f).hidden = false; q("[data-so-at]", f).value = 0;
  }

  // ---------- subir a trozos, un archivo detrás de otro ----------
  // La política de seguridad de la web no deja «blob:»: las fotos se enseñan como «data:» y los vídeos, ya subidos, desde la web
  function leer(file) { return new Promise(function (ok) { var r = new FileReader(); r.onload = function () { ok(r.result); }; r.onerror = function () { ok(""); }; r.readAsDataURL(file); }); }
  function mirada(u) {                                  // la primera imagen del vídeo, para la miniatura
    return new Promise(function (ok) {
      var v = el("video"), listo = function (r) { clearTimeout(t); v.removeAttribute("src"); v.load(); ok(r); }, t = setTimeout(function () { listo(""); }, 12000);
      v.muted = true; v.playsInline = true; v.preload = "auto";
      v.onloadeddata = function () { v.currentTime = Math.min(0.1, v.duration / 2); };
      v.onseeked = function () {
        try { var c = el("canvas"), k = Math.min(1, 400 / Math.max(v.videoWidth, v.videoHeight)); c.width = Math.round(v.videoWidth * k); c.height = Math.round(v.videoHeight * k); c.getContext("2d").drawImage(v, 0, 0, c.width, c.height); listo(c.toDataURL("image/jpeg", 0.82)); }
        catch (e) { listo(""); }
      };
      v.onerror = function () { listo(""); }; v.src = u;
    });
  }
  async function sube(f, x) {
    var file = x.file, size = +f.dataset.chunk, id = azar(), at = 0, fallos = 0;
    if (file.size > +f.dataset.max * 1048576) throw file.name + " pesa más de " + f.dataset.max + " MB. Expórtalo más ligero.";
    while (at < file.size && !x.fuera) {
      var j = null, d = { _csrf: clave(f), id: id, desde: at, total: file.size, nombre: file.name, trozo: file.slice(at, at + size) };
      try { j = await manda(f.dataset.up, d); } catch (e) { /* sin conexión: se repite */ }
      if (j && j.ok && j.file) return j.file;
      if (j && j.ok) { at = j.desde; fallos = 0; x.pct = Math.min(99, Math.round(at / file.size * 100)); if (x.bar) x.bar.style.width = x.pct + "%"; if (x.txt) x.txt.textContent = datos(x); continue; }
      if (j && j.status === 409) { at = j.desde; continue; }
      if (j && j.error) throw j.error;
      if (++fallos > 4) throw "Se ha cortado la conexión. Vuelve a elegir " + file.name + ".";
      await new Promise(function (r) { setTimeout(r, 1500 * fallos); });
    }
  }
  function retrata(f, x) {                              // en su propia cola, para no parar las subidas
    var S = f._s;
    S.fotos = (S.fotos || Promise.resolve()).then(async function () {
      var m = x.fuera ? "" : await mirada(x.src); if (!m) return;
      x.see = m; pinta(f);
      try { await manda(x.src.replace("/video/", "/mini/"), { _csrf: clave(f), mini: m }); } catch (e) { /* se queda el icono */ }
    });
  }
  function error(f, t) { var p = q("[data-so-err]", f); p.textContent = t || ""; p.hidden = !t; }
  async function entra(f, lista) {
    var S = f._s, top = S.many ? 60 : 20, nuevos = Array.prototype.slice.call(lista).filter(function (x) { return /^(video|image)\//.test(x.type); });
    error(f, nuevos.length < lista.length ? "Solo valen vídeos MP4 o MOV y fotos JPG, PNG o WEBP." : "");
    if (S.files.length + nuevos.length > top && (S.many || nuevos.length > 1)) { nuevos = nuevos.slice(0, Math.max(0, top - S.files.length)); error(f, "Como mucho " + top + " archivos."); }
    if (!nuevos.length) return;
    nuevos = nuevos.map(function (a) { var v = a.type.indexOf("video") === 0; return { file: a, name: a.name, kind: v ? "video" : "foto", pct: 0, seconds: 0, mb: 0, see: "" }; });
    if (!S.many) nuevos.forEach(function (x) { if (!esVideo(x)) leer(x.file).then(function (u) { x.see = u; pinta(f); }); });
    if (!S.many) {                                      // el tipo se pone solo según lo que se sube
      var k = tipo(f), a = k;
      if (nuevos.length > 1 && k !== "carrusel") a = "carrusel"; else if (k === "video" && !esVideo(nuevos[0])) a = "foto"; else if (k === "foto" && esVideo(nuevos[0])) a = "video";
      if (a !== k) { if (a === "carrusel") S.files = []; q("[name=kind][value=" + a + "]", f).checked = true; }
      if (a === "video") sinPortada(f);
    }
    S.files = S.files.concat(nuevos); pinta(f);
    S.cola = (S.cola || Promise.resolve()).then(async function () {
      for (var i = 0; i < nuevos.length; i++) {
        var x = nuevos[i]; if (x.fuera) continue;
        try { var r = await sube(f, x); if (r) { x.pct = null; Object.keys(r).forEach(function (c) { x[c] = r[c]; }); if (esVideo(x) && !x.mini) retrata(f, x); } }
        catch (e) { x.err = true; S.files.splice(S.files.indexOf(x), 1); if (x.fila) x.fila.remove(); error(f, typeof e === "string" ? e : "No se ha podido subir " + x.name + "."); }
        pinta(f);
      }
    });
  }

  // ---------- varias a la vez: una fila por archivo y su día ----------
  function filas(f) {
    var box = q("[data-so-items]", f), yt = redes(f).indexOf("youtube") >= 0;
    usados(f).forEach(function (x) {
      if (!x.fila) {
        var d = x.fila = el("div", "so-row"), c = el("div", "so-rowc"), h = el("div", "so-rowh"), t = el("textarea"), i = el("input"); x.dia = el("button", "so-dia tnum"); x.txt = el("small", "tnum");
        t.rows = 2; t.maxLength = 5000; t.placeholder = "Texto"; t.setAttribute("aria-label", "Texto de " + x.name); i.maxLength = 100; i.placeholder = "Título para YouTube"; i.setAttribute("aria-label", "Título para YouTube de " + x.name);
        var w = el("span", "so-rowd"); w.hidden = true; x.fd = el("input"); x.fd.type = "date"; x.fd.setAttribute("aria-label", "Día de " + x.name); x.fh = el("input"); x.fh.type = "time"; x.fh.setAttribute("aria-label", "Hora de " + x.name);
        x.fd.setAttribute("data-so-plan", ""); x.fh.setAttribute("data-so-plan", ""); w.appendChild(x.fd); w.appendChild(x.fh); x.dia.type = "button"; x.dia.title = "Ponerle otro día"; x.dia.addEventListener("click", function () { w.hidden = !w.hidden; if (!w.hidden) x.fd.focus(); });
        x.cap = t; x.tit = i; h.appendChild(x.dia); h.appendChild(x.txt); h.appendChild(boton("×", "Quitar", function () { d.remove(); quita(f, x); }));
        c.appendChild(h); c.appendChild(w); c.appendChild(t); c.appendChild(i); x.cv = mini(x); d.appendChild(x.cv); d.appendChild(c); box.appendChild(d);
      }
      if (!x.cv.firstChild && (x.see || x.mini)) { var n = mini(x); x.cv.replaceWith(n); x.cv = n; }
      if (x.id) { x.cap.name = "txt_" + x.id; x.tit.name = "tit_" + x.id; x.fd.name = "dia_" + x.id; x.fh.name = "hora_" + x.id; }
      if (f._s.hoja) deHoja(f, x);
      x.tit.hidden = !yt || !esVideo(x); x.txt.textContent = [x.name, datos(x)].filter(Boolean).join(" · ");
    });
    plan(f);
  }
  function masHora(f, h) {
    var c = q("[data-so-hours]", f); if (h && qa("input", c).some(function (i) { return i.value === h; })) return;
    var s = el("span"), i = el("input"); i.type = "time"; i.name = "horas"; i.value = h || "12:00"; i.setAttribute("aria-label", "Hora"); i.setAttribute("data-so-plan", "");
    s.appendChild(i); s.appendChild(boton("×", "Quitar esta hora", function () { s.remove(); plan(f); })); c.insertBefore(s, q("[data-so-mash]", c)); plan(f);
  }
  // Una hoja de Excel guardada como CSV: archivo; texto; título; día; hora. Cada fila va al archivo que se llama igual
  function lee(t) {
    var sep = (t.split("\n")[0].match(/;/g) || []).length ? ";" : ",", out = [], r = [], c = "", d = false, i;
    for (i = 0; i < t.length; i++) {
      var h = t[i];
      if (d) { if (h === '"') { if (t[i + 1] === '"') { c += h; i++; } else d = false; } else c += h; }
      else if (h === '"') d = true; else if (h === sep) { r.push(c); c = ""; } else if (h === "\n") { r.push(c); out.push(r); r = []; c = ""; } else if (h !== "\r") c += h;
    }
    if (c || r.length) { r.push(c); out.push(r); }
    return out;
  }
  function llano(s) { return String(s || "").trim().toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }
  function nombre(s) { return llano(s).replace(/\.(mp4|mov|jpe?g|png|webp)$/, ""); }
  function hoja(f, buf) {
    var t; try { t = new TextDecoder("utf-8", { fatal: true }).decode(buf); } catch (e) { t = new TextDecoder("windows-1252").decode(buf); }
    var l = lee(t.replace(/^\ufeff/, "")), cab = (l.shift() || []).map(llano), S = f._s, n = q("[data-so-hojan]", f);
    if (cab.indexOf("archivo") < 0) { error(f, "A esa hoja le falta la columna «archivo». Baja la plantilla y rellénala."); return; }
    error(f, ""); S.hoja = {}; S.files.forEach(function (x) { x.dehoja = false; });
    l.forEach(function (r) { var o = {}; cab.forEach(function (c, i) { o[c] = (r[i] || "").trim(); }); if (o.archivo) S.hoja[nombre(o.archivo)] = o; });
    pinta(f); var si = S.files.filter(function (x) { return x.dehoja; }).length, hay = Object.keys(S.hoja).length;
    n.textContent = si ? "Rellenadas " + si + (si < hay ? (hay - si > 1 ? ". Faltan " + (hay - si) + " archivos por subir." : ". Falta 1 archivo por subir.") : ".") : hay ? "Ahora sube los archivos: se rellenan solos." : "La hoja está vacía.";
  }
  function deHoja(f, x) {
    var o = f._s.hoja[nombre(x.name)]; if (!o || x.dehoja) return; x.dehoja = true;
    if (o.texto) x.cap.value = o.texto; if (o.titulo) x.tit.value = o.titulo.slice(0, 100);
    var d = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/.exec(o.dia || ""), h = /^(\d{1,2})[:.](\d\d)/.exec(o.hora || ""), dos = function (v) { return ("0" + v).slice(-2); };
    if (d) x.fd.value = d[3] + "-" + dos(d[2]) + "-" + dos(d[1]); else if (/^\d{4}-\d\d-\d\d$/.test(o.dia || "")) x.fd.value = o.dia;
    if (h) x.fh.value = dos(h[1]) + ":" + h[2];
  }
  function plantilla(f) {
    var l = [["archivo", "texto", "título", "día", "hora"]].concat(f._s.files.length ? f._s.files.map(function (x) { return [x.name, x.cap ? x.cap.value : "", x.tit ? x.tit.value : "", "", ""]; }) : [["video1.mp4", "Lo que se lee debajo del vídeo", "Solo para YouTube", "", ""]]);
    var a = el("a"); a.download = "publicaciones.csv"; a.href = "data:text/csv;charset=utf-8," + encodeURIComponent("\ufeff" + l.map(function (r) { return r.map(function (c) { return '"' + String(c).replace(/^[=+@-]/, "'$&").replace(/"/g, '""') + '"'; }).join(";"); }).join("\r\n"));
    document.body.appendChild(a); a.click(); a.remove();
  }
  function plan(f) {
    var us = usados(f), s = q("[data-so-sum]", f), hs = qa("[name=horas]", f).map(function (i) { return i.value; }).filter(function (x, i, a) { return x && a.indexOf(x) === i; }).sort();
    var ds = qa("[name=dias]:checked", f).map(function (i) { return +i.value; }), dia = q("[name=dia]", f).value, ahora = new Date().toLocaleString("sv-SE", { timeZone: "Europe/Madrid" }).slice(0, 16), out = [];
    if (dia && hs.length && us.length) {
      var d = new Date(dia + "T12:00:00Z");
      while (out.length < us.length) {
        if (!ds.length || ds.indexOf((d.getUTCDay() + 6) % 7) >= 0) hs.forEach(function (h) { if (d.toISOString().slice(0, 10) + " " + h > ahora) out.push([new Date(d), h]); });
        d = new Date(d.getTime() + 864e5);
      }
    }
    function di(x, sem) { return x.toLocaleDateString("es-ES", { weekday: sem ? "short" : undefined, day: "numeric", month: "short", timeZone: "UTC" }); }
    var libre = 0, todas = out.length ? us.map(function (x) { return x.fd && x.fd.value ? [new Date(x.fd.value + "T12:00:00Z"), x.fh.value || hs[0]] : out[libre++]; }) : [];
    us.forEach(function (x, i) { x.dia.textContent = todas[i] ? di(todas[i][0], true) + ", " + todas[i][1] : ""; });
    todas = todas.map(function (t) { return t[0]; }).sort(function (a, b) { return a - b; });
    s.textContent = todas.length ? us.length + (us.length === 1 ? " publicación, el " + di(todas[0]) : " publicaciones, del " + di(todas[0]) + " al " + di(todas[todas.length - 1])) : "";
  }

  // ---------- textos guardados e IA ----------
  function textos(f) {
    var id = q("[data-so-cli]", f).value, box = q("[data-so-textos]", f), l = (f._s.data.texts || {})[id] || []; if (!box) return; box.textContent = "";
    if (!l.length) box.appendChild(el("p", "hint", "Este cliente aún no tiene ninguno."));
    l.forEach(function (t) {
      var d = el("div", "so-tg"), b = el("button", "", t.name); b.type = "button"; b.title = t.text;
      b.addEventListener("click", function () { var c = q("[data-so-cap]", f); c.value = (c.value.trim() ? c.value.trim() + "\n\n" : "") + t.text; cuenta(f); vista(f); });
      d.appendChild(b); d.appendChild(boton("×", "Borrar «" + t.name + "»", function () { guarda(f, { act: "borrar", id: t.id }); })); box.appendChild(d);
    });
  }
  function guarda(f, extra) {
    var id = q("[data-so-cli]", f).value, d = { _csrf: clave(f), did: id }; Object.keys(extra).forEach(function (k) { d[k] = extra[k]; });
    return manda(f.dataset.textos, d).then(function (j) { if (!j.ok) return aviso(j.error, "error"); (f._s.data.texts || (f._s.data.texts = {}))[id] = j.texts; textos(f); }, function () { aviso("No hay conexión.", "error"); });
  }
  function conIA(f, b) {
    var c = q("[data-so-cap]", f), ojo = q("[data-so-ojo]", f), antes = c.value; b.disabled = true; b.textContent = "Escribiendo…"; ojo.textContent = "";
    manda(f.dataset.ia, { _csrf: clave(f), did: q("[data-so-cli]", f).value, kind: tipo(f), redes: redes(f).join(","), idea: q("[data-so-idea]", f).value, texto: antes }).then(function (j) {
      if (!j.ok) { ojo.textContent = j.error; return; }
      f._s.antes = antes; c.value = j.text; q("[data-so-undo]", f).hidden = !antes; ojo.textContent = j.why ? "Ojo: " + j.why : "";
      var t = q("[name=title]", f); if (!t.value.trim()) t.value = j.title || "";
      cuenta(f); vista(f);
    }, function () { ojo.textContent = "No hay conexión."; }).then(function () { b.disabled = false; b.textContent = "Escribir"; });
  }

  document.addEventListener("change", function (e) {
    var t = e.target, f = t.closest("[data-so-form]"); if (!f || !f._s) return;
    if (t.matches("[data-so-file]")) { entra(f, t.files); t.value = ""; }
    else if (t.matches("[name=kind]")) { error(f, ""); pinta(f); }
    else if (t.matches("[data-so-cli]")) { campos(f); textos(f); if (f._s.many) filas(f); vista(f); }
    else if (t.matches("[name=acc],[data-so-porred]")) { campos(f); if (f._s.many) filas(f); vista(f); }
    else if (t.matches("[name=ig_fit]")) vista(f);
    else if (t.matches("[data-so-rep]")) q("[data-so-veces]", f).hidden = t.value === "0";
    else if (t.matches("[data-so-plan]")) plan(f);
    else if (t.matches("[data-so-hoja]") && t.files[0]) { t.files[0].arrayBuffer().then(function (b) { hoja(f, b); }); t.value = ""; }
    else if (t.matches("[data-so-cover]") && t.files[0]) { q("[name=cover_shot]", f).value = ""; q("[name=cover_ms]", f).value = 0; leer(t.files[0]).then(function (u) { conPortada(f, u); }); }
  });
  document.addEventListener("input", function (e) {
    var f = e.target.closest("[data-so-form]"); if (!f || !f._s) return;
    if (e.target.matches("[data-so-at]")) {
      var v = q("[data-so-vid]", f); if (!v.duration) return;
      f._s.moviendo = true; v.hidden = false; q("[data-so-img]", f).hidden = true; q("[data-so-nocov]", f).hidden = true; v.currentTime = v.duration * e.target.value / 1001;
    } else if (e.target.matches("textarea") && !f._s.many) { cuenta(f); vista(f); }
  });
  document.addEventListener("keydown", function (e) {     // Intro en una casilla no publica nada
    if (e.key === "Enter" && e.target.matches("[data-so-form] input:not([type=checkbox]):not([type=radio])")) e.preventDefault();
  });
  document.addEventListener("click", function (e) {
    var t = e.target.closest("button"), f = e.target.closest("[data-so-form]"); if (!t || !f || !f._s) return;
    if (t.matches("[data-so-open]")) {
      qa("[data-so-open]", f).forEach(function (b) { var p = q("[data-so-pop=" + b.dataset.soOpen + "]", f), on = b === t && p.hidden; p.hidden = !on; b.setAttribute("aria-expanded", String(on)); });
    } else if (t.matches("[data-so-ia]")) conIA(f, t);
    else if (t.matches("[data-so-undo]")) { q("[data-so-cap]", f).value = f._s.antes || ""; t.hidden = true; cuenta(f); vista(f); }
    else if (t.matches("[data-so-guarda]")) guarda(f, { texto: q("[data-so-cap]", f).value });
    else if (t.matches("[data-so-nc]")) sinPortada(f);
    else if (t.matches("[data-so-mash]")) masHora(f);
    else if (t.matches("[data-so-plantilla]")) plantilla(f);
  });

  // ---------- arrastrar: archivos a la caja, y publicaciones a otro día ----------
  var lleva = null;
  document.addEventListener("dragstart", function (e) { var a = e.target.closest && e.target.closest("[data-so-drag]"); if (!a) return; lleva = a; a.classList.add("so-mov"); e.dataTransfer.effectAllowed = "move"; });
  document.addEventListener("dragend", function () { if (lleva) lleva.classList.remove("so-mov"); lleva = null; qa(".so-aqui").forEach(function (x) { x.classList.remove("so-aqui"); }); });
  document.addEventListener("dragover", function (e) {
    var z = e.target.closest && e.target.closest(lleva ? "[data-so-dia]" : "[data-so-drop]"); if (!lleva && !z) return;
    qa(".so-aqui").forEach(function (x) { if (x !== z) x.classList.remove("so-aqui"); });
    if (z) { e.preventDefault(); z.classList.add("so-aqui"); }
  });
  document.addEventListener("drop", function (e) {
    var z = e.target.closest && e.target.closest(lleva ? "[data-so-dia]" : "[data-so-drop]"); if (!z) return;
    e.preventDefault(); z.classList.remove("so-aqui");
    if (!lleva) { var f = z.closest("[data-so-form]"); if (f && f._s) entra(f, e.dataTransfer.files); return; }
    var a = lleva, de = a.closest("[data-so-dia]"); if (de === z) return;
    manda(a.dataset.soDrag, { _csrf: q(".so-page").dataset.token, act: "mover", dia: z.dataset.soDia, hora: z.dataset.hora || "" }).then(function (j) {
      if (!j.ok) return aviso(j.error, "error");
      aviso(z.dataset.hora ? "Cambiada a las " + z.dataset.hora + "." : "Cambiada de día.", "ok"); window.plRepinta();
    }, function () { aviso("No hay conexión.", "error"); });
  });

  // ---------- al abrir la página; mientras se publica, se mira sola ----------
  function abre() {
    clearInterval(vivo); vivo = null;
    qa("[data-so-form]").forEach(function (f) {
      var d = JSON.parse(q("[data-so-data]", f).textContent);
      f._s = { data: d, files: d.files.slice(), many: f.hasAttribute("data-so-many"), net: "" };
      if (f._s.many) campos(f); else textos(f);
      pinta(f);
    });
    if (q("[data-so-live]")) vivo = setInterval(function () {
      if (document.hidden) return;
      if (!q("[data-so-live]")) return clearInterval(vivo);
      if (window.Turbo) window.Turbo.visit(location.href, { action: "replace" });
    }, 8000);
  }
  document.addEventListener("turbo:load", abre);
  document.addEventListener("turbo:before-visit", function () { clearInterval(vivo); });
})();

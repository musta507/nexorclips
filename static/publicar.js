/* Publicaciones del panel (29 dic): crear una, subir varias a la vez y mover en el calendario. Solo se carga en el panel nuevo.
   Todo va con delegación para que siga funcionando al cambiar de página con Turbo.
   Crear una es la pantalla «Estudio» (post.html, _estudio.html, publicar.css: clases np-); varias a la vez va con S.many. */
(function () {
  "use strict";
  var vivo = null, PIEL = { video: "reel", foto: "muro", carrusel: "muro", historia: "historia", texto: "muro" };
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
  function cli() { return q("[data-so-cli]"); }                                                      // al crear una, está arriba a la derecha
  function caja(f) { return q(".np-ta:not([hidden]) textarea", f) || q("[data-so-cap]", f); }        // el texto que se está viendo
  function unicas(l) { return l.filter(function (x, i) { return l.indexOf(x) === i; }); }
  function junta(l) { return l.length > 1 ? l.slice(0, -1).join(", ") + " y " + l[l.length - 1] : l[0] || ""; }
  function dos(n) { return ("0" + n).slice(-2); }
  function icono(n) { return q("[data-np-red=" + n + "]").innerHTML; }
  function cara(o, red) {                               // la foto de una cuenta, con su inicial debajo por si no carga
    var s = el("span", "np-fo"), i; s.style.setProperty("--h", o.h || 0); s.appendChild(el("em", "", (o.name.replace("@", "")[0] || "?").toUpperCase()));
    if (o.foto) { i = el("img"); i.src = o.foto; i.alt = ""; i.onerror = function () { i.remove(); }; s.appendChild(i); }
    if (red) s.insertAdjacentHTML("beforeend", icono(red));
    return s;
  }
  function colorea(s, t) {                              // hashtags, menciones y enlaces, en su color
    s.textContent = "";
    t.split(/(^|\s)(#[\wÀ-ÿ]+|@[\w.]*\w|https?:\/\/\S+)/).forEach(function (x, i) { if (i % 3 === 2) s.appendChild(el("u", "", x)); else if (x) s.appendChild(document.createTextNode(x)); });
  }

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
    if (!f.isConnected) return;                         // se ha ido a otra pantalla con la subida a medias
    var S = f._s, k = tipo(f), us = usados(f), box = q("[data-so-items]", f); if (!box) return;
    if (S.many) { filas(f); botones(f); return; }
    var uno = k !== "carrusel", m = q("[data-so-media]", f), una = us[0], y;
    box.textContent = ""; m.dataset.k = k; m.classList.toggle("np-lleno", us.length > 0); m.hidden = k === "texto";
    us.forEach(function (x, n) { box.appendChild(ficha(f, us, x, n, uno)); });
    q("[data-so-pick]", f).textContent = us.length ? (uno ? "Cambiar" : "Añadir") : { video: "Elegir vídeo", foto: "Elegir foto", carrusel: "Elegir fotos o vídeos", historia: "Elegir foto o vídeo" }[k] || "";
    q("[data-so-hint]", f).textContent = us.length ? "" : { video: "MP4 o MOV, hasta " + f.dataset.max + " MB", foto: "JPG, PNG o WEBP", carrusel: "Entre 2 y 20", historia: "Vertical, vídeos de hasta 60 segundos" }[k] || "";
    y = us.filter(function (x) { return esVideo(x) && x.w > x.h; }).length; q("[data-np-dat]", f).textContent = y && !uno ? "Hay un vídeo que no es vertical" : "";
    q("[data-np-po]", f).hidden = !(k === "video" && una && una.pct == null);
    alts(f, us); portada(f, una); campos(f); botones(f); vista(f); if (q("#np-portada[open]")) abrePortada(f);
  }
  function ficha(f, us, x, n, uno) {
    var d = el("div", "np-it"), u = (uno && tapa(f)) || x.see || x.mini, i, s; d.title = x.name + (x.mb ? " · " + String(x.mb).replace(".", ",") + " MB" : "");
    if (u) { i = el("img"); i.src = u; i.alt = ""; i.draggable = false; d.appendChild(i); }
    if (x.pct != null) {
      s = el("span", "np-sub"); x.txt = uno ? el("b", "tnum", datos(x)) : null; if (uno) s.appendChild(x.txt);
      i = el("i"); x.bar = el("s"); x.bar.style.width = x.pct + "%"; i.appendChild(x.bar); s.appendChild(i); d.appendChild(s);
    } else if (esVideo(x) && x.seconds && uno) d.appendChild(el("span", "np-du tnum", Math.floor(x.seconds / 60) + ":" + dos(Math.round(x.seconds) % 60)));
    if (uno && x.pct == null && esVideo(x) && x.w > x.h) d.appendChild(el("span", "np-avi", "No es vertical"));
    d.appendChild(mando("np-x", "×", uno ? "Quitar" : "Quitar " + (n + 1), function () { quita(f, x); }));
    if (uno) return d;
    d.appendChild(el("em", "np-nu tnum", n + 1)); d.draggable = true; d._x = x;
    if (n) d.appendChild(mando("np-mv np-a", "", "Mover antes", function () { cambia(f, x, us[n - 1]); }));
    if (n < us.length - 1) d.appendChild(mando("np-mv", "", "Mover después", function () { cambia(f, x, us[n + 1]); }));
    return d;
  }
  function mando(cls, txt, label, fn) {
    var b = el("button", cls, txt); b.type = "button"; b.setAttribute("aria-label", label); b.addEventListener("click", fn);
    if (!txt) b.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';
    return b;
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
      var d = el("div", "field"), l = el("label", "", "Descripción de la foto" + (us.length > 1 ? " " + (n + 1) : "")), i = el("input"), g = el("img"); g.src = x.see || x.mini || ""; g.alt = "";
      i.name = "alt_" + x.id; i.id = "so-alt" + x.id; i.maxLength = 1000; i.value = prev[x.id] || ""; i.placeholder = "Qué se ve" + (us.length > 1 ? " en la " + (n + 1) : ""); l.htmlFor = i.id; d.appendChild(g); d.appendChild(l); d.appendChild(i); box.appendChild(d);
    });
    q("[data-np-alts]", f).hidden = !box.children.length;
  }

  // ---------- qué se enseña según el tipo, el cliente y las cuentas marcadas ----------
  function campos(f) {
    var k = tipo(f), id = cli().value, S = f._s;
    qa("[data-so-accs]", f).forEach(function (g) {
      var on = g.dataset.soAccs === id; g.hidden = !on;
      qa("[name=acc]", g).forEach(function (i) {
        var cabe = S.many || i.dataset.kinds.split(" ").indexOf(k) >= 0, s = q("small", i.parentNode);
        i.disabled = !on || !cabe; i.parentNode.classList.toggle("so-nk", !cabe);
        s.textContent = cabe ? s.dataset.t : "No admite " + { foto: "fotos sueltas", carrusel: "carruseles", historia: "historias", texto: "solo texto" }[k];
      });
    });
    var nets = redes(f); S.nets = nets;
    if (!nets.length) nets = (buenas(f)[0] ? buenas(f) : qa("[name=acc]", f).filter(function (x) { return !x.disabled; })).map(function (x) { return x.dataset.net; });   // sin elegir, lo de las redes en las que sí puede
    var propio = q("[data-so-porred]", f);
    qa("[data-so-net],[data-so-kind]", f).forEach(function (x) {
      var n = x.dataset.soNet, t = x.dataset.soKind;
      x.hidden = !!(n && !n.split(" ").some(function (y) { return nets.indexOf(y) >= 0; })) || !!(t && t.split(" ").indexOf(k) < 0) || (x.hasAttribute("data-so-own") && !propio.checked) || (x.hasAttribute("data-so-solo") && S.nets.indexOf(n) < 0);
    });
    var tx = q("[data-so-text]", f); if (tx) tx.hidden = k === "historia";
    horas(f, id); if (S.many) plan(f); else { visto(f); cajas(f); fichas(f, id); resumen(f); } cuenta(f);
  }
  function visto(f) {                                   // en TikTok y YouTube el visto bueno del cliente va siempre, y no se puede publicar ya
    var S = f._s, c = q("[name=visto]", f), debe = S.nets.some(function (n) { return (S.data.debe || []).indexOf(n) >= 0; });
    if (debe && !c.disabled) S.antes = c.checked;
    c.checked = debe || (c.disabled ? !!S.antes : c.checked); c.disabled = debe; c.closest(".np-vb").title = debe ? "En TikTok y YouTube hace falta siempre" : "";
    q("[data-np-abre=ya]", f).hidden = debe; if (debe && !q("[data-np-pop=ya]", f).hidden) abreBarra(f, "");
  }
  function horas(f, id) {
    var b = q("[data-so-best]", f), h = (f._s.data.hours || {})[id] || []; if (!b) return cuando(f);
    b.textContent = ""; b.hidden = !h.length;
    if (!h.length) return;
    b.appendChild(el("span", "", "Mejores horas"));
    h.forEach(function (x) {
      var t = dos(x[0]) + ":00", c = el("button", "", t); c.type = "button"; c.title = "Sus vídeos de esa hora: " + x[1].toLocaleString("es-ES") + " visitas";
      c.addEventListener("click", function () { if (f._s.many) masHora(f, t); else q("[name=hora]", f).value = t; }); b.appendChild(c);
    });
  }
  function cajas(f) {                                   // un texto para todas o uno en cada red: solo se ve el que se está escribiendo
    var S = f._s, p = q("[data-so-porred]", f), t = q("[data-np-tabs]", f), nets = unicas(S.nets);
    if (!p.checked || nets.indexOf(S.caja) < 0) S.caja = "";
    t.hidden = !p.checked; t.textContent = "";
    if (p.checked) [""].concat(nets).forEach(function (n) {
      var b = el("button"); b.type = "button"; b.setAttribute("aria-pressed", String(n === S.caja));
      if (n) { b.innerHTML = icono(n); b.appendChild(el("span", "", S.data.names[n])); b.classList.toggle("np-con", !!q("[name=txt_" + n + "]", f).value.trim()); } else b.textContent = "Todas";
      b.addEventListener("click", function () { S.caja = n; if (n) S.net = n; cajas(f); cuenta(f); vista(f); if (matchMedia("(hover:hover)").matches) caja(f).focus(); }); t.appendChild(b);
    });
    qa("[data-np-caja]", f).forEach(function (x) { x.hidden = x.dataset.npCaja !== S.caja; });
  }
  function fichas(f, id) {                              // las cuentas elegidas, y en su ventana el motivo de las que no se pueden
    var S = f._s, c = q("[data-np-cs]", f), l = qa("[name=acc]:checked", f).filter(function (i) { return !i.disabled; }), firma = l.map(function (i) { return i.value; }).join(), m = q("[data-np-mas]", f), g = q('[data-so-accs="' + id + '"]', f), b = q("[data-np-todas]", f), si;
    qa("[data-np-lg]").forEach(function (x) { x.hidden = x.dataset.npLg !== id; });
    if (c.dataset.f !== firma || !firma) {
      c.dataset.f = firma; c.textContent = ""; c.className = "np-cs" + (l.length > 2 ? " np-c3" : "") + (l.length > 3 ? " np-c4" : "");
      l.forEach(function (i) {
        var d = el("span", "np-ch"), n = S.data.names[i.dataset.net] + ": " + i.dataset.name; d.title = n; d.appendChild(cara({ name: i.dataset.name, h: i.dataset.h, foto: i.dataset.foto }, i.dataset.net)); d.appendChild(el("b", "", i.dataset.name));
        if (m) d.appendChild(boton("×", "Quitar " + n, function () { i.checked = false; i.dispatchEvent(new Event("change", { bubbles: true })); })); c.appendChild(d);
      });
    }
    if (m) m.textContent = l.length > 3 ? "Cambiar" : l.length ? "Añadir" : "Elegir cuentas";
    if (!g) return;
    qa("[data-np-br]", g).forEach(function (x) {
      var de = {}, o = []; qa("[name=acc]", x).forEach(function (i) { var t = q("small", i.parentNode).textContent; i.parentNode.title = S.data.names[i.dataset.net] + (t ? " · " + t : ""); if (!t) return; if (!de[t]) { de[t] = []; o.push(t); } de[t].push(S.data.names[i.dataset.net]); });
      q("[data-np-why]", x).textContent = o.map(function (t) { return junta(de[t]) + " · " + t; }).join(". ");
    });
    if (!b) return; si = buenas(f); b.hidden = si.length < 2; b.textContent = si.every(function (i) { return i.checked; }) ? "Quitar todas" : "Marcar todas";
  }
  function buenas(f) { return qa('[data-so-accs="' + cli().value + '"] label:not(.no) [name=acc]', f).filter(function (i) { return !i.disabled; }); }
  function pone(x) { var i = q("input,select,textarea", x); return i.type === "checkbox" ? i.checked : !!i.value.trim(); }
  function resumen(f) {                                 // lo que lleva puesto cada casilla de abajo
    var S = f._s, k = tipo(f), nets = unicas(S.nets), p = q("[data-so-porred]", f), com = q("[name=first_comment]", f).value.trim(), son = q("[name=ig_song]", f), hay = [], si = [], e, n;
    function di(c, t, on) { var x = q("[data-np-r=" + c + "]", f); if (!x) return; x.textContent = t; x.closest(".np-op").classList.toggle("np-hay", !!on); }
    qa("[data-np-op]", f).forEach(function (x) { if (x.hidden) return; hay.push(x.dataset.npOp); if (pone(x)) si.push(x.dataset.npOp); });
    qa("[data-np-gr]", f).forEach(function (x) { x.hidden = !qa("[data-np-op]", x).some(function (y) { return !y.hidden; }); });
    qa(".np-gr", f).forEach(function (x) { x.removeAttribute("data-np-uno"); }); e = qa(".np-gr", f).filter(function (x) { return !x.hidden; })[0]; if (e) e.setAttribute("data-np-uno", "");
    if (qa("[data-so-alts] input", f).some(function (i) { return i.value.trim(); })) si.push("Descripción");
    n = qa("[data-np-ets] input:checked", f).length; if (n) si.push(n === 1 ? "1 etiqueta" : n + " etiquetas");
    di("com", com || "Se pone solo al publicar", com); di("red", junta(nets.map(function (x) { return S.data.names[x]; })), p.checked);
    q("[data-np-propio]", f).hidden = k === "historia" || (nets.length < 2 && !p.checked);
    if (son) { di("son", son.value ? q("[name=ig_song_name]", f).value : "Ninguna", son.value); q("[data-np-son]", f).dataset.open = son.value ? "np-cancion" : "pl-musica"; }
    di("mas", si.length ? si.join(", ") : hay.length ? hay.slice(0, 2).map(function (x, i) { return i ? x[0].toLowerCase() + x.slice(1) : x; }).join(", ") + "…" : "Etiquetas del calendario", si.length);
  }

  // ---------- el día y la hora ----------
  function madrid() { return new Date().toLocaleString("sv-SE", { timeZone: "Europe/Madrid" }).slice(0, 16); }
  function suma(d, n) { var x = new Date(d + "T12:00:00Z"); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10); }
  function lunes(d) { return suma(d, -((new Date(d + "T12:00:00Z").getUTCDay() + 6) % 7)); }
  function dice(d, o) { o.timeZone = "UTC"; var t = new Date(d + "T12:00:00Z").toLocaleDateString("es-ES", o).replace(/[.,]/g, ""); return t[0].toUpperCase() + t.slice(1); }
  function cuando(f) {
    var S = f._s, w = q("[data-np-wk]", f), d = q("[name=dia]", f).value, h = q("[name=hora]", f).value, id = cli().value, ya = madrid(), hoy = ya.slice(0, 10), H = (S.data.hours || {})[id] || [], B = (S.data.busy || {})[id] || {}, z = q("[data-np-hs]", f), foco = w.contains(document.activeElement), i;
    var tarde = !!(d && h && d + " " + h < ya), buena = H.some(function (x) { return dos(x[0]) + ":00" === h; });
    q("[data-np-dia]", f).textContent = d ? dice(d, { weekday: "short", day: "numeric", month: "short" }) : "Elige el día"; q("[data-np-hora]", f).textContent = h || "Hora";
    q("[data-np-mej]", f).hidden = !buena || tarde; q("[data-np-dock]", f).classList.toggle("np-tarde", tarde); q("[data-np-tarde]", f).textContent = tarde ? "Esa hora ya ha pasado." : "";
    if (!S.sem) S.sem = lunes(d || hoy);
    q("[data-np-mes]", f).textContent = dice(suma(S.sem, 3), { month: "long", year: "numeric" }); q('[data-np-sem="-1"]', f).disabled = S.sem <= lunes(hoy);
    w.textContent = "";
    for (i = 0; i < 7; i++) (function (x) {
      var b = el("button", (B[x] ? "np-pt" : "") + (x === hoy ? " np-hoy" : "")), n = B[x]; b.type = "button"; b.disabled = x < hoy; b.setAttribute("aria-pressed", String(x === d));
      b.setAttribute("aria-label", dice(x, { weekday: "long", day: "numeric", month: "long" }) + (n ? ", ya hay " + n : "")); if (n) b.title = n === 1 ? "Ya hay una publicación" : "Ya hay " + n + " publicaciones";
      b.appendChild(el("small", "", dice(x, { weekday: "short" }))); b.appendChild(el("b", "", +x.slice(8))); b.addEventListener("click", function () { ponCuando(f, "dia", x); }); w.appendChild(b);
    })(suma(S.sem, i));
    if (foco) (q("[aria-pressed=true]", w) || q("button:not(:disabled)", w)).focus();
    q("[data-np-bh]", f).hidden = !H.length;
    if (z.dataset.f !== id) { z.dataset.f = id; z.textContent = ""; H.forEach(function (x) { var t = dos(x[0]) + ":00", b = el("button", "", t); b.type = "button"; b.title = "Sus vídeos de esa hora: " + x[1].toLocaleString("es-ES") + " visitas"; b.addEventListener("click", function () { ponCuando(f, "hora", t); }); z.appendChild(b); }); }
    qa("button", z).forEach(function (b) { b.setAttribute("aria-pressed", String(b.textContent === h)); });
  }
  function ponCuando(f, n, v) { q("[name=" + n + "]", f).value = v; cuando(f); }
  function abreBarra(f, cual) {                         // lo que sale de la barra de abajo: el día y la hora, o «Publicar ya»
    qa("[data-np-pop]", f).forEach(function (p) { p.hidden = p.dataset.npPop !== cual; }); qa("[data-np-abre]", f).forEach(function (b) { b.setAttribute("aria-expanded", String(b.dataset.npAbre === cual)); });
    var v = q("[data-np-velo]", f); if (v) v.hidden = cual !== "cuando";
    if (cual === "cuando") { f._s.sem = ""; cuando(f); }
  }
  function acerca(p) { if (innerWidth <= 900 && !p.hidden) p.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" }); }   // en el móvil sale entre lo demás: que se vea entera
  function abreCaja(f, cual) {                          // lo que sale de debajo del texto: hashtags, emojis, enlace, textos e IA
    qa("[data-so-open]", f).forEach(function (b) {
      var p = q("[data-so-pop=" + b.dataset.soOpen + "]", f), on = b.dataset.soOpen === cual; p.hidden = !on; b.setAttribute("aria-expanded", String(on));
      if (on && !f._s.many) { p.classList.remove("np-up"); var r = p.parentNode.getBoundingClientRect(), h = Math.max(p.offsetHeight, 250); p.classList.toggle("np-up", innerWidth > 900 && r.bottom + h > innerHeight - 96 && r.top - h > 70); acerca(p); if (!p._mira && window.ResizeObserver) { p._mira = new ResizeObserver(function () { acerca(p); }); p._mira.observe(p); } }
    });
  }
  function textoDe(f, net) { var p = q("[data-so-porred]", f), o = p && p.checked ? q("[name=txt_" + net + "]", f) : null; return (o && o.value.trim()) || q("[name=caption]", f).value.trim(); }
  function cuenta(f) {
    var n = q("[data-so-n]", f); if (!n) return;
    var S = f._s, L = S.data.limits, malas = [], red = S.caja, len = red ? textoDe(f, red).length : q("[name=caption]", f).value.trim().length, top = red ? L[red] : 5000;
    (S.nets || []).forEach(function (x) { if (!red) top = Math.min(top, L[x]); if (textoDe(f, x).length > L[x] && malas.indexOf(x) < 0) malas.push(x); });
    n.textContent = malas.length ? "No cabe en " + malas.map(function (x) { return S.data.names[x]; }).join(" ni en ") : len ? len.toLocaleString("es-ES") + (len > top * 0.8 ? " de " + top.toLocaleString("es-ES") : "") : "";
    n.classList.toggle("bad", malas.length > 0); n.classList.toggle("np-casi", len > top * 0.8); n.title = "Caben " + top.toLocaleString("es-ES");
    qa("[data-np-caja]", f).forEach(function (x) { if (!x.hidden) { var v = q("textarea", x).value; colorea(x.firstElementChild, v + (/\n$/.test(v) || !v ? "\u200b" : "")); } });
  }

  // ---------- cómo queda ----------
  function quien(f, net) {                              // la cuenta que sale en el móvil; sin ninguna elegida, el cliente
    var i = qa("[name=acc]:checked", f).filter(function (x) { return !x.disabled && x.dataset.net === net; })[0], c = cli(), l = q('[data-np-lg="' + c.value + '"]'), g = l && q("img", l), n;
    if (!i) return { name: l ? l.dataset.n : c.options[c.selectedIndex].text, h: c.value * 67 % 360, foto: g ? g.src : "" };
    n = i.dataset.name; return { name: net === "facebook" ? i.dataset.dn || n : net === "youtube" ? "@" + n : n, h: i.dataset.h, foto: i.dataset.foto };
  }
  function corta(p, t, pre, todo, n) {                  // el texto con su «… más», como en cada red
    var s = el("span"), alto, a = 0, b = t.length, m; p.textContent = ""; if (pre) { p.appendChild(el("b", "", pre)); p.appendChild(document.createTextNode(" ")); } p.appendChild(s);
    s.textContent = "Á"; alto = p.scrollHeight * n + 2; if (!t) { s.textContent = "Aquí sale el texto"; s.className = "np-hue"; return; }
    colorea(s, t); if (todo || !p.scrollHeight || p.scrollHeight <= alto) return;
    while (a < b) { m = (a + b + 1) >> 1; s.textContent = t.slice(0, m).trimEnd() + "… más"; if (p.scrollHeight <= alto) a = m; else b = m - 1; }
    colorea(s, t.slice(0, a).trimEnd() + "… "); s.appendChild(el("i", "np-ms", "más"));
  }
  function luego(f) { clearTimeout(f._s.t); f._s.t = setTimeout(function () { vista(f); }, 90); }
  function vista(f) {
    var p = q("[data-so-pv]", f); if (!p) return;
    var S = f._s, k = tipo(f), nets = unicas(S.nets || []), us = usados(f), con = us.filter(function (x) { return x.see || x.src || x.mini; }), c = q("[data-np-sc]", p), tabs = q("[data-so-pvn]", p), m = q("[data-so-pvm]", p), pts = q("[data-np-pts]", p), o, t, tt, firma, muro = PIEL[k] === "muro", v, u;
    if (nets.indexOf(S.net) < 0) S.net = nets[0] || (k === "texto" ? "facebook" : "instagram");
    if (tabs.dataset.f !== nets + S.net) {
      tabs.dataset.f = nets + S.net; tabs.textContent = ""; tabs.hidden = nets.length < 2; tabs.classList.toggle("np-r3", nets.length > 2);
      nets.forEach(function (n) {
        var b = el("button"); b.type = "button"; b.setAttribute("aria-pressed", String(n === S.net)); b.innerHTML = icono(n); b.appendChild(el("span", "", S.data.names[n]));
        b.addEventListener("click", function () { S.net = n; vista(f); q("[aria-pressed=true]", tabs).focus({ preventScroll: true }); }); tabs.appendChild(b);
      });
    }
    c.dataset.red = S.net; c.dataset.piel = PIEL[k]; c.dataset.k = k; c.classList.toggle("np-todo", !!S.todo);
    o = quien(f, S.net);
    if (c.dataset.f !== o.name + o.foto) { c.dataset.f = o.name + o.foto; qa("[data-np-foto]", c).forEach(function (x) { x.textContent = ""; x.appendChild(cara(o)); }); qa("[data-np-nom]", c).forEach(function (x) { x.textContent = o.name; }); }
    u = tapa(f); firma = [k, muro ? S.net + (q("[name=ig_fit]", f) || {}).value : ""].concat(con.map(function (x) { return (x.id || "") + (x.src ? "v" : "") + (x.see || x.mini || "").slice(-24); })).join("|");
    if (m.dataset.f !== firma) {                        // el vídeo no se vuelve a cargar por escribir una letra
      m.dataset.f = firma; m.textContent = ""; m.hidden = !con.length; c.classList.remove("np-suena");
      con.forEach(function (x) {
        var d = el("div"), r = (x.w / x.h) || 1, i;
        if (muro) { if (S.net === "instagram") { r = Math.min(Math.max(r, 0.8), 1.91); d.className = q("[name=ig_fit]", f).value ? "np-cor" : ""; } else r = Math.max(r, 0.8); d.style.aspectRatio = r; } else if (r < 0.7) d.className = "np-lle";
        if (esVideo(x) && x.src) { i = el("video"); i.src = x.src; i.playsInline = true; i.loop = true; i.preload = "metadata"; i.controls = k === "carrusel"; i.poster = u || x.see || x.mini || ""; ["play", "pause"].forEach(function (n) { i.addEventListener(n, function () { c.classList.toggle("np-suena", !i.paused); q("[data-np-play]", c).setAttribute("aria-label", i.paused ? "Ver el vídeo" : "Parar el vídeo"); }); }); }
        else { i = el("img"); i.src = u || x.see || x.mini; i.alt = ""; }
        d.appendChild(i); m.appendChild(d);
      });
      pts.textContent = ""; pts.hidden = con.length < 2 || !muro; if (!pts.hidden) con.forEach(function (x, i) { pts.appendChild(el("i", i ? "" : "on")); });
      m.onscroll = function () { var n = Math.round(m.scrollLeft / m.clientWidth); qa("i", pts).forEach(function (x, i) { x.classList.toggle("on", i === n); }); };
    }
    v = q("video", m); q("[data-np-play]", c).hidden = !v || k === "carrusel";
    q("[data-np-no]", c).hidden = con.length > 0; q("[data-np-notxt]", c).textContent = us.length ? "Subiendo…" : "Aquí sale " + ({ video: "tu vídeo", foto: "tu foto", carrusel: "tu carrusel", historia: "tu historia" }[k] || "");
    t = textoDe(f, S.net); tt = q("[name=title]", f).value.trim(); q("[data-np-tit]", c).textContent = tt || t.split("\n")[0] || "Aquí sale el título";
    qa("[data-np-cap]", c).forEach(function (x) { if (x.offsetParent !== null || !c.offsetParent) corta(x, t, x.hasAttribute("data-np-con") ? o.name : "", S.todo, k === "texto" ? 9 : +x.dataset.npCap); });
    q("[data-np-app]", c).textContent = S.net === "facebook" ? "facebook" : "Instagram"; q("[data-np-seg]", c).textContent = S.net === "youtube" ? "Suscribirse" : "Seguir";
    v = S.net === "instagram" ? (q("[name=ig_song]", f) || {}).value && q("[name=ig_song_name]", f).value || q("[name=ig_audio]", f).value.trim() : ""; q("[data-np-au]", c).textContent = v || (S.net === "tiktok" ? "sonido original - " : "Audio original · ") + o.name;
    v = q("[name=link]", f).value.trim(); t = q("[data-np-lk]", c); t.hidden = !v; t.lastElementChild.textContent = v.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
  }

  // ---------- portada: un momento del vídeo o una imagen ----------
  function portada(f, x) {
    var c = q("[data-so-cov]", f), v = q("[data-so-vid]", f), si = tipo(f) === "video" && x && esVideo(x) && x.pct == null; c.hidden = !si;
    if (!si) return;
    var u = x.src || ""; if (v.dataset.u === u) return;
    v.dataset.u = u; v.removeAttribute("src"); q("[data-so-frame]", f).hidden = true; if (!u) return;
    v.onloadeddata = function () { q("[data-so-frame]", f).hidden = false; };
    v.onseeked = function () {
      if (!v.videoWidth || !f._s.moviendo) return;
      var l = el("canvas"), k = Math.min(1, 1080 / v.videoWidth); l.width = Math.round(v.videoWidth * k); l.height = Math.round(v.videoHeight * k);
      try { l.getContext("2d").drawImage(v, 0, 0, l.width, l.height); q("[name=cover_shot]", f).value = l.toDataURL("image/jpeg", 0.9); } catch (e) { return; }
      q("[name=cover_ms]", f).value = Math.round(v.currentTime * 1000); q("[name=cover]", f).value = ""; conPortada(f, "");
    };
  }                                                     // el vídeo se carga al abrir la ventana de la portada, no antes
  function tapa(f) { var s = q("[name=cover_shot]", f).value, i = q("[data-so-img]", f); return tipo(f) !== "video" ? "" : s || (i.hidden ? "" : i.getAttribute("src") || ""); }
  function tapas(f) {                                   // la portada elegida, también en la ficha y en el móvil
    var x = usados(f)[0], u = tapa(f) || (x && (x.see || x.mini)) || "", i = q(".np-it img", f), v = q("[data-so-pvm] video", f); if (f._s.many) return;
    if (i && u) i.src = u; if (v) { v.poster = u; if (v.currentTime) { v.pause(); v.load(); } }
  }
  function abrePortada(f) {
    var v = q("[data-so-vid]", f), x = usados(f)[0], n = q("[data-so-nocov]", f), i = q("img", n), u = x && (x.see || x.mini);
    if (u) { if (!i) { i = el("img"); i.alt = ""; n.appendChild(i); } i.src = u; }
    if (v.dataset.u && v.getAttribute("src") !== v.dataset.u) v.src = v.dataset.u;
  }
  function conPortada(f, src) {
    var i = q("[data-so-img]", f), v = q("[data-so-vid]", f); q("[name=sin_portada]", f).value = "";
    q("[data-so-nocov]", f).hidden = true; q("[data-so-nc]", f).hidden = false;
    i.hidden = !src; v.hidden = !!src; if (src) i.src = src; tapas(f);
  }
  function sinPortada(f) {
    if (!q("[data-so-nc]", f)) return;
    q("[name=sin_portada]", f).value = "1"; q("[name=cover_shot]", f).value = ""; q("[name=cover]", f).value = ""; q("[name=cover_ms]", f).value = 0; f._s.moviendo = false;
    q("[data-so-img]", f).hidden = q("[data-so-vid]", f).hidden = q("[data-so-nc]", f).hidden = true; q("[data-so-nocov]", f).hidden = false; q("[data-so-at]", f).value = 0; tapas(f);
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
    var id = cli().value, box = q("[data-so-textos]", f), l = (f._s.data.texts || {})[id] || []; if (!box) return; box.textContent = "";
    if (!l.length) box.appendChild(el("p", "hint", "Este cliente aún no tiene ninguno."));
    l.forEach(function (t) {
      var d = el("div", "so-tg"), b = el("button", "", t.name); b.type = "button"; b.title = t.text;
      b.addEventListener("click", function () { var c = caja(f); c.value = (c.value.trim() ? c.value.trim() + "\n\n" : "") + t.text; cuenta(f); vista(f); abreCaja(f, ""); });
      d.appendChild(b); d.appendChild(boton("×", "Borrar «" + t.name + "»", function () { guarda(f, { act: "borrar", id: t.id }); })); box.appendChild(d);
    });
  }
  function guarda(f, extra) {
    var id = cli().value, d = { _csrf: clave(f), did: id }; Object.keys(extra).forEach(function (k) { d[k] = extra[k]; });
    return manda(f.dataset.textos, d).then(function (j) { if (!j.ok) return aviso(j.error, "error"); (f._s.data.texts || (f._s.data.texts = {}))[id] = j.texts; textos(f); }, function () { aviso("No hay conexión.", "error"); });
  }
  function conIA(f, b) {
    var c = caja(f), ojo = q("[data-so-ojo]", f), antes = c.value, S = f._s; b.disabled = true; b.textContent = "Escribiendo…"; ojo.textContent = "";
    manda(f.dataset.ia, { _csrf: clave(f), did: cli().value, kind: tipo(f), redes: S.caja || redes(f).join(","), idea: q("[data-so-idea]", f).value, texto: antes }).then(function (j) {
      if (!j.ok) { ojo.textContent = j.error; return; }
      S.antes = antes; S.donde = c; c.value = j.text; q("[data-so-undo]", f).hidden = !antes; ojo.textContent = j.why ? "Ojo: " + j.why : ""; if (!j.why) abreCaja(f, "");
      var t = q("[name=title]", f); if (!t.value.trim()) t.value = j.title || "";
      cuenta(f); vista(f);
    }, function () { ojo.textContent = "No hay conexión."; }).then(function () { b.disabled = false; b.textContent = "Escribir"; });
  }

  document.addEventListener("change", function (e) {
    var t = e.target, f = t.closest("[data-so-form]") || t.form; if (!f || !f._s) return;
    if (t.matches("[data-so-file]")) { entra(f, t.files); t.value = ""; }
    else if (t.matches("[name=kind]")) { error(f, ""); pinta(f); }
    else if (t.matches("[data-so-cli]")) { campos(f); textos(f); if (f._s.many) filas(f); vista(f); }
    else if (t.matches("[name=acc],[data-so-porred]")) { campos(f); if (f._s.many) filas(f); vista(f); }
    else if (t.matches("[name=dia],[name=hora]") && q("[data-np-wk]", f)) { if (t.name === "dia" && t.value) f._s.sem = lunes(t.value); cuando(f); }
    else if (t.matches("[data-so-rep]")) q("[data-so-veces]", f).hidden = t.value === "0";
    else if (t.matches("[data-so-plan]")) plan(f);
    else if (t.matches("[data-so-hoja]") && t.files[0]) { t.files[0].arrayBuffer().then(function (b) { hoja(f, b); }); t.value = ""; }
    else if (t.matches("[data-so-cover]") && t.files[0]) { q("[name=cover_shot]", f).value = ""; q("[name=cover_ms]", f).value = 0; leer(t.files[0]).then(function (u) { conPortada(f, u); }); }
    if (!f._s.many) { resumen(f); if (t.matches("[name=ig_fit],[name=ig_song],[name=ig_audio]")) vista(f); }
  });
  document.addEventListener("input", function (e) {
    var f = e.target.closest("[data-so-form]"); if (!f || !f._s) return;
    if (e.target.matches("[data-so-at]")) {
      var v = q("[data-so-vid]", f); if (!v.duration) return;
      f._s.moviendo = true; v.hidden = false; q("[data-so-img]", f).hidden = true; q("[data-so-nocov]", f).hidden = true; v.currentTime = v.duration * e.target.value / 1001;
    } else if (!f._s.many && e.target.matches("[name=caption],[name^=txt_],[name=title],[name=link]")) { cuenta(f); luego(f); }
  });
  document.addEventListener("keydown", function (e) {     // Intro en una casilla no publica nada
    if (e.key === "Enter" && e.target.matches("[data-so-form] input:not([type=checkbox]):not([type=radio])")) e.preventDefault();
  });
  document.addEventListener("click", function (e) {
    var t = e.target.closest("button"), f = e.target.closest("[data-so-form]"); if (!t || !f || !f._s) return;
    if (t.matches("[data-so-open]")) {
      abreCaja(f, t.getAttribute("aria-expanded") === "true" ? "" : t.dataset.soOpen);
    } else if (t.matches("[data-so-ia]")) conIA(f, t);
    else if (t.matches("[data-so-undo]")) { (f._s.donde || q("[data-so-cap]", f)).value = f._s.antes || ""; t.hidden = true; cuenta(f); vista(f); }
    else if (t.matches("[data-so-guarda]")) guarda(f, { texto: caja(f).value });
    else if (t.matches("[data-so-nc]")) sinPortada(f);
    else if (t.matches("[data-so-mash]")) masHora(f);
    else if (t.matches("[data-so-plantilla]")) plantilla(f);
    else if (t.matches("[data-np-abre]")) abreBarra(f, t.getAttribute("aria-expanded") === "true" ? "" : t.dataset.npAbre);
    else if (t.matches("[data-np-cierra]")) abreBarra(f, "");
    else if (t.matches("[data-np-sem]")) { f._s.sem = suma(f._s.sem, 7 * t.dataset.npSem); cuando(f); }
    else if (t.matches("[data-np-po]")) abrePortada(f);
    else if (t.matches("[data-np-play]")) { var v = q("[data-so-pvm] video", f); if (v.paused) v.play().catch(function () { aviso("No se puede ver aquí.", "error"); }); else v.pause(); }
    else if (t.matches("[data-np-todas]")) { var l = buenas(f), on = !l.every(function (i) { return i.checked; }); l.forEach(function (i) { i.checked = on; }); campos(f); vista(f); }
  });
  // Al pulsar fuera, o con Escape, se cierra lo que se haya abierto; y en el móvil de la derecha, «más» enseña el texto entero
  document.addEventListener("click", function (e) {
    var f = q("[data-so-form]:not([data-so-many])"), t = e.target; if (!f || !f._s || !t.closest || !t.isConnected) return;   // lo que se vuelve a pintar al pulsarlo (un día, una ficha) ya no está
    if (!t.closest("[data-np-pop],[data-np-abre]")) abreBarra(f, "");
    if (!t.closest("[data-so-text],dialog")) abreCaja(f, "");
    if (t.closest("[data-np-cap]")) { f._s.todo = !f._s.todo; vista(f); }
    if (t.closest("[data-so-pvm]") && !t.closest("video")) { var m = t.closest("[data-so-pvm]"); m.scrollTo({ left: m.scrollLeft + m.clientWidth * 1.5 > m.scrollWidth ? 0 : m.scrollLeft + m.clientWidth, behavior: "smooth" }); }
  });
  document.addEventListener("keydown", function (e) {    // con Intro no se guarda sin querer: se da por hecho lo que se estaba escribiendo
    var i = e.key === "Enter" && !e.isComposing && e.target.matches && e.target.matches("input:not([type=checkbox],[type=radio],[type=file],[type=range])") && e.target, d; if (!i || !i.closest("[data-so-form]:not([data-so-many])")) return;
    e.preventDefault(); d = i.closest("dialog"); if (d) return d.close(); if (i.closest("[data-np-pop]")) { d = q("[data-np-abre=cuando]", i.form); abreBarra(i.form, ""); return d.focus(); } d = i.closest("[data-so-pop=utm]"); if (d) q("[data-pl-utm]", d).click();
  });
  document.addEventListener("keydown", function (e) {
    var f = e.key === "Escape" && !q("dialog[open]") && q("[data-so-form]:not([data-so-many])"), b; if (!f || !f._s) return;
    b = q("[data-np-abre][aria-expanded=true],[data-so-open][aria-expanded=true]", f); if (!b) return; abreBarra(f, ""); abreCaja(f, ""); b.focus();
  });

  // ---------- arrastrar: archivos a la caja, y publicaciones a otro día ----------
  var lleva = null, coge = null;
  document.addEventListener("dragstart", function (e) { coge = e.target.closest && e.target.closest(".np-it[draggable]"); if (coge) { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", ""); setTimeout(function () { if (coge) coge.classList.add("np-voy"); }, 0); return; } var a = e.target.closest && e.target.closest("[data-so-drag]"); if (!a) return; lleva = a; a.classList.add("so-mov"); e.dataTransfer.effectAllowed = "move"; });
  document.addEventListener("dragend", function () { if (coge) { qa(".np-voy,.np-cae").forEach(function (x) { x.classList.remove("np-voy", "np-cae"); }); coge = null; return; } if (lleva) lleva.classList.remove("so-mov"); lleva = null; qa(".so-aqui").forEach(function (x) { x.classList.remove("so-aqui"); }); });
  document.addEventListener("dragover", function (e) {
    if (coge) { var o = e.target.closest && e.target.closest(".np-it"); qa(".np-cae").forEach(function (x) { if (x !== o) x.classList.remove("np-cae"); }); if (o && o !== coge) { e.preventDefault(); o.classList.add("np-cae"); } return; }
    var z = e.target.closest && e.target.closest(lleva ? "[data-so-dia]" : "[data-so-drop]"); if (!lleva && !z) return;
    qa(".so-aqui").forEach(function (x) { if (x !== z) x.classList.remove("so-aqui"); });
    if (z) { e.preventDefault(); z.classList.add("so-aqui"); }
  });
  document.addEventListener("drop", function (e) {
    if (coge) { var o = e.target.closest && e.target.closest(".np-it"), g = coge.closest("[data-so-form]"), l = g && g._s.files, x = coge._x, i, j; if (!o || o === coge || !l) return; e.preventDefault(); i = l.indexOf(x); j = l.indexOf(o._x); l.splice(i, 1); l.splice(j, 0, x); coge = null; pinta(g); return; }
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
      if (f._s.many) campos(f); else { qa("[data-f]", f).forEach(function (x) { delete x.dataset.f; }); if (q("[data-np-pop]", f)) abreBarra(f, ""); abreCaja(f, ""); textos(f); }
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

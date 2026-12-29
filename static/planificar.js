/* «Publicaciones»: el calendario y lo de alrededor (29 dic). Lo de crear una publicación y arrastrar entre días está en publicar.js.
   Todo va con delegación para que siga funcionando al cambiar de página con Turbo. */
(function () {
  "use strict";
  var raiz = document.documentElement, tic = null;
  function q(s, r) { return (r || document).querySelector(s); }
  function qa(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function aviso(t, c) { if (window.toast) window.toast(t, c); }
  function clave() { var p = q(".so-page[data-token]") || q("[name=_csrf]"); return p ? p.dataset.token || p.value : ""; }
  function manda(url, datos) {
    var d = new FormData(); d.append("_csrf", clave()); Object.keys(datos).forEach(function (k) { d.append(k, datos[k]); });
    return fetch(url, { method: "POST", body: d, credentials: "same-origin", headers: { Accept: "application/json" } }).then(function (r) { return r.json(); })
      .catch(function () { return { ok: false, error: "No hay conexión." }; }).then(function (j) { if (!j.ok) aviso(j.error || "No se ha podido.", "error"); return j; });
  }
  // Volver a pintar la página sin que todo entre otra vez con su animación
  function repinta() { raiz.classList.add("pl-q"); if (window.Turbo) window.Turbo.visit(location.href, { action: "replace" }); else location.reload(); }
  window.plRepinta = repinta;

  // ---------- la cuenta atrás de lo próximo ----------
  function dos(n) { return ("0" + n).slice(-2); }
  function cuenta() {
    var b = q("[data-pl-cd]"); if (!b) { clearInterval(tic); tic = null; return; }
    var s = Math.round((new Date(b.dataset.plCd) - Date.now()) / 1000), d = Math.floor(s / 86400), h = Math.floor(s / 3600), t;
    if (s <= 0) t = "Saliendo ahora"; else if (s < 3600) t = "En " + dos(Math.floor(s / 60)) + ":" + dos(s % 60); else if (d < 2) t = "En " + h + " h " + Math.floor(s % 3600 / 60) + " min"; else t = "En " + d + " días";
    if (b.textContent !== t) b.textContent = t;
  }
  function linea() { qa("[data-pl-ya]").forEach(function (i) { var h = new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Europe/Madrid" }).split(":"); i.style.setProperty("--t", +h[0] + h[1] / 60 - i.dataset.plYa); }); }

  // ---------- el día abierto ----------
  function abreDia(dia) {
    var d = q("#pl-dia"), c = q("[data-pl-body]", d), u = new URL(d.dataset.plSrc, location.href); u.searchParams.set("dia", dia);
    d.dataset.dia = dia; c.textContent = ""; if (!d.open) d.showModal();
    fetch(u, { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw 0; return r.text(); }).then(function (t) { if (d.dataset.dia === dia) { c.innerHTML = t; d.scrollTop = 0; } }, function () { d.close(); aviso("No se ha podido abrir ese día.", "error"); });
  }

  // ---------- lo que se enseña o no (se acuerda este navegador) ----------
  function guardado() { try { return localStorage.getItem("pl-no") || ""; } catch (e) { return ""; } }
  function enseña() { var no = guardado().split(" "); raiz.dataset.plNo = no.join(" "); qa("[data-pl-ver]").forEach(function (i) { i.checked = no.indexOf(i.dataset.plVer) < 0; }); }

  // ---------- elegir varias en la lista ----------
  function elegidas() { return qa("[data-pl-sel]:checked"); }
  function barra() {
    var b = q("[data-pl-bulk]"), l = elegidas(); if (!b) return;
    b.hidden = !l.length; q("[name=ids]", b).value = l.map(function (i) { return i.value; }).join(","); q("[data-pl-n]", b).textContent = l.length;
  }

  // ---------- etiquetas ----------
  function etiqueta(caja, datos) { var d = q("[data-pl-tags]"); d.dataset.cambio = "1"; return manda(d.dataset.plTags, datos).then(function (j) { if (j.ok) ficha(datos, j); return j; }); }
  function ficha(datos, j) {                             // al crear una publicación, sus etiquetas se ponen al día sin recargar
    var z = q("[data-pl-ets]"), l; if (!z) return; l = j.id && q('input[value="' + j.id + '"]', z);
    if (datos.act === "borrar") { l = q('input[value="' + datos.id + '"]', z); if (l) l.parentNode.remove(); return; }
    if (!l) { var b = el("label"); l = el("input"); l.type = "checkbox"; l.name = "etiqueta"; l.value = j.id; l.checked = true; b.appendChild(l); b.appendChild(el("span", "pl-tag")); z.insertBefore(b, q(".pl-mast", z)); }
    l.nextElementSibling.textContent = j.name; l.nextElementSibling.dataset.c = j.color;
  }

  document.addEventListener("click", function (e) {
    var t = e.target, b;
    qa("details.pl-pop[open]").forEach(function (d) { if (!d.contains(t)) d.removeAttribute("open"); });
    if ((b = t.closest(".pl-menu .rowmenu-list > *"))) b.closest("details").removeAttribute("open");
    if ((b = t.closest("[data-pl-ir]"))) raiz.dataset.plDir = b.dataset.plIr;
    if ((b = t.closest("[data-pl-day]"))) { if (e.ctrlKey || e.metaKey) return; e.preventDefault(); abreDia(b.dataset.plDay); return; }
    if ((b = t.closest("[data-pl-col]"))) { if (innerWidth <= 760) columna(b.dataset.plCol); return; }
    if (t.closest("[data-pl-nada]")) { elegidas().forEach(function (i) { i.checked = false; }); barra(); return; }
    if ((b = t.closest("[data-pl-mv]"))) { var f = b.form; b.name = "act"; b.value = "mover"; q("[name=dias]", f).value = b.dataset.plMv; return; }
    if ((b = t.closest("[data-pl-et]"))) { q("[name=etiqueta]", b.form).value = b.dataset.plEt; return; }
    if ((b = t.closest("[data-pl-li]"))) { q("[name=lista]", b.form).value = b.dataset.plLi; return; }
    if ((b = t.closest("[data-pl-kc]"))) { qa("[data-pl-kc]").forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", String(x === b)); }); qa(".pl-kc").forEach(function (x, i) { x.classList.toggle("on", i === +b.dataset.plKc); }); return; }
    if ((b = t.closest("[data-pl-a]"))) { lleva(b.closest(".pl-kd"), b.dataset.plA); b.closest("details").removeAttribute("open"); return; }
    if ((b = t.closest("[data-pl-sube]"))) { sube(b.closest(".pl-pz"), +b.dataset.plSube); return; }
    // notas
    if ((b = t.closest("[data-pl-ndel]"))) { var n = b.closest(".pl-nt1"), s = b.closest("[data-pl-notas]"); manda(s.dataset.plNotas, { act: "borrar", id: n.dataset.id }).then(function (j) { if (j.ok) { n.remove(); marca(); } }); return; }
    // etiquetas
    if ((b = t.closest("[data-pl-tcol]"))) { var c = b.closest(".pl-tge"); b.dataset.c = b.dataset.c % 8 + 1; etiqueta(c, { id: c.dataset.id, nombre: q("[data-pl-tname]", c).value, color: b.dataset.c }); return; }
    if ((b = t.closest("[data-pl-tdel]"))) { var x = b.closest(".pl-tge"); if (!b.dataset.si) { b.dataset.si = "1"; b.textContent = "¿Borrar?"; b.classList.add("pl-si"); setTimeout(function () { delete b.dataset.si; b.textContent = "×"; b.classList.remove("pl-si"); }, 2600); return; } etiqueta(x, { act: "borrar", id: x.dataset.id }).then(function (j) { if (j.ok) x.remove(); }); return; }
    // el enlace del cliente
    if ((b = t.closest("[data-pl-shact]"))) { comparte(b.closest("dialog"), b.dataset.plShact); return; }
    if ((b = t.closest("[data-pl-shcopy]"))) { var i = q("input", b.parentNode), ok = function () { b.textContent = "Copiado"; setTimeout(function () { b.textContent = "Copiar"; }, 1600); }; i.select(); if (navigator.clipboard) navigator.clipboard.writeText(i.value).then(ok, function () { document.execCommand("copy"); ok(); }); else { document.execCommand("copy"); ok(); } return; }
    // horas de una lista automática
    if ((b = t.closest("[data-pl-hx]"))) { b.parentNode.remove(); return; }
    if ((b = t.closest("[data-pl-hmas],[data-pl-hpon]"))) { var z = q("[data-pl-horas]"), v = b.dataset.plHpon || "12:00"; if (qa("input", z).some(function (k) { return k.value === v; })) return; var w = el("span"), y = el("input"), r = el("button", "so-ib", "×"); y.type = "time"; y.name = "horas"; y.value = v; y.setAttribute("aria-label", "Hora"); r.type = "button"; r.dataset.plHx = ""; r.setAttribute("aria-label", "Quitar esta hora"); w.appendChild(y); w.appendChild(r); z.insertBefore(w, q("[data-pl-hmas]", z)); }
  });
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.matches("[data-pl-sel]")) barra();
    else if (t.matches("[data-pl-ver]")) { try { localStorage.setItem("pl-no", qa("[data-pl-ver]:not(:checked)").map(function (i) { return i.dataset.plVer; }).join(" ")); } catch (x) { /* sin guardar */ } enseña(); }
    else if (t.matches("[data-pl-tname]") && t.closest("[data-id]").dataset.id) { var c = t.closest(".pl-tge"); etiqueta(c, { id: c.dataset.id, nombre: t.value, color: q("[data-pl-tcol]", c).dataset.c }); }
    else if (t.matches("#pl-sh-c")) { var d = t.closest("dialog"); enlace(d, ""); }
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (f.matches("[data-pl-nnew]")) {
      e.preventDefault(); var s = f.closest("[data-pl-notas]"), t = q("textarea", f);
      manda(s.dataset.plNotas, { texto: t.value, dia: s.dataset.dia || "", did: s.dataset.did || "", pid: s.dataset.pid || "" }).then(function (j) {
        if (!j.ok) return; var p = el("p", "pl-nt1"), x = el("button", "so-ib", "×"), n = el("span", "", j.text); p.dataset.id = j.id; if (s.dataset.pid && j.who) n.appendChild(el("em", "", j.who)); x.type = "button"; x.dataset.plNdel = ""; x.setAttribute("aria-label", "Borrar la nota"); p.appendChild(n); p.appendChild(x); q(".pl-nts", s).appendChild(p); t.value = ""; marca();
      });
    } else if (f.matches("[data-pl-tnew]")) {
      e.preventDefault(); var i = q("input", f), d = f.closest("dialog");
      etiqueta(null, { nombre: i.value }).then(function (j) { if (!j.ok) return; var n = q("template", d).content.firstElementChild.cloneNode(true); n.dataset.id = j.id; q("[data-pl-tcol]", n).dataset.c = j.color; q("[data-pl-tname]", n).value = j.name; q(".pl-tgs", d).appendChild(n); i.value = ""; });
    }
  });
  // Al cerrar una ventana en la que se ha cambiado algo, el calendario se vuelve a pintar
  function marca() { var d = q("#pl-dia"); if (d && d.open) d.dataset.cambio = "1"; }
  document.addEventListener("close", function (e) { var d = e.target; if (d.dataset && d.dataset.cambio) { delete d.dataset.cambio; if (!q("[data-so-form]")) repinta(); } }, true);
  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey || !q("[data-pl-cal]") || q("dialog[open]") || /^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(document.activeElement.tagName)) return;
    var b = e.key === "ArrowLeft" ? q('[data-pl-ir="-1"]') : e.key === "ArrowRight" ? q('[data-pl-ir="1"]:not(.pl-hoy)') : null; if (b) { e.preventDefault(); b.click(); }
  });
  // Una imagen que ya no existe deja ver el texto que hay debajo
  document.addEventListener("error", function (e) { var i = e.target; if (i.tagName === "IMG" && (i.closest(".pl-face") || i.classList.contains("pl-aura"))) i.remove(); }, true);

  function columna(n) { qa("[data-pl-col]").forEach(function (b) { b.classList.toggle("on", b.dataset.plCol === String(n)); }); qa(".pl-col").forEach(function (c) { c.classList.toggle("on", c.dataset.col === String(n)); }); }
  function enlace(d, url) { q("[data-pl-shu] input", d).value = url; q("[data-pl-shu]", d).hidden = q("[data-pl-shx]", d).hidden = !url; q("[data-pl-shact=crear]", d).hidden = !!url; }
  function comparte(d, act) { manda(d.dataset.plShare, { act: act, did: q("#pl-sh-c", d).value }).then(function (j) { if (!j.ok) return; enlace(d, j.url); if (act !== "crear") aviso(act === "quitar" ? "El enlace ya no funciona." : "Enlace nuevo. El de antes ya no funciona.", "ok"); }); }

  // ---------- arrastrar: ideas entre columnas, el orden de una lista y dos del perfil ----------
  var cojo = null;
  function cuentas() { qa(".pl-kc").forEach(function (c, i) { var n = c.querySelectorAll(".pl-kd").length; q("header b", c).textContent = n; var b = q('[data-pl-kc="' + i + '"] b'); if (b) b.textContent = n; }); }
  function lleva(k, col) {
    var a = k.parentNode, z = q('.pl-kc[data-col="' + col + '"] .pl-ki'); if (a === z) return;
    k.style.setProperty("--i", 0); z.prepend(k); cuentas();
    manda(q("[data-pl-kan]").dataset.plKan, { act: "mover", pid: k.dataset.id, col: col }).then(function (j) { if (!j.ok) { a.prepend(k); cuentas(); } });
  }
  function orden(c) { manda(c.dataset.plCola, { act: "orden", ids: qa(".pl-pz", c).map(function (p) { return p.dataset.id; }).join(",") }).then(repinta); }
  function sube(p, d) { var o = d < 0 ? p.previousElementSibling : p.nextElementSibling; if (!o) return; p.parentNode.insertBefore(d < 0 ? p : o, d < 0 ? o : p); orden(p.parentNode); }
  document.addEventListener("dragstart", function (e) {
    var a = e.target.closest && e.target.closest(".pl-kd,.pl-pz,[data-pl-swap]"); if (e.target.closest && e.target.closest("[data-so-drag]")) setTimeout(function () { raiz.classList.add("pl-llevo"); }, 0);
    if (!a) return; cojo = a; e.dataTransfer.effectAllowed = "move"; setTimeout(function () { a.classList.add("so-mov"); }, 0);
  });
  document.addEventListener("dragend", function () { raiz.classList.remove("pl-llevo"); if (cojo) cojo.classList.remove("so-mov"); cojo = null; });
  function zona(e) { return !cojo || !e.target.closest ? null : e.target.closest(cojo.matches(".pl-kd") ? ".pl-kc" : cojo.matches(".pl-pz") ? ".pl-pz" : "[data-pl-swap]"); }
  document.addEventListener("dragover", function (e) { if (!cojo) return; var z = zona(e); qa(".so-aqui").forEach(function (x) { if (x !== z) x.classList.remove("so-aqui"); }); if (z && z !== cojo) { e.preventDefault(); z.classList.add("so-aqui"); } });
  document.addEventListener("drop", function (e) {
    var z = zona(e), a = cojo; if (!z || z === a) return; e.preventDefault(); z.classList.remove("so-aqui");
    if (a.matches(".pl-kd")) lleva(a, z.dataset.col);
    else if (a.matches(".pl-pz")) { var l = qa(".pl-pz", a.parentNode); a.parentNode.insertBefore(a, l.indexOf(a) < l.indexOf(z) ? z.nextSibling : z); orden(a.parentNode); }
    else manda(a.dataset.plSwap, { act: "cambiar", con: z.dataset.id }).then(function (j) { if (j.ok) { aviso("Han cambiado el día y la hora entre ellas.", "ok"); repinta(); } });
  });

  // ---------- crear una publicación: hashtags, emojis, enlace medido y música ----------
  var EMOJIS = "😀 😂 🤣 😊 😍 🥰 😎 🤩 🤔 😱 😅 😭 🙌 👏 👍 👇 👉 👆 🙏 💪 🤝 ✌️ 🫶 ❤️ 🧡 💛 💚 💙 💜 🖤 🔥 ✨ ⭐ 🌟 💥 ⚡ 🎉 🎁 🏆 🥇 💰 💸 💳 📈 📉 📊 💡 📌 📍 📅 ⏰ ⏳ ✅ ❌ ⚠️ ❗ ❓ 💬 📣 📢 🔔 📲 📱 💻 🎬 🎥 📸 🎙️ 🎵 🎧 🚀 ✈️ 🌍 🏠 🏢 🚗 ⚖️ 📄 📝 📚 🎓 🧠 👀 👶 👨‍👩‍👧 🐶 🍀 🌞 🌙 ❄️ ☕ 🍕 🍷 🎄 🇪🇸".split(" ");
  function caja(f) { return q(".np-ta:not([hidden]) textarea", f) || q("[data-so-cap]", f); }   // el texto que se está viendo
  function mete(f, txt, junto) {
    var c = caja(f), a = c.selectionStart, b = c.selectionEnd, v = c.value; if (a == null) a = b = v.length;
    var p = !junto && a && !/\s$/.test(v.slice(0, a)) ? " " : ""; c.value = v.slice(0, a) + p + txt + v.slice(b); a += p.length + txt.length; c.selectionStart = c.selectionEnd = a; c.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function emojis(p) { var c = q(".pl-emos", p); if (c.children.length) return; EMOJIS.forEach(function (x) { var b = el("button", "", x); b.type = "button"; b.dataset.plEmo = x; c.appendChild(b); }); }
  function puestos(f, c) { var ya = caja(f).value.toLowerCase().split(/\s+/); qa("[data-pl-ht]", c).forEach(function (b) { b.classList.toggle("on", ya.indexOf(b.dataset.plHt) >= 0); }); }
  function hashtags(f, p) {
    var c = q(".pl-hts", p), id = q("[data-so-cli]").value; if (c.dataset.id === id) return puestos(f, c); c.dataset.id = id; c.textContent = "";
    fetch(p.dataset.src + "?did=" + id, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j.tags.length) return c.appendChild(el("p", "hint", "Aún no hay hashtags en los vídeos de este cliente."));
      j.tags.forEach(function (t) { var b = el("button", "", t.t); b.type = "button"; b.title = t.n + " vídeos, " + t.v + " visitas de media"; b.dataset.plHt = t.t; b.appendChild(el("small", "tnum", t.v)); c.appendChild(b); }); puestos(f, c);
    }).catch(function () { delete c.dataset.id; });
  }
  var suena = null, pide = 0;
  function calla() { if (suena) { suena.pause(); suena = null; } qa(".pl-play.on").forEach(function (b) { b.classList.remove("on"); }); }
  function canciones(d) {
    var f = q("[data-so-form]"), n = ++pide, box = q(".pl-songs", d), u = d.dataset.src + "?did=" + q("[data-so-cli]").value + "&que=" + q("[data-pl-que].on", d).dataset.plQue + "&q=" + encodeURIComponent(q("input[type=search]", d).value.trim());
    calla(); box.textContent = ""; box.appendChild(el("p", "hint", "Buscando…"));
    fetch(u, { credentials: "same-origin" }).then(function (r) { return r.json(); }).catch(function () { return { error: "No hay conexión." }; }).then(function (j) {
      if (n !== pide) return; box.textContent = "";
      if (!j.ok || !j.audio.length) return box.appendChild(el("p", "hint", j.ok ? "Nada con ese nombre." : j.error));
      j.audio.forEach(function (a) {
        var r = el("div", "pl-mus"), i, s = el("span"), p = el("button", "pl-play"), b = el("button", "btn soft sm", "Poner"); p.type = b.type = "button";
        if (a.img) { i = el("img"); i.src = a.img; i.alt = ""; i.loading = "lazy"; i.referrerPolicy = "no-referrer"; } else { i = el("span", "pl-mi"); i.innerHTML = q("[data-pl-nota]", d).innerHTML; } r.appendChild(i);
        s.appendChild(el("b", "", a.title)); s.appendChild(el("small", "tnum", [a.who, a.secs ? Math.floor(a.secs / 60) + ":" + dos(a.secs % 60) : ""].filter(Boolean).join(" · "))); r.appendChild(s);
        if (a.src) { p.innerHTML = q("[data-pl-toca]", d).innerHTML; p.setAttribute("aria-label", "Oír " + a.title); p.addEventListener("click", function () { var on = p.classList.contains("on"); calla(); if (on) return; suena = new Audio(d.dataset.src + "?oir=" + encodeURIComponent(a.src)); p.classList.add("on"); suena.onended = calla; suena.play().catch(function () { calla(); aviso("No se puede oír esta.", "error"); }); }); r.appendChild(p); }
        b.addEventListener("click", function () { pon(f, a.id, a.title + (a.who ? " · " + a.who : "")); d.close(); }); r.appendChild(b); box.appendChild(r);
      });
    });
  }
  function pon(f, id, name) { var s = q("[name=ig_song]", f); s.value = id; q("[name=ig_song_name]", f).value = name; q("[data-pl-song]", f).hidden = q("[data-pl-song]", f).disabled = !id; q("[data-pl-sinson]", f).hidden = !!id; q("[data-pl-song] b", f).textContent = name; s.dispatchEvent(new Event("change", { bubbles: true })); }
  document.addEventListener("click", function (e) {
    var f = e.target.closest("[data-so-form]"), t = e.target.closest("button"), d; if (!t) return;
    if (f) {
      if (t.matches("[data-so-open=emoji]")) emojis(q("[data-so-pop=emoji]", f));
      else if (t.matches("[data-so-open=tags]")) hashtags(f, q("[data-so-pop=tags]", f));
      else if (t.matches("[data-pl-emo]")) mete(f, t.dataset.plEmo, true);
      else if (t.matches("[data-pl-ht]")) { if (t.classList.toggle("on")) mete(f, t.dataset.plHt); else { var c = caja(f); c.value = c.value.replace(new RegExp("\\s?" + t.dataset.plHt.replace(/[^#\wáéíóúñü]/g, "") + "(?![\\wáéíóúñü])", "i"), ""); c.dispatchEvent(new Event("input", { bubbles: true })); } }
      else if (t.matches("[data-pl-utm]")) {
        var u = q("#pl-u-l", f), err = q("[data-pl-uerr]", f), x; err.textContent = "";
        try { x = new URL(/^https?:/.test(u.value.trim()) ? u.value.trim() : "https://" + u.value.trim()); if (x.hostname.indexOf(".") < 0) throw 0; } catch (z) { err.textContent = "Pon un enlace que funcione."; u.focus(); return; }
        x.searchParams.set("utm_source", q("#pl-u-r", f).value); x.searchParams.set("utm_medium", "social"); var n = q("#pl-u-c", f).value.trim().toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); if (n) x.searchParams.set("utm_campaign", n); mete(f, x.href);
      } else if (t.matches("[data-pl-nosong]")) pon(f, "", "");
    }
    if (t.matches("[data-open=pl-musica]") && (d = q("#pl-musica")) && !q(".pl-songs", d).children.length) canciones(d);
    if (t.matches("[data-pl-que]")) { d = t.closest("dialog"); qa("[data-pl-que]", d).forEach(function (b) { b.classList.toggle("on", b === t); b.setAttribute("aria-pressed", String(b === t)); }); canciones(d); }
  });
  var espera;
  document.addEventListener("input", function (e) { if (e.target.matches("#pl-musica input[type=search]")) { clearTimeout(espera); espera = setTimeout(function () { canciones(q("#pl-musica")); }, 450); } });
  document.addEventListener("close", function (e) { if (e.target.id === "pl-musica") calla(); }, true);

  // ---------- al abrir la página ----------
  function abre() {
    enseña(); barra(); cuenta(); linea(); clearInterval(tic); tic = null;
    if (q("[data-pl-cd]") || q("[data-pl-ya]")) tic = setInterval(function () { cuenta(); if (!(Date.now() / 1000 % 30 | 0)) linea(); }, 1000);
    if (q("[data-pl-sem]")) { var h = qa(".pl-sd"), i = h.findIndex(function (x) { return x.classList.contains("hoy"); }); columna(Math.max(i, 0)); }
  }
  raiz.dataset.plNo = guardado();
  document.addEventListener("turbo:load", abre);
  document.addEventListener("turbo:load", function () { setTimeout(function () { raiz.classList.remove("pl-q"); delete raiz.dataset.plDir; }, 900); });
  document.addEventListener("turbo:before-cache", function () { clearInterval(tic); tic = null; var d = q("#pl-dia"); if (d && d.open) d.close(); });
})();

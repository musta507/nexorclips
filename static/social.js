/* Mensajes del panel (29 dic) y el agente de cada cliente (28 dic). Solo se carga en el panel nuevo.
   Todo va con delegación para que siga funcionando al cambiar de página con Turbo. */
(function () {
  "use strict";
  var timer = null, loading = false;
  function q(s, r) { return (r || document).querySelector(s); }
  function qa(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function grow(t) { if (window.CSS && CSS.supports("field-sizing", "content")) return; t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; }

  // ---------- un chat con la IA: se añade lo nuevo sin volver a pintar lo demás ----------
  // Lo usan el agente (aquí) y «Móviles» (movil.js, con window.CPCharla): se mueven igual porque es el mismo. hilo(): dónde van los mensajes
  var SALE = "cubic-bezier(.23,1,.32,1)", hablando = false;
  function quieto() { return document.hidden || window.matchMedia("(prefers-reduced-motion:reduce)").matches; }
  function espera(ms) { return new Promise(function (r) { setTimeout(r, quieto() ? 0 : ms); }); }
  function globo(cls, text) { var d = document.createElement("div"); d.className = "agt-b " + cls; d.appendChild(document.createElement("p")).textContent = text; return d; }
  function puntos() {
    var d = document.createElement("div"); d.className = "agt-b el agt-esc agt-sube";
    d.innerHTML = '<i></i><i></i><i></i><b class="sr-only">Escribiendo…</b>'; return d;
  }
  function charla(hilo) {
    var corta = null, sube = null;                                                            // corta(): termina de golpe lo que está diciendo
    // hasta dónde se baja: al final, pero sin pasarse del principio del último mensaje (uno largo se lee desde arriba)
    function fondo(h) {
      var l = h.parentNode, n = h.lastElementChild, alto = h.offsetTop + h.offsetHeight + 8 - l.clientHeight;
      return Math.max(0, Math.min(alto, n && n.matches(".el") ? h.offsetTop + n.getBoundingClientRect().top - h.getBoundingClientRect().top - 24 : alto));
    }
    function down() { var h = hilo(); if (h) h.parentNode.scrollTop = fondo(h); }
    // cambia algo y lo que ya había se desliza hasta su sitio nuevo. Si se está leyendo más arriba, no se mueve nada
    function mover(cambia, baja) {
      var h = hilo(); if (!h) return;
      var l = h.parentNode, pega = baja || fondo(h) - l.scrollTop < 90;
      var antes = Array.prototype.slice.call(h.children, -4).map(function (x) { return [x, x.getBoundingClientRect().top]; });
      cambia();
      if (!pega) return;
      l.scrollTop = fondo(h);
      var r = antes.filter(function (x) { return x[0].isConnected; })[0], salto = r ? r[1] - r[0].getBoundingClientRect().top : 0;
      if (Math.abs(salto) < 1 || quieto() || !h.animate) return;
      var va = new DOMMatrixReadOnly(getComputedStyle(h).transform).m42;                        // si aún se estaba moviendo, sigue desde ahí
      if (sube) sube.cancel();
      sube = h.animate([{ transform: "translateY(" + (va + salto) + "px)" }, { transform: "none" }], { duration: 380, easing: SALE });
    }
    // los tres puntos se abren hasta el ancho del mensaje y el texto sale palabra a palabra
    function contestar(n, esc) {
      var h = hilo(), p = q("p", n), texto = p.textContent, partes = texto.split(/(\s+)/), de = esc ? esc.offsetWidth : 0;
      var entra = function () { if (esc && esc.isConnected) esc.replaceWith(n); else h.appendChild(n); };
      n.removeAttribute("data-agt-new");
      qa("li", n).forEach(function (x, i) { x.style.setProperty("--n", Math.min(i, 8)); });
      if (quieto()) { mover(entra); return Promise.resolve(); }
      return new Promise(function (fin) {
        var a, van = 0, t0 = null, dura = Math.min(2600, Math.max(320, partes.length * 24));
        mover(function () {
          entra(); a = Math.ceil(n.getBoundingClientRect().width); p.textContent = ""; n.style.width = a + "px"; n.classList.add("agt-hab");
        });
        if (de) n.animate([{ width: de + "px" }, { width: a + "px" }], { duration: 300, easing: SALE });
        h.parentNode.setAttribute("aria-busy", "true");                                         // el lector de pantalla lo lee entero al final
        function termina() {
          if (corta !== termina) return;
          corta = null;
          mover(function () { p.textContent = texto; n.style.width = ""; n.classList.remove("agt-hab"); n.classList.add("agt-ya"); });
          h.parentNode.removeAttribute("aria-busy"); fin();
        }
        function paso(t) {
          if (corta !== termina) return;
          if (!n.isConnected || quieto()) { termina(); return; }
          if (t0 === null) t0 = t + 130;
          var hasta = Math.min(partes.length, Math.ceil(Math.max(0, t - t0) / dura * partes.length));
          if (hasta > van) mover(function () {
            for (; van < hasta; van++) { var s = document.createElement("span"); s.className = "agt-pal"; s.textContent = partes[van]; p.appendChild(s); }
          });
          if (van < partes.length) requestAnimationFrame(paso); else setTimeout(termina, 380);
        }
        corta = termina; requestAnimationFrame(paso);
      });
    }
    // lo que pone al lado de los puntos: el globo se abre hasta donde haga falta
    function nota(esc, x) {
      var s = q("em", esc), de = esc.offsetWidth; if (s && s.textContent === x) return;
      mover(function () { s = s || esc.appendChild(document.createElement("em")); s.textContent = x; });
      if (de && !quieto() && esc.animate) esc.animate([{ width: de + "px" }, { width: esc.offsetWidth + "px" }], { duration: 300, easing: SALE });
    }
    return { fondo: fondo, down: down, mover: mover, contestar: contestar, nota: nota, corta: function () { if (corta) corta(); }, habla: function () { return !!corta; } };
  }
  window.CPCharla = { crea: charla, puntos: puntos, quieto: quieto, espera: espera };
  function hilo() { return q("[data-agt-hilo]"); }
  var C = charla(hilo), fondo = C.fondo, down = C.down, mover = C.mover, contestar = C.contestar;
  // pone el chat como lo tiene el servidor. yo: lo que se acaba de mandar; esc: los tres puntos, que se convierten en la respuesta
  function igualar(box, now, yo, esc) {
    var h = hilo(), nuevos = [], t = q("#agt-tx", box), dice = function (n) { return q("p", n).textContent; };
    var S = qa("[data-agt-s]", h).pop(), N = q("[data-agt-s]", now);
    box.toggleAttribute("data-agt-busy", now.hasAttribute("data-agt-busy"));
    t.placeholder = q("#agt-tx", now).placeholder;
    mover(function () {
      qa(".agt-b[id]", h).forEach(function (o) { if (!q("#" + o.id, now)) o.remove(); });
      qa(".agt-b[id]", now).forEach(function (n) {
        var o = q("#" + n.id, h);
        if (!o) nuevos.push(n); else if (q("form", o) || q("form", n)) { o.classList.remove("agt-ya"); o.innerHTML = n.innerHTML; }
      });
      var mio = yo && nuevos.filter(function (n) { return n.classList.contains("yo"); }).pop();
      if (mio) { yo.id = mio.id; nuevos.splice(nuevos.indexOf(mio), 1); }
      if (S && S.classList.contains("agt-lee") && !(N && dice(N) === dice(S))) S.remove();     // ya ha terminado de leer
    });
    if (N && !qa("[data-agt-s]", h).some(function (n) { return dice(n) === dice(N); })) nuevos.push(N);
    nuevos.reduce(function (sigue, n) {
      return sigue.then(function () {
        var e = esc; esc = null;
        if (n.matches(".el:not(.agt-lee)")) return contestar(n, e);
        mover(function () { n.classList.add("agt-sube"); if (e) e.replaceWith(n); else h.appendChild(n); });
      });
    }, Promise.resolve()).catch(function () { location.reload(); }).then(function () { if (esc) mover(function () { esc.remove(); }); });      // antes que quedarse «escribiendo» para siempre
  }
  function chat(texto) { return q("[data-agt]", new DOMParser().parseFromString(texto, "text/html")); }
  async function pintar(yo, esc) {
    while (loading) await new Promise(function (r) { setTimeout(r, 60); });
    var box = q("[data-agt]"); if (!box) return false;
    loading = true;
    try {
      var r = await fetch(box.dataset.agt, { credentials: "same-origin", headers: { "Accept": "text/html" } }), now = r.ok && chat(await r.text());
      if (!now || !box.isConnected || (!yo && (hablando || C.habla()))) return false;
      igualar(box, now, yo, esc); return true;
    } catch (e) { return false; } finally { loading = false; }                                // sin conexión: se prueba en la próxima
  }
  // al abrir, lo que tiene que decir lo escribe delante de ti
  function saludar() {
    var n = q("[data-agt-new]"), e; if (!n) return;
    n.removeAttribute("data-agt-new"); if (quieto()) return;
    e = puntos(); n.replaceWith(e); down();
    setTimeout(function () { if (e.isConnected) contestar(n, e); }, 900);
    document.addEventListener("turbo:before-cache", function () { if (e.isConnected) e.replaceWith(n); }, { once: true });
  }
  // ---------- mensajes: se cambia solo lo que ha cambiado; lo que está abierto para contestar no se toca ----------
  var leyendo = false, otra;
  function leida(texto) { var d = new DOMParser().parseFromString(texto, "text/html"); return q(".ibx", d) ? d : null; }
  function poner(now, hecha) {
    var act = document.activeElement, en = act && act.matches && act.matches(":is([data-ib-form],[data-ib-cor]) textarea") ? act : null, i = en && en.selectionStart, j = en && en.selectionEnd;
    qa("[data-part]").forEach(function (old) {
      var n = q('[data-part="' + old.dataset.part + '"]', now); if (!n || n.innerHTML === (old.ibHtml || old.innerHTML)) return;      // ibHtml: como vino, sin las pruebas pintadas encima
      var html = n.innerHTML, vivas = qa(":is([data-ib-form],[data-ib-prb]):is([data-open],[data-wait])", old).map(function (f) { return f.closest("[data-ib-c]"); }).filter(function (c) { return c.id !== hecha; });
      if (!vivas.every(function (c) { return q("#" + c.id, n); })) return;      // se está contestando a alguien que ya no sale ahí: en la próxima
      qa("details[id][open]", old).forEach(function (d) { var m = q("#" + d.id, n); if (m) m.open = true; });
      vivas.forEach(function (c) { q("#" + c.id, n).replaceWith(c); });
      old.replaceChildren.apply(old, Array.prototype.slice.call(n.childNodes)); old.ibHtml = html;
    });
    filas();
    if (en && en.isConnected && document.activeElement !== en) { en.focus({ preventScroll: true }); en.setSelectionRange(i, j); }
  }
  async function repasar() {
    var aqui = location.href, r = await fetch(aqui, { credentials: "same-origin", headers: { "Accept": "text/html" } }), now = r.ok && leida(await r.text());
    var b0 = q("[data-ib]"), n0 = now && q("[data-ib]", now);
    if (!now || location.href !== aqui || !b0) return;
    if (n0) b0.dataset.ibV = n0.dataset.ibV;
    var s = q('.ib-cli select'), ns = q('.ib-cli select', now);   // cuántos esperan en cada cliente
    if (s && ns) {
      qa("option", s).forEach(function (o, i) { if (ns.options[i]) o.textContent = ns.options[i].textContent; });
      var b = q(".dd-btn > span", s.closest(".dd") || s); if (b) b.textContent = s.options[s.selectedIndex].text;
    }
    poner(now);
  }
  // el servidor lee las redes por detrás y contesta al momento: mientras lee, se le vuelve a preguntar enseguida
  async function leer(veces) {
    var box = q("[data-ib]"); if (!box || leyendo || document.hidden) return;
    leyendo = true; clearTimeout(otra); veces = veces || 0;
    try {
      var f = new FormData(); f.set("cliente", box.dataset.cliente); f.set("_csrf", box.dataset.token);
      var j = await (await fetch(box.dataset.ib, { method: "POST", body: f, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
      if (j.ok && !(j.leyendo && q("[data-ib-0]")) && (j.v !== box.dataset.ibV || q("[data-ib-0],[data-ib-ap]"))) await repasar();
      if (j.leyendo && veces < 12) otra = setTimeout(function () { leer(veces + 1); }, 1500);
    } catch (e) { /* sin conexión: se prueba en la próxima */ } finally { leyendo = false; }
  }
  function abrir() {
    qa("[data-ib-prb]").forEach(function (b) { delete b.dataset.wait; delete b.dataset.open; });
    if (!q(".ib-prb.on")) qa("[data-part]").forEach(function (p) { p.ibHtml = p.innerHTML; });
    filas();
    var c = q("[data-ib-aqui]"); if (c) { c.removeAttribute("data-ib-aqui"); c.scrollIntoView({ block: "center" }); }
    qa("[data-ib-form] textarea").forEach(function (t) { if (t.value) { grow(t); boton(t); } });
    setTimeout(leer, 300); timer = setInterval(function () { leer(); }, 60000);
  }
  // la barra: comentarios o privados. Las dos partes ya están en la página, así que cambia al momento
  function ver(cual) {
    qa("[data-ib-pane]").forEach(function (p) { p.hidden = p.dataset.ibPane !== cual; });
    qa("[data-ib-ver]").forEach(function (b) { var on = b.dataset.ibVer === cual; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    qa('.ibx input[name="ver"]').forEach(function (x) { x.value = cual; });
    var con = function (h) { var u = new URL(h, location.href); u.searchParams.set("ver", cual); u.searchParams.delete("hilo"); return u.toString(); };
    qa(".ib-nets a").forEach(function (a) { a.href = con(a.href); });
    history.replaceState(history.state, "", con(location.href));
  }
  async function mas(a) {
    a.setAttribute("aria-busy", "true"); a.classList.add("busy");
    try {
      var r = await fetch(a.href, { credentials: "same-origin", headers: { "Accept": "text/html" } }), now = r.ok && leida(await r.text());
      if (!now) throw 0;
      history.replaceState(history.state, "", a.href); poner(now);
    } catch (e) { a.removeAttribute("aria-busy"); a.classList.remove("busy"); toast("No ha llegado. Prueba otra vez.", "error"); }
  }

  // ---------- «Contestar»: la IA escribe el texto y lo deja en el recuadro para leerlo; no manda nada ----------
  function boton(t) { var b = q("[data-ib-ia] span", t.form); if (b && !t.form.dataset.busy) b.textContent = t.value.trim() ? "Mejorar con IA" : "Escribir con IA"; }
  function editar(f) { f.dataset.open = ""; boton(q("textarea", f)); return q("textarea", f); }
  function decir(f, texto, mal) { var o = q("[data-ib-ojo]", f); o.textContent = texto; o.classList.toggle("bad", !!mal); o.hidden = !texto; }
  async function borrador(b) {
    var f = b.form, j, body = new FormData(f), t = q("textarea", f), s = q("[data-ib-s]", f), cerrada = f.dataset.open === undefined, hueco = t.placeholder;
    if (f.dataset.busy) return;
    b = q(".ib-b [data-ib-ia]", f); f.dataset.busy = 1;
    if (cerrada) f.dataset.wait = "";                              // en la fila: la marca de la IA se llena y salen los puntos
    else { t.placeholder = "La IA está escribiendo…"; b.disabled = true; t.readOnly = true; decir(f, ""); q("span", b).textContent = "Escribiendo…"; }
    try {
      j = await (await fetch(f.dataset.draft, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
    } catch (e) { j = { ok: false, error: "No ha llegado. Prueba otra vez." }; }
    delete f.dataset.busy; delete f.dataset.wait; b.disabled = false; t.readOnly = false; t.placeholder = hueco;
    if (cerrada && !j.ok) { s.textContent = j.error; return; }       // no ha podido: se dice en la fila y no se abre nada
    if (cerrada) editar(f);
    if (j.ok) { t.value = j.text; grow(t); if (!document.activeElement || document.activeElement === document.body || f.contains(document.activeElement)) t.focus({ preventScroll: true }); }
    decir(f, j.ok ? (j.note ? "Ojo: " + j.note : "Léelo antes de enviarlo.") : j.error, !j.ok); boton(t);
  }
  // manda y pinta la respuesta en su sitio, sin recargar. Si no sale, vuelve lo escrito con el motivo
  async function mandar(f, ya) {
    var c = f.closest("[data-ib-c]"), b = q(ya ? "button" : ".ib-b .accent", f), body = new FormData(f), now = null;
    if (f.dataset.busy) return;
    f.dataset.busy = 1; b.disabled = true;
    try {
      var r = await fetch(f.action, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "text/html" } });
      now = r.ok && leida(await r.text());
    } catch (e) { /* se dice abajo */ }
    delete f.dataset.busy; b.disabled = false; f.dataset.sending = ""; b.classList.remove("busy"); b.removeAttribute("aria-busy");
    if (!now) { var x = "No se sabe si ha llegado. Míralo antes de repetirlo."; if (ya) toast(x, "error"); else decir(f, x, true); return; }
    poner(now, c.id);
    var mal = q("#" + c.id + " [data-ib-form][data-open] textarea");
    if (mal) { grow(mal); boton(mal); } else toast(ya ? "Quitado de los pendientes." : "Enviado.", "ok");
  }
  // ---------- «Probar» en cada mensaje: lo que contestaría la IA, sin mandarlo ----------
  // Lo probado se queda en esta pestaña del navegador ({número del mensaje: respuesta}) y se vuelve a pintar cuando la página se pone al día
  function nodo(tag, cls, texto) { var n = document.createElement(tag); if (cls) n.className = cls; if (texto) n.textContent = texto; return n; }
  function tecla(texto, attr, cls) { var b = nodo("button", "btn " + (cls || "soft") + " sm", texto); b.type = "button"; if (attr) b.setAttribute(attr, ""); return b; }
  function probadas() { try { return JSON.parse(sessionStorage.getItem("cp-filas")) || {}; } catch (e) { return {}; } }
  function guardaFila(id, r) { try { var d = probadas(); delete d[id]; d[id] = r; Object.keys(d).slice(0, -80).forEach(function (k) { delete d[k]; }); sessionStorage.setItem("cp-filas", JSON.stringify(d)); } catch (e) { /* sin sitio */ } }
  function deQuien(box) { return box.closest("[data-ib-c]").id; }
  function frase(texto, arriba) { var d = nodo("div", "ib-a"), p = nodo("p"); d.appendChild(nodo("span", "ib-ia", "IA")); if (arriba) p.appendChild(nodo("small", "", arriba)); p.appendChild(document.createTextNode(texto)); d.appendChild(p); return d; }
  function pintaFila(box, error) {
    var r = probadas()[deQuien(box)], b, pie;
    delete box.dataset.wait; delete box.dataset.open; box.removeAttribute("aria-busy"); box.replaceChildren(); box.classList.toggle("on", !!r);
    if (!r) { b = tecla("Probar", "data-ib-pr"); b.setAttribute("aria-label", "Probar qué contestaría la IA a " + box.dataset.de); box.appendChild(b); }
    else {
      box.appendChild(nodo("small", "ib-pr-t", "Prueba: no se ha enviado"));
      (r.done || []).forEach(function (x) { box.appendChild(nodo("small", "ib-pr-ok", "Apuntado. " + x)); });
      box.appendChild(frase(r.text || (r.do === "callar" ? "A esto no contestaría." : "No le mandaría nada.")));
      if (r.dm) box.appendChild(frase(r.dm, "Y por privado"));
      if (r.why && r.do !== "contestar") box.appendChild(nodo("small", "ib-pr-w", (r.do === "equipo" ? "Se lo pasaría al equipo: " : "Por qué: ") + r.why));
      pie = box.appendChild(nodo("div", "ib-pr-b")); pie.appendChild(tecla("Corregir", "data-ib-mal")); pie.appendChild(tecla("Probar otra vez", "data-ib-pr"));
    }
    if (error) { b = box.appendChild(nodo("p", "ib-ojo bad", error)); b.setAttribute("role", "alert"); }
  }
  function filas() { qa("[data-ib-prb]").forEach(function (b) { if (b.dataset.wait === undefined && b.dataset.open === undefined) pintaFila(b); }); }
  function pensando(box) {
    delete box.dataset.open; box.dataset.wait = ""; box.setAttribute("aria-busy", "true"); box.classList.remove("on"); box.replaceChildren();
    var d = nodo("div", "ib-bar"), p = nodo("span", "ib-pts"); p.innerHTML = '<i></i><i></i><i></i><b class="sr-only">Pensando…</b>'; d.appendChild(nodo("span", "ib-ia", "IA")); d.appendChild(p); box.appendChild(d);
  }
  async function pideFila(box, datos) {
    var f = new FormData(); f.set("_csrf", q("[data-ib]").dataset.token); Object.keys(datos).forEach(function (k) { f.set(k, datos[k]); });
    try { return await (await fetch(box.dataset.ibPrb, { method: "POST", body: f, credentials: "same-origin", headers: { "Accept": "application/json" } })).json(); }
    catch (e) { return { ok: false, error: "No ha llegado. Prueba otra vez." }; }
  }
  // bien: cómo tendría que contestar. Se lo apunta y vuelve a probar el mismo mensaje
  async function probarFila(box, bien) {
    if (box.dataset.wait !== undefined) return;
    var id = deQuien(box), era = probadas()[id] || {}, j, done;
    pensando(box);
    if (bien) {
      j = await pideFila(box, { act: "corregir", mal: era.text || "", bien: bien });
      if (!j.ok || !(j.done && j.done.length)) { pintaFila(box); corrige(box, bien, j.ok ? j.text : j.error, !j.ok); return; }      // no ha podido, o pregunta algo: se sigue corrigiendo
      done = j.done;
    }
    j = await pideFila(box, { act: "probar" });
    if (j.ok) guardaFila(id, { text: j.text, dm: j.dm, do: j.do, why: j.why, done: done });
    pintaFila(box, j.ok ? "" : (done ? "Apuntado, pero no se ha podido volver a probar. " : "") + j.error);
  }
  function corrige(box, texto, aviso, mal) {
    var f = nodo("form", "ib-ed"), t = nodo("textarea"), o = nodo("p", "ib-ojo" + (mal ? " bad" : ""), aviso), pie = nodo("div", "ib-b"), b = tecla("Corregir", "", "accent");
    f.setAttribute("data-ib-cor", ""); f.method = "post"; t.name = "bien"; t.rows = 2; t.maxLength = 2000; t.required = true; t.placeholder = "¿Cómo tendría que contestar?"; t.setAttribute("aria-label", t.placeholder);
    t.value = texto || ""; o.hidden = !aviso; o.setAttribute("role", "status"); b.type = "submit"; pie.appendChild(tecla("Cancelar", "data-ib-deja")); pie.appendChild(b);
    f.append(t, o, pie); var p = q(".ib-pr-b", box); if (p) p.remove();
    box.dataset.open = ""; box.appendChild(f); grow(t); t.focus({ preventScroll: true });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-ib-pr],[data-ib-mal],[data-ib-deja]"), box = b && b.closest("[data-ib-prb]"); if (!box) return;
    if (b.matches("[data-ib-pr]")) probarFila(box); else if (b.matches("[data-ib-mal]")) corrige(box); else pintaFila(box);
  });
  document.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-ib-cor]")) return;
    e.preventDefault(); var t = q("textarea", e.target); if (t.value.trim()) probarFila(e.target.closest("[data-ib-prb]"), t.value.trim());
  });
  document.addEventListener("input", function (e) { if (e.target.matches("[data-ib-cor] textarea")) grow(e.target); });

  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-ib-ia],[data-ib-ver],[data-ib-mas]"); if (!b) return;
    if (b.matches("[data-ib-ia]")) borrador(b);
    else if (b.matches("[data-ib-ver]")) ver(b.dataset.ibVer);
    else if (!e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); if (!b.classList.contains("busy")) mas(b); }
  });
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented || !e.target.matches("[data-ib-form],[data-ib-ya]")) return;
    e.preventDefault(); mandar(e.target, e.target.matches("[data-ib-ya]"));
  });
  document.addEventListener("input", function (e) { if (e.target.matches("[data-ib-form] textarea")) { grow(e.target); boton(e.target); } });
  document.addEventListener("change", function (e) {             // en público caben menos letras
    if (e.target.name === "act" && e.target.closest("[data-ib-form]")) q("textarea", e.target.form).maxLength = e.target.value === "privado" ? 880 : 290;
  });

  // mientras lee su web, el chat se va poniendo al día
  function mirar() {
    clearInterval(timer); timer = null; down(); saludar();
    if (q("[data-ib]")) { abrir(); return; }
    if (!q("[data-agt]")) return;
    if (!probando) pintaPrueba();
    timer = setInterval(function () { if (!document.hidden && !hablando && !C.habla() && q("[data-agt-busy]")) pintar(); }, 3000);
  }

  // ---------- hablar con él ----------
  function libre(f, b) { f.dataset.sending = ""; b.classList.remove("busy"); b.removeAttribute("aria-busy"); }      // app.js lo marca como «enviando»; aquí ya se ve
  // enseña que está escribiendo; si tarda, lo dice. M y h: otro chat que no es el de hablar
  function escribe(tras, M, h) {
    var esc = puntos(), av = [], nota = function (x) {
      if (esc.isConnected) M.nota(esc, x);
    };
    M = M || C; h = h || hilo();
    av.push(setTimeout(function () { if (h.isConnected) M.mover(function () { h.appendChild(esc); }, true); }, tras));
    av.push(setTimeout(nota, 7000, "Pensándolo bien…"), setTimeout(nota, 20000, "Sigo en ello…"));
    esc.para = function () { av.forEach(clearTimeout); if (!esc.isConnected && h.isConnected) h.appendChild(esc); };
    return esc;
  }
  async function hablar(f) {
    var t = q("textarea", f), b = q("button", f), err = q("[data-agt-err]", f), text = t.value.trim(), body = new FormData(f), h = hilo(), j;
    libre(f, b);
    if (!text || hablando) return;
    hablando = true; C.corta();
    var yo = globo("yo agt-sube", text), esc;
    b.disabled = true; err.hidden = true; t.value = ""; t.style.height = "";
    b.classList.remove("agt-va"); void b.offsetWidth; b.classList.add("agt-va");
    mover(function () { h.appendChild(yo); }, true);
    esc = escribe(quieto() ? 0 : 450);
    j = (await Promise.all([fetch(f.action, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); }).catch(function () { return { ok: false, error: "No ha llegado. Prueba otra vez." }; }), espera(1300)]))[0];
    esc.para(); b.disabled = false;
    if (!h.isConnected) { hablando = false; return; }                                          // se ha ido a otra página
    var ok = j.ok && await pintar(yo, esc);
    hablando = false;
    if (ok) return;
    mover(function () { esc.remove(); if (!j.ok) yo.remove(); });
    if (!j.ok && !t.value) t.value = text;
    err.textContent = j.ok ? "Te ha contestado, pero no ha llegado aquí. Recarga la página." : j.error; err.hidden = false; grow(t);
  }
  async function deshacer(f) {
    var b = q("button", f), body = new FormData(f), box = q("[data-agt]"), now = null, esc;
    libre(f, b);
    if (hablando) return;
    hablando = true; C.corta();
    b.disabled = true; body.set("act", "deshacer"); esc = escribe(0);
    try {
      var r = (await Promise.all([fetch(f.action, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "text/html" } }), espera(900)]))[0];
      now = r.ok && chat(await r.text());
    } catch (e) { /* se dice abajo */ }
    esc.para(); hablando = false; b.disabled = false;
    if (!box.isConnected) return;
    if (now) igualar(box, now, null, esc); else { mover(function () { esc.remove(); }); toast("No ha llegado. Prueba otra vez.", "error"); }
  }

  // ---------- probar: se le escribe como un seguidor y contesta lo mismo que vería esa persona, sin mandar nada ----------
  // Lo hablado se queda en esta pestaña del navegador: {comentario: [...], privado: [...]}. Cada cosa es {de, t, …}:
  // yo = lo que dice el «seguidor» · el = lo que contesta · fix = una corrección · ok = lo que apunta al corregirle. «viejo»: respuesta ya corregida
  var P = charla(function () { return q("[data-prb-hilo]"); }), probando = false, arregla = false;
  function prb() { return q("[data-prb]"); }
  function tipo() { return q("[data-prb-tipo].on").dataset.prbTipo; }
  function guardado(f) { try { return JSON.parse(sessionStorage.getItem("cp-prueba-" + f.dataset.prb)) || {}; } catch (e) { return {}; } }
  function guarda(f, k, filas) { try { var d = guardado(f); d[k] = filas.slice(-60); sessionStorage.setItem("cp-prueba-" + f.dataset.prb, JSON.stringify(d)); } catch (e) { /* sin sitio: se pierde al cerrar */ } }
  function peque(n, x, antes) { var s = document.createElement("small"); s.textContent = x; if (antes) n.insertBefore(s, n.firstChild); else n.appendChild(s); return n; }
  // los globos de una fila. Una respuesta puede ser dos: lo que se ve en público y el privado que sale después
  function globos(x) {
    if (x.de === "yo") return [globo("yo", x.t)];
    if (x.de === "fix") return [peque(globo("yo", x.t), "Corrección", true)];
    if (x.de === "ok") {
      var n = globo("el", x.t), u; if (x.l && x.l.length) { u = n.appendChild(document.createElement("ul")); x.l.forEach(function (y) { u.appendChild(document.createElement("li")).textContent = y; }); }
      return [n];
    }
    var v = [globo("el", x.t || (x.do === "callar" ? "A esto no contestaría." : "No le mandaría nada."))];
    if (x.otra) peque(v[0], "Ahora contestaría", true);
    if (x.dm) v.push(peque(globo("el", x.dm), "Y por privado", true));
    if (x.why && x.do !== "contestar") peque(v[0], (x.do === "equipo" ? "Se lo pasaría al equipo: " : "Por qué: ") + x.why);
    if (x.viejo) v.forEach(function (n) { n.classList.add("agt-vieja"); });
    return v;
  }
  // «Corregir» sale solo en la última respuesta
  function corregible(h) {
    qa("[data-prb-mal]", h).forEach(function (b) { b.parentNode.remove(); });
    var n = qa(".agt-b.el:not([data-prb-hola]):not(.agt-esc)", h).pop(), d; if (!n || n !== h.lastElementChild || n.classList.contains("agt-vieja")) return;
    d = n.appendChild(document.createElement("div")); d.className = "agt-bt";
    d.innerHTML = '<button type="button" class="btn soft sm" data-prb-mal>Corregir</button>';
  }
  function corrigiendo(si) {
    var f = prb(), t = q("textarea", f), c = q("[data-prb-cor]", f), filas = guardado(f)[tipo()] || [], r = filas.filter(function (x) { return x.de === "el"; }).pop();
    arregla = !!(si && r); c.hidden = !arregla; f.classList.toggle("agt-arr", arregla); t.maxLength = arregla ? 2000 : 600;
    if (arregla) q("span", c).textContent = "Corriges: " + (r.t || "no contestaría");
    t.placeholder = arregla ? "¿Cómo tendría que contestar?" : tipo() === "privado" ? "Escribe un privado de prueba…" : "Escribe un comentario de prueba…";
  }
  function pintaPrueba() {
    var f = prb(), h = q("[data-prb-hilo]"); if (!f || !h) return;
    var filas = guardado(f)[tipo()] || [], hola = q("[data-prb-hola]", h);
    h.replaceChildren.apply(h, [hola].concat(filas.reduce(function (v, x) { return v.concat(globos(x)); }, [])));
    corregible(h); q("[data-prb-cero]", f).hidden = !filas.length; corrigiendo(false); P.down();
  }
  // lo de antes de la última pregunta, como lo necesita la IA: sin las respuestas corregidas ni las correcciones
  function antes(filas) {
    var i = filas.map(function (x) { return x.de; }).lastIndexOf("yo");
    return JSON.stringify(filas.slice(0, i).filter(function (x) { return !x.viejo && (x.de === "yo" || x.de === "el") && (x.t || x.dm); })
      .map(function (x) { return { mine: x.de === "el", text: x.t || x.dm }; }));
  }
  function pide(f, datos) {
    var b = new FormData(); b.set("_csrf", q("[name=_csrf]", f).value); b.set("tipo", tipo());
    Object.keys(datos).forEach(function (k) { b.set(k, datos[k]); });
    return Promise.all([fetch(f.action, { method: "POST", body: b, credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); }).catch(function () { return { ok: false, error: "No ha llegado. Prueba otra vez." }; }), espera(1100)]).then(function (x) { return x[0]; });
  }
  // los globos de una respuesta salen uno detrás de otro, escritos palabra a palabra
  function decirlos(v, esc) {
    return v.reduce(function (sigue, n) { return sigue.then(function () { var e = esc; esc = null; return P.contestar(n, e); }); }, Promise.resolve());
  }
  async function probar(f) {
    var t = q("textarea", f), b = q(".btn.accent", f), err = q("[data-prb-err]", f), texto = t.value.trim(), h = q("[data-prb-hilo]"), k = tipo();
    var filas = guardado(f)[k] || [], ultima = filas.filter(function (x) { return x.de === "yo"; }).pop(), era = filas.filter(function (x) { return x.de === "el"; }).pop(), mal = arregla && era, yo, esc, j, v;
    libre(f, b);
    if (!texto || probando) return;
    probando = true; P.corta(); err.hidden = true; b.disabled = true; f.toggleAttribute("data-busy", true);
    t.value = ""; t.style.height = ""; b.classList.remove("agt-va"); void b.offsetWidth; b.classList.add("agt-va");
    yo = globos({ de: mal ? "fix" : "yo", t: texto })[0]; yo.classList.add("agt-sube");
    P.mover(function () { qa(".agt-bt", h).forEach(function (x) { x.remove(); }); h.appendChild(yo); }, true);
    esc = escribe(quieto() ? 0 : 450, P, h);
    if (mal) {
      j = await pide(f, { act: "corregir", texto: ultima.t, mal: era.t || "", bien: texto });
      if (j.ok) {
        var sabe = j.done && j.done.length;                                          // si no cambia nada es que pregunta algo: se le contesta con otra corrección
        if (sabe) era.viejo = true;
        v = { de: "ok", t: j.text, l: j.done }; filas.push({ de: "fix", t: texto }, v); guarda(f, k, filas);
        esc.para(); await decirlos(globos(v), esc);
        if (sabe) { corrigiendo(false); qa(".agt-b.el", h).forEach(function (n, i, a) { if (n !== a[0] && n.compareDocumentPosition(yo) & 4) n.classList.add("agt-vieja"); }); esc = escribe(quieto() ? 0 : 450, P, h); }
      }
      if (j.ok && sabe) j = await pide(f, { act: "probar", texto: ultima.t, hilo: antes(filas) });
      else if (j.ok) j = null;
    } else {
      filas.push({ de: "yo", t: texto });
      j = await pide(f, { act: "probar", texto: texto, hilo: antes(filas) });
    }
    if (j && j.ok) {
      v = { de: "el", t: j.text, dm: j.dm, do: j.do, why: j.why, otra: !!mal }; filas.push(v); guarda(f, k, filas);
      esc.para(); if (h.isConnected) await decirlos(globos(v), esc);
    } else if (j) {
      esc.para(); P.mover(function () { esc.remove(); if (!mal || arregla) yo.remove(); });
      if (!t.value && (!mal || arregla)) t.value = texto;
      err.textContent = j.error; err.hidden = false; grow(t);
    }
    probando = false; b.disabled = false; f.removeAttribute("data-busy");
    if (!h.isConnected) { if (prb()) pintaPrueba(); return; }                         // se ha ido a otra página mientras pensaba
    P.mover(function () { corregible(h); }); q("[data-prb-cero]", f).hidden = !filas.length;
  }
  // la barra de arriba: hablar con él o probarlo
  function verAgente(cual) {
    var u = new URL(location.href), v = q('.ib-cli input[name="ver"]');
    qa("[data-agt-pane]").forEach(function (p) { p.hidden = p.dataset.agtPane !== cual; });
    qa("[data-agt-ver]").forEach(function (b) { var on = b.dataset.agtVer === cual; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    q("[data-agt-h]").textContent = cual === "probar" ? "Probar el agente" : "Hablar con el agente";
    if (v) v.value = cual;
    u.searchParams.set("ver", cual); history.replaceState(history.state, "", u);
    if (cual === "probar") P.down(); else { down(); if (!hablando) pintar(); }          // lo corregido en la prueba también sale en el chat
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-agt-ver],[data-prb-tipo],[data-prb-mal],[data-prb-deja],[data-prb-cero]"), f = prb(); if (!b || !f) return;
    if (b.matches("[data-agt-ver]")) { verAgente(b.dataset.agtVer); return; }
    if (probando) return;
    if (b.matches("[data-prb-tipo]")) {
      qa("[data-prb-tipo]").forEach(function (x) { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", x === b); }); q("[data-prb-err]", f).hidden = true; pintaPrueba();
    } else if (b.matches("[data-prb-cero]")) { guarda(f, tipo(), []); pintaPrueba(); }
    else { corrigiendo(b.matches("[data-prb-mal]")); q("textarea", f).focus({ preventScroll: true }); }
  });

  document.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-agt-talk],[data-agt-undo],[data-prb]")) return;
    e.preventDefault(); if (e.target.matches("[data-prb]")) probar(e.target); else if (e.target.matches("[data-agt-undo]")) deshacer(e.target); else hablar(e.target);
  });
  document.addEventListener("mousedown", function (e) { if (e.target.closest(":is([data-agt-talk],[data-prb]) .agt-w .btn")) e.preventDefault(); });      // al enviar no se va el teclado del móvil
  document.addEventListener("click", function (e) {                                                  // con prisa: tocar y sale entero
    if (C.habla() && e.target.closest("[data-agt-log]")) C.corta(); if (P.habla() && e.target.closest("[data-prb-log]")) P.corta();
  });
  document.addEventListener("input", function (e) {
    if (!e.target.matches("#agt-tx,#prb-tx")) return;
    var M = e.target.id === "prb-tx" ? P : C, h = q(M === P ? "[data-prb-hilo]" : "[data-agt-hilo]"), pega = M.fondo(h) - h.parentNode.scrollTop < 90; grow(e.target); if (pega) M.down();
  });
  document.addEventListener("keydown", function (e) {            // con teclado, Intro manda; en el móvil, salta de línea
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || !e.target.matches("#agt-tx,#prb-tx") || !window.matchMedia("(pointer:fine)").matches) return;
    e.preventDefault(); e.target.form.requestSubmit();
  });
  document.addEventListener("change", function (e) { if (e.target.matches("[data-go]")) e.target.form.requestSubmit(); });
  // el modelo del agente: se guarda al elegirlo; si no llega, vuelve al que tenía
  document.addEventListener("focusin", function (e) { var s = e.target.closest(".agt-ai"); s = s && q("select", s); if (s && !s.dataset.era) s.dataset.era = s.value; });
  document.addEventListener("change", async function (e) {
    var s = e.target, body = new FormData(), j; if (!s.matches("[data-agt-ai]")) return;
    body.append("_csrf", q("[name=_csrf]", s.form).value); body.append("act", "modelo"); body.append("modelo", s.value);
    try { j = await (await fetch(s.dataset.agtAi, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json" } })).json(); } catch (x) { j = null; }
    if (j && j.ok) { s.dataset.era = s.value; return toast("Ahora usa " + j.name + ".", "ok"); }
    if (s.dataset.era) { s.value = s.dataset.era; s.dispatchEvent(new Event("input")); q(".dd-btn span", s.parentNode).textContent = s.options[s.selectedIndex].text; }
    toast("No se ha podido cambiar. Prueba otra vez.", "error");
  });
  document.addEventListener("turbo:load", mirar);
  document.addEventListener("turbo:render", mirar);
  if (document.readyState !== "loading") mirar(); else document.addEventListener("DOMContentLoaded", mirar);
})();

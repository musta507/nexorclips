/* Mensajes del panel (29 dic) y el agente de cada cliente (28 dic). Solo se carga en el panel nuevo.
   Todo va con delegación para que siga funcionando al cambiar de página con Turbo. */
(function () {
  "use strict";
  var timer = null, loading = false;
  function q(s, r) { return (r || document).querySelector(s); }
  function qa(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function down() { var l = q("[data-agt-log]"); if (l) l.scrollTop = l.scrollHeight; }
  function grow(t) { if (window.CSS && CSS.supports("field-sizing", "content")) return; t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; }

  // ---------- vuelve a pintar al agente sin perder lo que se está escribiendo ni lo que está abierto ----------
  async function pintar() {
    var box = q("[data-agt]"); if (!box || loading) return;
    loading = true;
    try {
      var r = await fetch(box.dataset.agt, { credentials: "same-origin", headers: { "Accept": "text/html" } });
      var now = r.ok && q("[data-agt]", new DOMParser().parseFromString(await r.text(), "text/html"));
      if (!now || !box.isConnected) return;
      var act = document.activeElement, id = box.contains(act) ? act.id : "", at = id && "selectionStart" in act ? act.selectionStart : null;
      qa("textarea[id]", box).forEach(function (t) { var n = now.querySelector("#" + t.id); if (n && t.value) n.value = t.value; });
      qa("details[id][open]", box).forEach(function (d) { var n = now.querySelector("#" + d.id); if (n) n.open = true; });
      box.replaceWith(now);
      if (id && q("#" + id)) { q("#" + id).focus({ preventScroll: true }); if (at !== null) q("#" + id).setSelectionRange(at, at); }
      qa("textarea", now).forEach(function (t) { if (t.value) grow(t); });
      down();
    } catch (e) { /* sin conexión: se prueba en la próxima */ } finally { loading = false; }
  }
  // ---------- mensajes: se cambia solo lo que ha cambiado; lo que está abierto para contestar no se toca ----------
  var leyendo = false;
  function leida(texto) { var d = new DOMParser().parseFromString(texto, "text/html"); return q(".ibx", d) ? d : null; }
  function poner(now, hecha) {
    var act = document.activeElement, en = act && act.matches && act.matches("[data-ib-form] textarea") ? act : null, i = en && en.selectionStart, j = en && en.selectionEnd;
    qa("[data-part]").forEach(function (old) {
      var n = q('[data-part="' + old.dataset.part + '"]', now); if (!n || n.innerHTML === old.innerHTML) return;
      var vivas = qa("[data-ib-form][data-open]", old).map(function (f) { return f.closest("[data-ib-c]"); }).filter(function (c) { return c.id !== hecha; });
      if (!vivas.every(function (c) { return q("#" + c.id, n); })) return;      // se está contestando a alguien que ya no sale ahí: en la próxima
      qa("details[id][open]", old).forEach(function (d) { var m = q("#" + d.id, n); if (m) m.open = true; });
      vivas.forEach(function (c) { q("#" + c.id, n).replaceWith(c); });
      old.replaceChildren.apply(old, Array.prototype.slice.call(n.childNodes));
    });
    if (en && en.isConnected && document.activeElement !== en) { en.focus({ preventScroll: true }); en.setSelectionRange(i, j); }
  }
  async function repasar() {
    var aqui = location.href, r = await fetch(aqui, { credentials: "same-origin", headers: { "Accept": "text/html" } }), now = r.ok && leida(await r.text());
    if (!now || location.href !== aqui || !q("[data-ib]")) return;
    var s = q('.ib-cli select'), ns = q('.ib-cli select', now);   // cuántos esperan en cada cliente
    if (s && ns) {
      qa("option", s).forEach(function (o, i) { if (ns.options[i]) o.textContent = ns.options[i].textContent; });
      var b = q(".dd-btn > span", s.closest(".dd") || s); if (b) b.textContent = s.options[s.selectedIndex].text;
    }
    poner(now);
  }
  async function leer() {
    var box = q("[data-ib]"); if (!box || leyendo || document.hidden) return;
    leyendo = true;
    try {
      var f = new FormData(); f.set("cliente", box.dataset.cliente); f.set("_csrf", box.dataset.token);
      var j = await (await fetch(box.dataset.ib, { method: "POST", body: f, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
      if (j.ok && (j.n || q("[data-ib-0]"))) await repasar();
    } catch (e) { /* sin conexión: se prueba en la próxima */ } finally { leyendo = false; }
  }
  function abrir() {
    var c = q("[data-ib-aqui]"); if (c) { c.removeAttribute("data-ib-aqui"); c.scrollIntoView({ block: "center" }); }
    qa("[data-ib-form] textarea").forEach(function (t) { if (t.value) { grow(t); boton(t); } });
    setTimeout(leer, 300); timer = setInterval(leer, 60000);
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

  // ---------- «Contestar con IA»: deja el texto en el recuadro para leerlo; no manda nada ----------
  function boton(t) { var b = q("[data-ib-ia] span", t.form); if (b && !t.form.dataset.busy) b.textContent = t.value.trim() ? "Mejorar con IA" : "Escribir con IA"; }
  function editar(f) { f.dataset.open = ""; boton(q("textarea", f)); return q("textarea", f); }
  function decir(f, texto, mal) { var o = q("[data-ib-ojo]", f); o.textContent = texto; o.classList.toggle("bad", !!mal); o.hidden = !texto; }
  async function borrador(b) {
    var f = b.form, j, body = new FormData(f), t, hueco;
    if (f.dataset.busy) return;
    t = editar(f); b = q(".ib-b [data-ib-ia]", f); hueco = t.placeholder; t.placeholder = "La IA está escribiendo…";
    f.dataset.busy = 1; b.disabled = true; t.readOnly = true; decir(f, ""); q("span", b).textContent = "Escribiendo…";
    try {
      j = await (await fetch(f.dataset.draft, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
    } catch (e) { j = { ok: false, error: "No ha llegado. Prueba otra vez." }; }
    delete f.dataset.busy; b.disabled = false; t.readOnly = false; t.placeholder = hueco;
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
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-ib-ia],[data-ib-mano],[data-ib-ver],[data-ib-mas]"); if (!b) return;
    if (b.matches("[data-ib-ia]")) borrador(b);
    else if (b.matches("[data-ib-mano]")) editar(b.form).focus();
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

  // mientras aprende o se examina, la pantalla se va poniendo al día
  function mirar() {
    clearInterval(timer); timer = null; down();
    if (q("[data-ib]")) { abrir(); return; }
    if (!q("[data-agt]")) return;
    timer = setInterval(function () { if (!document.hidden && q("[data-agt-busy]")) pintar(); }, 3000);
  }

  // ---------- hablar con él ----------
  function globo(cls, text) {
    var d = document.createElement("div"); d.className = "agt-b " + cls;
    d.appendChild(document.createElement("p")).textContent = text; q("[data-agt-log]").appendChild(d); down(); return d;
  }
  async function hablar(f) {
    var t = q("textarea", f), b = q("button:not([data-agt-tip])", f), err = q("[data-agt-err]", f), text = t.value.trim(), body = new FormData(f), j;
    if (!text || b.disabled) return;
    b.disabled = true; err.hidden = true; t.value = ""; t.style.height = "";
    var yo = globo("yo", text), el = globo("el agt-dots", "Pensando…");
    try {
      j = await (await fetch(f.action, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
    } catch (e) { j = { ok: false, error: "No ha llegado. Prueba otra vez." }; }
    b.disabled = false; el.remove();
    if (j.ok) { yo.remove(); await pintar(); return; }
    yo.remove(); if (!t.value) t.value = text;
    err.textContent = j.error; err.hidden = false; grow(t);
  }

  document.addEventListener("submit", function (e) {
    if (!e.target.matches("[data-agt-talk]")) return;
    e.preventDefault(); hablar(e.target);
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-agt-tip]"); if (!b) return;
    var t = q("textarea", b.form); t.value = b.textContent; t.focus(); grow(t);
  });
  document.addEventListener("input", function (e) { if (e.target.id === "agt-tx") grow(e.target); });
  document.addEventListener("keydown", function (e) {            // con teclado, Intro manda; en el móvil, salta de línea
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.target.id !== "agt-tx" || !window.matchMedia("(pointer:fine)").matches) return;
    e.preventDefault(); e.target.form.requestSubmit();
  });
  document.addEventListener("change", function (e) { if (e.target.matches("[data-go]")) e.target.form.requestSubmit(); });
  document.addEventListener("turbo:load", mirar);
  document.addEventListener("turbo:render", mirar);
  if (document.readyState !== "loading") mirar(); else document.addEventListener("DOMContentLoaded", mirar);
})();

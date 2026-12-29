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
  // ---------- mensajes: lee lo nuevo de las redes y cambia solo lo que ha cambiado, sin tocar lo que se está escribiendo ----------
  var lista = 0, alto = 0, leyendo = false;
  function alFinal() { var l = q("[data-ib-log]"); if (l) l.scrollTop = l.scrollHeight; }
  async function repasar() {
    var r = await fetch(location.href, { credentials: "same-origin", headers: { "Accept": "text/html" } }), aqui = location.href;
    var now = r.ok && new DOMParser().parseFromString(await r.text(), "text/html");
    if (!now || location.href !== aqui || !q("[data-ib]")) return;
    var s = q('.ib-top select[name="cliente"]'), ns = q('.ib-top select[name="cliente"]', now);   // cuántos esperan en cada cliente
    if (s && ns) {
      qa("option", s).forEach(function (o, i) { if (ns.options[i]) o.textContent = ns.options[i].textContent; });
      var b = q(".dd-btn > span", s.closest(".dd") || s); if (b) b.textContent = s.options[s.selectedIndex].text;
    }
    var sinHilo = !q("[data-ib-form]") && !q(".ib-no");
    if (sinHilo && q(".ib-c", now) && !q(".ib-vacio", now)) { q(".ib-c").replaceWith(q(".ib-c", now)); alFinal(); }
    qa("[data-part]").forEach(function (old) {
      var n = q('[data-part="' + old.dataset.part + '"]', now); if (!n || n.innerHTML === old.innerHTML) return;
      var top = old.scrollTop, abajo = old.scrollHeight - top - old.clientHeight < 60;
      old.innerHTML = n.innerHTML; old.scrollTop = old.matches("[data-ib-log]") && abajo ? old.scrollHeight : top;
    });
  }
  async function leer() {
    var box = q("[data-ib]"); if (!box || leyendo || document.hidden) return;
    leyendo = true;
    try {
      var f = new FormData(); f.set("cliente", box.dataset.cliente); f.set("_csrf", box.dataset.token);
      var j = await (await fetch(box.dataset.ib, { method: "POST", body: f, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
      if (j.ok && (j.n || q(".ib-0.agt-wait"))) await repasar();
    } catch (e) { /* sin conexión: se prueba en la próxima */ } finally { leyendo = false; }
  }
  function abrir() {
    var l = q("[data-ib-ls]"), box = q("[data-ib]"); if (!box) return;
    if (l) l.scrollTop = lista;
    var on = l && q(".ib-i.on", l);
    if (on && l.scrollHeight > l.clientHeight) {                 // la abierta siempre se ve en la lista
      var a = on.getBoundingClientRect(), b = l.getBoundingClientRect();
      if (a.top < b.top - 2 || a.bottom > b.bottom + 2) l.scrollTop += a.top - b.top - b.height / 3;
    }
    if (window.matchMedia("(max-width:900px)").matches) {
      var m = q(".ib-open .ib");
      window.scrollTo(0, m ? 0 : alto);
      if (m) box.style.setProperty("--ib-top", Math.round(m.getBoundingClientRect().top + window.scrollY + pie()) + "px");
    }
    alFinal(); qa("textarea", box).forEach(function (t) { if (t.value) { grow(t); boton(t); } });
    setTimeout(leer, 300); timer = setInterval(leer, 60000);
  }
  function pie() { var n = q(".adm-bar"), r = n && n.getBoundingClientRect(); return r && r.height && r.top > innerHeight / 2 ? innerHeight - r.top + 10 : 14; }
  document.addEventListener("turbo:before-visit", function () {
    var l = q("[data-ib-ls]"); if (l) lista = l.scrollTop;
    if (l && !q(".ib-open")) alto = window.scrollY;
  });

  // ---------- «Contestar con IA»: deja el texto en el recuadro para leerlo; no manda nada ----------
  function boton(t) { var b = q("[data-ib-ia] span", t.form); if (b && !t.form.dataset.busy) b.textContent = t.value.trim() ? "Mejorar con IA" : "Escribir con IA"; }
  function editar(f) { f.dataset.open = ""; alFinal(); return q("textarea", f); }
  async function borrador(b) {
    var f = b.form, ojo = q("[data-ib-ojo]", f), j, body = new FormData(f), t, hueco;
    if (f.dataset.busy) return;
    t = editar(f); b = q(".ib-b [data-ib-ia]", f); hueco = t.placeholder; t.placeholder = "La IA está escribiendo…";
    f.dataset.busy = 1; b.disabled = true; t.readOnly = true; ojo.hidden = true; q("span", b).textContent = "Escribiendo…";
    try {
      j = await (await fetch(f.dataset.draft, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json" } })).json();
    } catch (e) { j = { ok: false, error: "No ha llegado. Prueba otra vez." }; }
    delete f.dataset.busy; b.disabled = false; t.readOnly = false; t.placeholder = hueco;
    if (j.ok) { t.value = j.text; grow(t); alFinal(); t.focus({ preventScroll: true }); }
    ojo.textContent = j.ok ? (j.note ? "Ojo: " + j.note : "Léelo antes de enviarlo.") : j.error;
    ojo.classList.toggle("bad", !j.ok); ojo.hidden = false; boton(t);
  }
  document.addEventListener("click", function (e) { var b = e.target.closest("[data-ib-ia]"); if (b) borrador(b); else if ((b = e.target.closest("[data-ib-mano]"))) editar(b.form).focus(); });
  document.addEventListener("input", function (e) { if (e.target.id === "ib-tx") { grow(e.target); boton(e.target); } });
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

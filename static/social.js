/* Respuestas del panel: el agente de cada cliente (28 dic). Solo se carga en el panel nuevo.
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
  // mientras aprende o se examina, la pantalla se va poniendo al día
  function mirar() {
    clearInterval(timer); timer = null; down();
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

/* Respuestas automáticas del panel (28 dic). Solo se carga en el panel nuevo.
   Todo va con delegación para que siga funcionando al cambiar de página con Turbo. */
(function () {
  "use strict";
  function q(s, r) { return (r || document).querySelector(s); }
  function qa(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }

  // ---------- qué partes del formulario se ven: «ia comentario» = las dos cosas; «fijo|comentario» = una de las dos ----------
  function partes(f) {
    var kind = q("[name=kind]:checked", f), ai = q("[name=ai]:checked", f); if (!kind || !ai) return;
    var now = [kind.value, ai.value === "1" ? "ia" : "fijo"];
    qa("[data-au-if]", f).forEach(function (x) {
      x.hidden = !x.dataset.auIf.split(" ").every(function (t) { return t.split("|").some(function (o) { return now.indexOf(o) >= 0; }); });
    });
  }
  function cliente(f) {
    var id = q("[data-so-cli]", f).value;
    qa("[data-so-accs]", f).forEach(function (g) {
      var on = g.dataset.soAccs === id; g.hidden = !on;
      qa("input", g).forEach(function (i) { i.disabled = !on; });
    });
  }

  // ---------- «Pruébala»: la IA contesta a un texto inventado con lo que hay escrito en el formulario ----------
  async function probar(box) {
    var f = box.closest("form"), out = q("[data-au-out]", box), b = q("[data-au-go]", box), j;
    if (b.disabled) return;
    b.disabled = true; out.hidden = false; out.className = "au-out"; out.textContent = "La IA está escribiendo…";
    try {
      var r = await fetch(box.dataset.auTry, { method: "POST", body: new FormData(f), credentials: "same-origin", headers: { "Accept": "application/json" } });
      j = await r.json();
    } catch (e) { j = { ok: false, error: "No ha podido contestar. Prueba otra vez." }; }
    b.disabled = false; out.textContent = "";
    if (!j.ok) { out.classList.add("bad"); out.textContent = j.error; return; }
    [["small", j.head], ["p", j.text], ["small", j.why], ["small", j.dm]].forEach(function (x) {
      if (x[1]) { var n = document.createElement(x[0]); n.textContent = x[1]; out.appendChild(n); }
    });
  }

  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.matches("[data-go]")) { t.form.requestSubmit(); return; }
    var f = t.closest("[data-so-form]"); if (!f) return;
    if (t.matches("[data-so-cli]")) cliente(f);
    else if (t.matches("[data-au-kind]")) partes(f);
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-au-go]"); if (b) probar(b.closest("[data-au-try]"));
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || !e.target.matches("[data-au-try] input")) return;
    e.preventDefault(); probar(e.target.closest("[data-au-try]"));          // que Intro no guarde el formulario
  });
  function mirar() { qa("[data-so-form]").forEach(function (f) { cliente(f); partes(f); }); }
  document.addEventListener("turbo:load", mirar);
  document.addEventListener("turbo:render", mirar);
  if (document.readyState !== "loading") mirar(); else document.addEventListener("DOMContentLoaded", mirar);
})();

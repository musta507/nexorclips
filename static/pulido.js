// Acabado fino (29 dic 2026). Va con pulido.css: solo en el panel nuevo y si «Acabado nuevo» está puesto en Ajustes.
(function () {
  "use strict";
  var raiz = document.documentElement;

  // ---- hacia dónde se navega: «atrás» y «adelante» del navegador no repiten la entrada de página nueva
  document.addEventListener("turbo:visit", function (e) { raiz.dataset.nav = e.detail && e.detail.action === "restore" ? "atras" : "alante"; });

  // ---- «← Clientes»: si la página de antes ES esa, se vuelve de verdad (con sus filtros y a la misma altura) en vez de
  // abrirla otra vez desde cero. Se mira el historial real del navegador; si no se puede saber, el enlace hace lo de siempre.
  function anterior() {
    try {
      var n = window.navigation, i = n.currentEntry.index;
      return i > 0 ? new URL(n.entries()[i - 1].url) : null;
    } catch (e) { return null; }
  }
  function esLaMisma(destino, antes) {
    if (!antes || antes.origin !== destino.origin || antes.pathname !== destino.pathname) return false;
    var ok = true;
    destino.searchParams.forEach(function (v, k) { if (antes.searchParams.get(k) !== v) ok = false; });
    return ok;
  }
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest("a.back, a.cn-up, a[aria-label^='Volver a']");
    if (!a || !a.href || a.target === "_blank" || a.hasAttribute("download")) return;
    var u; try { u = new URL(a.href); } catch (err) { return; }
    if (u.hash || !esLaMisma(u, anterior())) return;
    e.preventDefault(); e.stopPropagation();
    history.back();
  }, true);

  // ---- las fotos que tardan aparecen con un fundido; las que ya estaban guardadas salen al momento
  var desde = performance.now(), quieto = window.matchMedia && matchMedia("(prefers-reduced-motion:reduce)");
  document.addEventListener("turbo:load", function () { desde = performance.now(); });
  document.addEventListener("load", function (e) {
    var i = e.target;
    if (!i || i.tagName !== "IMG" || !i.animate || (quieto && quieto.matches) || performance.now() - desde < 250) return;
    i.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, easing: "ease-out" });
  }, true);

  // ---- Escape cierra también el menú de tu cuenta y la campanita, y devuelve el foco a su botón
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented || document.querySelector("dialog[open]")) return;
    document.querySelectorAll("details.user-menu[open], details.bell-menu[open], details.pn-me[open]").forEach(function (d) {
      d.open = false; var s = d.querySelector("summary"); if (s) s.focus();
    });
  });
})();

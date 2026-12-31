/* La página donde el cliente da el visto bueno cuando el vídeo sale en TikTok (31 dic). Lo que manda está en social_posts.tt_choose: esto solo
   apaga el botón mientras falta algo y dice qué falta, como pide TikTok. Sin JavaScript también funciona. */
(function () {
  "use strict";
  function q(s, r) { return r.querySelector(s); }
  function mira(f) {
    var falta = "", b = q("button[value=ok]", f);
    Array.prototype.forEach.call(f.querySelectorAll("[data-tt]"), function (x) {
      var p = q("[data-tt-priv]", x); if (!p) { falta = "no"; return; }
      var promo = q("[name$=_promo]", x).checked, mia = q("[name$=_mine]", x).checked, otra = q("[name$=_paid]", x).checked && promo, solo = q("option[value=SELF_ONLY]", p);
      if (solo) solo.disabled = otra;
      if (otra && p.value === "SELF_ONLY") p.value = "";
      q("[data-tt-solo]", x).hidden = !(otra && solo);
      q("[data-tt-marca]", x).hidden = !otra;
      q("[data-tt-falta]", x).hidden = !(promo && !mia && !otra);
      if (promo && !mia && !otra) falta = falta || "Di si promociona tu marca, a otra marca o las dos cosas.";
      if (!p.value) falta = falta || "Elige quién puede ver el vídeo.";
    });
    var v = q("[name=video]", f); if (v && !v.value) falta = falta || "Sube el vídeo.";      // «Programar» de los clippers
    b.disabled = !!falta; b.title = falta === "no" ? "" : falta;
  }
  function todo() { Array.prototype.forEach.call(document.querySelectorAll("[data-visto]"), mira); }
  if (!window._visto) {
    window._visto = true;
    document.addEventListener("change", function (e) { var f = e.target.closest && e.target.closest("[data-visto]"); if (f) mira(f); });
    document.addEventListener("turbo:load", todo); document.addEventListener("turbo:render", todo);
  }
  todo();
})();

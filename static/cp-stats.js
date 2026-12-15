/* Estadísticas de la landing (clipprofit.es) para «Tráfico de la landing» del panel.
   Se pega en la landing: <script src="https://app.clipprofit.es/cp.js" defer></script>
   Sin cookies y sin guardar nada en el dispositivo: cada carga de página es una visita nueva.
   Cuenta: de dónde viene, tiempo con la página delante, hasta dónde baja, qué botones pulsa (texto del botón o
   data-boton="…"; plan con data-plan="…" en el botón o en su tarjeta), qué secciones ve (<section id> o data-seccion)
   y si abre el calendario de reserva o termina de reservar (avisos de la ventana de /reservar). */
(function () {
  if (window.__cpStats) return;
  window.__cpStats = true;
  var me = document.currentScript && document.currentScript.src;
  var api = (me ? new URL(me).origin : "https://app.clipprofit.es") + "/api/landing";
  var abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789", v = "";
  var rnd = window.crypto && crypto.getRandomValues ? crypto.getRandomValues(new Uint8Array(20)) : null;
  for (var i = 0; i < 20; i++) v += abc[(rnd ? rnd[i] : Math.floor(Math.random() * 256)) % abc.length];

  function send(o) {
    o.v = v;
    var body = JSON.stringify(o);
    try {
      if (navigator.sendBeacon && navigator.sendBeacon(api, new Blob([body], { type: "text/plain" }))) return;
    } catch (e) {}
    try { fetch(api, { method: "POST", body: body, keepalive: true, mode: "cors", headers: { "Content-Type": "text/plain" } }); } catch (e) {}
  }
  var tz = "";
  try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) {}
  // Al pasar de una página de la landing a otra (portada → agendar) sigue siendo la misma visita: el enlace lleva
  // ?cpv=<visita> y aquí se quita de la barra de direcciones para que no se comparta.
  var url0 = location.href, prev = "";
  try {
    var q = new URLSearchParams(location.search);
    prev = q.get("cpv") || "";
    if (prev) { q.delete("cpv"); history.replaceState(history.state, "", location.pathname + (q.toString() ? "?" + q : "") + location.hash); }
  } catch (e) {}
  send({ t: "start", r: document.referrer, u: url0, p: prev, tz: tz, w: window.innerWidth });

  // Tiempo con la página delante (si no se toca nada en 60 s, deja de contar) y hasta dónde baja
  var secs = 0, scroll = 0, idle = 0, sentS = -1, sentD = -1;
  function medir() {
    var h = Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0);
    var d = h > 0 ? Math.round(Math.min(1, (window.scrollY + window.innerHeight) / h) * 100) : 100;
    if (d > scroll) scroll = d;
  }
  ["scroll", "mousemove", "keydown", "touchstart", "click"].forEach(function (ev) {
    window.addEventListener(ev, function () { idle = 0; if (ev === "scroll") medir(); }, { passive: true });
  });
  medir();
  setInterval(function () {
    if (document.visibilityState === "visible" && idle < 60) secs++;
    idle++;
  }, 1000);
  function ping() {
    if (secs === sentS && scroll === sentD) return;
    sentS = secs; sentD = scroll;
    send({ t: "ping", s: secs, d: scroll });
  }
  setInterval(ping, 15000);
  document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") ping(); });
  window.addEventListener("pagehide", ping);

  // Botones y enlaces pulsados
  function texto(el) {
    return (el.getAttribute("data-boton") || el.getAttribute("aria-label") || el.innerText || el.value || "")
      .replace(/\s+/g, " ").trim().slice(0, 60);
  }
  document.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest("[data-boton],a,button,[role=button],input[type=submit]");
    if (!el) return;
    var a = el.closest("a[href]");
    if (a && a.host === location.host && a.pathname !== location.pathname) {        // otra página de la landing
      try { var to = new URL(a.href); to.searchParams.set("cpv", v); a.href = to.toString(); } catch (x) {}
    }
    var k = texto(el);
    if (!k) return;
    var pl = el.closest("[data-plan]");
    send({ t: "clic", k: k, p: pl ? pl.getAttribute("data-plan") : "" });
  }, true);

  // Secciones vistas (al menos un 40 % en pantalla)
  function nombre(sec) {
    if (sec.getAttribute("data-seccion")) return sec.getAttribute("data-seccion");
    var h = sec.querySelector("h1,h2,h3");
    if (h && h.innerText.trim()) return h.innerText.replace(/\s+/g, " ").trim().slice(0, 60);
    return sec.id || "";
  }
  if ("IntersectionObserver" in window) {
    var visto = {};
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (x) {
        if (!x.isIntersecting) return;
        var k = nombre(x.target);
        if (k && !visto[k]) { visto[k] = 1; send({ t: "seccion", k: k }); }
        io.unobserve(x.target);
      });
    }, { threshold: 0.4 });
    var mirar = function () { document.querySelectorAll("section,[data-seccion]").forEach(function (s) { io.observe(s); }); };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mirar); else mirar();
  }

  // Calendario de reserva (la ventana de /reservar avisa al abrirse y al terminar)
  var abierto = false, hecho = false;
  window.addEventListener("message", function (e) {
    if (e.origin !== new URL(api).origin) return;
    var t = e.data && e.data.type;
    if (t === "clipprofit-reservar-lista") {
      try { e.source.postMessage({ type: "clipprofit-visita", v: v }, e.origin); } catch (x) {}   // la reserva sabrá de qué visita es
      if (!abierto) { abierto = true; send({ t: "cal" }); }
    }
    if (t === "clipprofit-reservado" && !hecho) { hecho = true; send({ t: "reserva" }); }
  });
})();

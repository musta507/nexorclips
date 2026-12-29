/* Qué vídeo trae clientes: el trocito que va en la web de un cliente (lo sirve /cw.js?c=<su código>, que le pone delante CP).
   Sin cookies y sin guardar nada en el dispositivo. Solo avisa de dos cosas: que alguien llega desde sus redes, y que esa persona
   contacta (WhatsApp, llamada, correo, formulario, reserva o la página de gracias). No lee lo que se escribe en ningún formulario. */
(function (cfg, me) {
  if (window.__cpWeb || !cfg || navigator.globalPrivacyControl) return;
  window.__cpWeb = true;
  var api = (me ? new URL(me).origin : "https://app.clipprofit.es") + "/api/web", abc = "abcdefghijklmnopqrstuvwxyz0123456789", v = "", i;
  var rnd = window.crypto && crypto.getRandomValues ? crypto.getRandomValues(new Uint8Array(20)) : null, hecho = {};
  for (i = 0; i < 20; i++) v += abc[(rnd ? rnd[i] : Math.floor(Math.random() * 256)) % abc.length];

  function manda(o) {
    o.c = cfg.c; o.v = v;
    var body = JSON.stringify(o);
    try { if (navigator.sendBeacon && navigator.sendBeacon(api, new Blob([body], { type: "text/plain" }))) return; } catch (e) {}
    try { fetch(api, { method: "POST", body: body, keepalive: true, mode: "cors", headers: { "Content-Type": "text/plain" } }); } catch (e) {}
  }
  function logro(g) { if (!hecho[g]) { hecho[g] = 1; manda({ t: "logro", g: g }); } }

  // 1) Llega: con un enlace nuestro, desde otra web o dentro de la app de una red. Lo demás ni se manda.
  var q = new URLSearchParams(location.search), otra = "";
  try { otra = document.referrer && new URL(document.referrer).host !== location.host ? new URL(document.referrer).origin : ""; } catch (e) {}
  if (q.has("cp-prueba")) manda({ t: "prueba" });
  else if (q.has("cp") || q.has("utm_source") || otra || /Instagram|FBAN|FBAV|FB_IAB|musical_ly|BytedanceWebview|TikTok/i.test(navigator.userAgent)) {
    var u = {}; ["cp", "utm_source", "utm_medium", "utm_content", "utm_term"].forEach(function (k) { if (q.get(k)) u[k] = q.get(k).slice(0, 120); });
    manda({ t: "entra", u: u, r: otra });
  }

  // 2) Contacta
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href],area[href]"), h = a ? a.href : "";
    if (/^(https?:\/\/(wa\.me|(api|web|chat)\.whatsapp\.com)\/|whatsapp:)/i.test(h)) logro("whatsapp");
    else if (/^tel:/i.test(h)) logro("llamada");
    else if (/^mailto:/i.test(h)) logro("correo");
  }, true);
  document.addEventListener("submit", function (e) {                 // solo si pide cómo contactar: ni buscadores ni entrar con contraseña
    var f = e.target;
    if (f.querySelector && !f.querySelector("input[type=password]") && f.querySelector("input[type=email],input[type=tel],input[name*=mail i],input[name*=tel i],input[name*=phone i]")) logro("formulario");
  }, true);
  window.addEventListener("message", function (e) {                  // los calendarios y formularios que van dentro de la página
    var d = e.data, h = ""; try { h = new URL(e.origin).hostname; } catch (x) { return; }
    if (!d || typeof d !== "object") return;
    if (/(^|\.)calendly\.com$/.test(h) && d.event === "calendly.event_scheduled") logro("reserva");
    else if (/(^|\.)cal\.com$/.test(h) && /bookingSuccessful/.test(d.type || d.fullType || "")) logro("reserva");
    else if (/(^|\.)hubspot\.com$/.test(h) && d.meetingBookSucceeded) logro("reserva");
    else if (d.type === "hsFormCallback" && d.eventName === "onFormSubmitted") logro("formulario");
  });
  var antes = "";
  function pagina() {
    if (location.pathname === antes) return;
    antes = location.pathname;
    if (cfg.g && antes.replace(/\/+$/, "").toLowerCase() === cfg.g) logro("reserva");
  }
  pagina();
  if (cfg.g) setInterval(pagina, 1000);                              // hay webs que cambian de página sin cargarla
})(window.CP_WEB, document.currentScript && document.currentScript.src);

/* Para la web de un cliente: avisa al panel de ClipProfit de que quien llegó desde un mensaje automático ha reservado.
   - En su página:            <script src="https://app.clipprofit.es/static/reserva.js" defer></script>
     (si el calendario es de Calendly o GoHighLevel y está dentro de la página, no hace falta nada más)
   - En la página de gracias: <script src="https://app.clipprofit.es/static/reserva.js" data-reserva defer></script>
   Solo guarda el código de su enlace mientras la pestaña está abierta; se borra al cerrarla. No guarda nada de la persona. */
(function () {
  "use strict";
  var me = document.currentScript; if (!me) return;
  var api = new URL(me.src).origin + "/api/reserva", K = "clipprofit_cp", c = "", sent = false;
  try { c = new URLSearchParams(location.search).get("cp") || ""; } catch (e) {}
  try { if (c) sessionStorage.setItem(K, c); else c = sessionStorage.getItem(K) || ""; } catch (e) {}
  if (!/^[a-z2-9]{10}$/.test(c)) return;
  function done() {
    if (sent) return; sent = true;
    try { if (navigator.sendBeacon && navigator.sendBeacon(api, new Blob([c], { type: "text/plain" }))) return; } catch (e) {}
    try { fetch(api, { method: "POST", body: c, keepalive: true, mode: "cors", headers: { "Content-Type": "text/plain" } }); } catch (e) {}
  }
  if (me.hasAttribute("data-reserva")) done();
  window.addEventListener("message", function (e) {
    var h = ""; try { h = new URL(e.origin).hostname; } catch (x) {}
    var d = e.data;
    if (/(^|\.)calendly\.com$/.test(h) && d && d.event === "calendly.event_scheduled") done();
    if (/(^|\.)(leadconnectorhq|msgsndr|gohighlevel)\.com$/.test(h) && Array.isArray(d) && d[0] === "msgsndr-booking-complete") done();
  });
})();

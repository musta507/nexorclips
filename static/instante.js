// Todo al instante (29 dic 2026, Mustapha: «hay botones que tengo que pulsar 2 veces o pulso y tengo que esperar… quiero todo al instante»).
// Solo en el panel nuevo. Cuatro cosas:
//   1) Las secciones ya vistas (y las del menú, que se piden por detrás) se guardan en la memoria de esta pestaña: al pulsar salen en el acto.
//   2) Si la copia tiene unos segundos, se pide otra por detrás y, si algo ha cambiado y no se está tocando nada, se cambia sin saltos.
//   3) Pulsar otra vez lo que ya está cargando no lo empieza de nuevo.
//   4) Si hay que esperar, lo pulsado se atenúa enseguida: se ve que ha funcionado.
// Al guardar, borrar o mandar cualquier cosa se tiran todas las copias. No se guarda nada en el disco ni sobrevive a cerrar la pestaña.
(function () {
  "use strict";
  if (!window.Turbo || !Turbo.navigator || !Turbo.navigator.proposeVisit) return;
  var nav = Turbo.navigator, raiz = document.documentElement;
  // páginas que solo se leen. Ajustes, los editores y el agente no están: ahí una copia de antes podría pisar algo
  var SI = /^\/admin(\/(distribucion(\/\d+)?|cuentas|informes|publicaciones(\/ideas)?|respuestas|solicitudes|trafico|anuncios|equipo))?$/;
  var FRESCA = 8000, VIEJA = 600000, REPASO = 180000, CABEN = 36;
  var copias = new Map(), pidiendo = new Map(), obra = 0, tocado = 0;

  function dir(u) { u = new URL(u, location.href); u.hash = ""; return u; }
  function vale(u) { return u.origin === location.origin && (SI.test(u.pathname) && !u.searchParams.has("hilo") || esNueva(u) && !u.searchParams.has("dia") && !u.searchParams.has("hora")); }
  // «Nueva publicación» en blanco: se guarda una sola copia por cliente y, al pulsar una hora del calendario, se le pone ese día y esa hora
  var NUEVA = "/admin/publicaciones/nueva", DI = ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"], ME = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  function esNueva(u) { return u.pathname === NUEVA && Array.from(u.searchParams.keys()).every(function (k) { return /^(cliente|dia|hora)$/.test(k); }); }
  function nueva(u) {
    var d = u.searchParams.get("dia"), h = u.searchParams.get("hora"), b = new URL(u), c, f, t;
    b.searchParams.delete("dia"); b.searchParams.delete("hora"); c = copia(b.href); if (!c) return null;
    // sin día y hora sale «dentro de una hora»: una copia de la hora anterior ya no vale
    if (!d || !h) return !d && !h && new Date(c.t).getHours() === new Date().getHours() ? c : null;
    if (!/^20\d\d-\d\d-\d\d$/.test(d) || !/^\d\d:\d\d$/.test(h) || isNaN(f = new Date(d + "T12:00:00"))) return null;
    t = DI[f.getDay()] + " " + f.getDate() + " " + ME[f.getMonth()];
    var n = 0, pon = function (re, v) { b = b.replace(re, function (_, a, z) { n++; return a + v + z; }); };
    b = c.h; pon(/(<input id="so-day"[^>]* value=")[^"]*(")/, d); pon(/(<input id="so-hour"[^>]* value=")[^"]*(")/, h); pon(/(<b data-np-dia>)[^<]*(<)/, t); pon(/(<b class="tnum" data-np-hora>)[^<]*(<)/, h);
    return n === 4 ? { h: b, t: c.t } : null;                                               // si la página cambia y no se encuentra algo, se pide entera
  }
  // una página con un aviso («Guardado») o con una elección a medias es de ese momento: no se guarda
  function limpia(h) { return h && h.indexOf('id="contenido"') > 0 && h.indexOf('class="toasts"') < 0 && h.indexOf('id="api-pick"') < 0; }
  function guarda(url, html) {
    copias.delete(url); copias.set(url, { h: html, t: Date.now() });
    if (copias.size > CABEN) copias.delete(copias.keys().next().value);
  }
  function copia(url) {
    var c = copias.get(url);
    if (c && Date.now() - c.t > VIEJA) { copias.delete(url); c = null; }
    return c;
  }
  // el código de seguridad de los formularios: si la sesión ha cambiado, las copias llevan el de antes y sus botones fallarían
  function mismaSesion(h) {
    var a = document.querySelector('input[name="_csrf"],[data-token]'), b = /name="_csrf" value="([^"]+)"|data-token="([^"]+)"/.exec(h);
    return !a || !b || (a.value || a.dataset.token) === (b[1] || b[2]);
  }
  function tira() { obra++; copias.clear(); pidiendo.forEach(function (p) { p.abort(); }); pidiendo.clear(); }

  // ---------- pedir una página por detrás: el servidor no toca la sesión ni gasta los avisos pendientes (cabecera X-Precarga)
  function pide(url) {
    if (pidiendo.has(url)) return Promise.resolve(null);
    var ac = new AbortController(), n = obra;
    pidiendo.set(url, ac);
    ac.r = fetch(url, { credentials: "same-origin", priority: "low", signal: ac.signal, headers: { "Accept": "text/html", "X-Precarga": "1" } })
      .then(function (r) { ac.c = r.clone(); return r; });
    return ac.r.then(function (r) { return r.ok && !r.redirected ? r.text() : r.redirected ? false : null; })
      .then(function (h) { if (n !== obra || !limpia(h)) return h === false ? false : null; if (vale(dir(url))) guarda(url, h); fotos(url, h); return h; })
      .catch(function () { return null; })
      .then(function (h) { if (pidiendo.get(url) === ac) pidiendo.delete(url); return h; });
  }

  // las portadas del calendario se traen con la copia, de cuatro en cuatro: al pasar a «Mes» ya están
  var vistas = new Map(), cola = [], yendo = 0;
  function fotos(url, h) {
    if (dir(url).pathname !== "/admin/publicaciones") return;
    (h.match(/<img src="\/[^"]+"/g) || []).forEach(function (s) { s = s.slice(10, -1).replace(/&amp;/g, "&"); if (!vistas.has(s)) { vistas.set(s, null); cola.push(s); } });
    while (yendo < 4 && cola.length) trae();
  }
  function trae() {
    var s = cola.shift(), i = new Image(), ya = function () { yendo--; if (cola.length) trae(); };
    yendo++; vistas.set(s, i); i.fetchPriority = "low"; i.onload = i.onerror = ya; i.src = s;
    if (vistas.size > 400) vistas.delete(vistas.keys().next().value);
  }

  // ---------- lo que se descarga al navegar o al pasar el ratón también se queda
  document.addEventListener("turbo:before-fetch-response", function (e) {
    var r = e.detail && e.detail.fetchResponse, t = e.target, n = obra;
    if (!r || !r.succeeded || !r.isHTML || r.redirected || r.statusCode !== 200 || t && /^(FORM|TURBO-FRAME)$/.test(t.tagName)) return;
    var u = dir(r.location.href); if (!vale(u)) return;
    r.responseHTML.then(function (h) { if (n === obra && limpia(h)) guarda(u.href, h); }).catch(function () {});
  });
  // con una copia recién hecha, o si ya se está pidiendo, no hace falta pedirla otra vez al pasar por encima
  document.addEventListener("turbo:before-prefetch", function (e) {
    try { var u = dir(e.target.href).href, c = copia(u); if (c && Date.now() - c.t < 30000 || pidiendo.has(u)) e.preventDefault(); } catch (err) { /* un enlace raro */ }
  });
  // se pulsa justo lo que se está pidiendo por detrás: se aprovecha esa petición, que ya va por delante
  document.addEventListener("turbo:before-fetch-request", function (e) {
    var d = e.detail, t = e.target;
    if (d.fetchRequest || (d.fetchOptions.method || "GET").toUpperCase() !== "GET" || t && /^(FORM|TURBO-FRAME|A)$/.test(t.tagName)) return;
    var url = dir(d.url).href, ac = pidiendo.get(url); if (!ac) return;
    pidiendo.delete(url);                                                                   // ya es de la visita: nadie la corta
    d.fetchRequest = { response: ac.r.then(function () { return ac.c; }) };
  });

  // ---------- al pulsar
  var de = nav.proposeVisit.bind(nav), va = null;
  nav.proposeVisit = function (loc, op) {
    op = op || {};
    var u = dir(loc), otra = u.href !== dir(location.href).href, v = nav.currentVisit;
    var normal = !op.response && ((op.action || "advance") === "advance" || op.action === "replace" && otra);      // «replace»: Mes / Semana / Lista, las flechas y los filtros
    var hace = va && va.u === u.href ? Date.now() - va.t : 1e9;
    if (normal && (hace < 700 || hace < 10000 && v && v.state === "started")) return;       // la segunda pulsación de lo mismo: ya está en camino
    va = { u: u.href, t: Date.now() };
    var c = normal && otra && (esNueva(u) ? nueva(u) : vale(u) && copia(u.href));
    if (c && !mismaSesion(c.h)) { tira(); c = null; }
    if (!c) return de(loc, op);
    de(loc, Object.assign({}, op, { response: { statusCode: 200, responseHTML: c.h, redirected: false } }));
    if (Date.now() - c.t > FRESCA) repasa(u.href, c.h);
  };
  function repasa(url, antes) {
    var salida = Date.now();
    pide(url).then(function (h) {
      if (h === false && dir(location.href).href === url) return Turbo.visit(url, { action: "replace" });      // ahora lleva a otro sitio
      if (!h || h === antes) return;
      (function pon(veces) {
        if (dir(location.href).href !== url || tocado > salida) return;                      // se ha ido o ya está usando la página: no se le mueve nada
        if (nav.currentVisit && nav.currentVisit.state === "started") { if (veces < 20) setTimeout(function () { pon(veces + 1); }, 60); return; }
        var a = document.activeElement;
        if (document.querySelector("dialog[open]") || a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
        raiz.classList.add("cp-fijo");                                                      // sin entradas: solo cambian los datos
        document.addEventListener("turbo:load", function () { setTimeout(function () { raiz.classList.remove("cp-fijo"); }, 350); }, { once: true });
        Turbo.visit(url, { action: "replace", response: { statusCode: 200, responseHTML: h, redirected: false } });
      })(0);
    });
  }
  ["pointerdown", "keydown", "input", "dragenter"].forEach(function (k) { document.addEventListener(k, function (e) { if (e.isTrusted) tocado = Date.now(); }, true); });

  // al salir la página en el acto, el segundo clic de un doble clic caería en la página nueva (abriría lo que hubiera debajo): ese no cuenta
  var salio = 0;
  document.addEventListener("turbo:render", function () { salio = Date.now(); });
  window.addEventListener("click", function (e) { if (e.isTrusted && e.detail > 1 && Date.now() - salio < 500) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);

  // ---------- se ve al momento que ha funcionado
  var pulsado = null, luz = 0;
  document.addEventListener("click", function (e) { pulsado = e.target.closest && e.target.closest("#contenido a[href]"); setTimeout(function () { pulsado = null; }, 0); }, true);
  document.addEventListener("turbo:visit", function () {
    var a = pulsado; clearTimeout(luz);
    if (a) luz = setTimeout(function () { if (a.isConnected && nav.currentVisit && nav.currentVisit.state === "started") a.setAttribute("data-va", ""); }, 70);
  });
  function apaga() { clearTimeout(luz); document.querySelectorAll("[data-va]").forEach(function (a) { a.removeAttribute("data-va"); }); }
  ["turbo:load", "turbo:before-cache", "turbo:fetch-request-error"].forEach(function (k) { document.addEventListener(k, apaga); });
  if (Turbo.config && Turbo.config.drive) Turbo.config.drive.progressBarDelay = 150; else if (Turbo.setProgressBarDelay) Turbo.setProgressBarDelay(150);

  // ---------- cualquier cosa que se guarde deja viejas las copias
  document.addEventListener("turbo:submit-start", function (e) { if (!e.detail.formSubmission || !e.detail.formSubmission.isSafe) tira(); });
  document.addEventListener("turbo:submit-end", function (e) { if (!e.detail.formSubmission || !e.detail.formSubmission.isSafe) { tira(); calienta(1500); } });
  var CALLA = /^\/(avisos|api\/error-navegador|admin\/respuestas\/(leer|\d+\/borrador))/, red = window.fetch;
  window.fetch = function (que, op) {
    var m = (op && op.method || que && que.method || "GET").toUpperCase(), u;
    if (m === "GET" || m === "HEAD") return red.apply(this, arguments);
    try { u = new URL(que && que.url || que, location.href); } catch (err) { u = null; }
    if (!u || u.origin !== location.origin || CALLA.test(u.pathname)) return red.apply(this, arguments);
    tira();
    return red.apply(this, arguments).finally(function () { tira(); calienta(1500); });
  };

  // ---------- en los ratos libres: primero las pestañas de esta página, luego las secciones del menú; de una en una
  var turno = 0;
  function espera(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function lista() {
    var out = [], pon = function (h) { try { var u = dir(h); if (vale(u) && u.href !== dir(location.href).href && out.indexOf(u.href) < 0) out.push(u.href); } catch (err) { /* un enlace raro */ } };
    // Publicaciones: crear una, las otras vistas y las flechas; van las primeras porque es lo que se pulsa
    ['.btn[href*="/publicaciones/nueva"]', ".so-ver a[href]:not(.on)", "[data-pl-ir][href]"].forEach(function (s) { document.querySelectorAll("#contenido " + s).forEach(function (a) { pon(a.href); }); });
    var aqui = document.querySelectorAll("#contenido .pn-th > a[href], #contenido .pn-has-ink a[href], #contenido .pl-nav a[href], #contenido a[href^='/admin/distribucion/']");
    for (var i = 0; i < aqui.length && out.length < 7; i++) pon(aqui[i].href);
    document.querySelectorAll("#adm-side a.adm-link").forEach(function (a) { pon(a.getAttribute("data-cp-href") || a.href); });
    return out;
  }
  function calienta(ms) {
    var con = navigator.connection || {}, yo = ++turno;
    if (con.saveData || /2g/.test(con.effectiveType || "")) return;
    espera(ms).then(async function () {
      var l = yo === turno ? lista() : [];
      for (var i = 0; i < l.length && yo === turno; i++) {
        if (document.hidden) return;
        while (nav.currentVisit && nav.currentVisit.state === "started") await espera(150);      // lo que se ha pulsado va primero
        var c = copia(l[i]);
        if (c && Date.now() - c.t < REPASO) continue;
        await pide(l[i]); await espera(120);
      }
    });
  }
  document.addEventListener("turbo:load", function () {
    if (!/^\/admin(\/|$)/.test(location.pathname)) { turno++; return tira(); }              // al salir del panel (o cerrar la sesión) no queda nada
    calienta(500);
  });
  document.addEventListener("visibilitychange", function () { if (!document.hidden && /^\/admin(\/|$)/.test(location.pathname)) calienta(600); });
})();

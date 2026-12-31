/* «Programar» de los clippers (31 dic): sube el vídeo a trozos, lo enseña y pone las horas en la zona de cada uno. Lo que manda está en
   clipper_posts.py. La política de seguridad no deja «blob:»: el vídeo se ve ya subido, desde la web. */
(function () {
  "use strict";
  function q(s, r) { return r.querySelector(s); }
  function dos(n) { return (n < 10 ? "0" : "") + n; }
  function espera(ms) { return new Promise(function (ok) { setTimeout(ok, ms); }); }
  function azar() { var a = new Uint8Array(16); crypto.getRandomValues(a); return Array.prototype.map.call(a, function (x) { return (x < 16 ? "0" : "") + x.toString(16); }).join(""); }
  function manda(url, d) {
    var b = new FormData(); Object.keys(d).forEach(function (k) { b.append(k, d[k]); });
    return fetch(url, { method: "POST", body: b, headers: { "X-Requested-With": "fetch" } }).then(function (r) { return r.json().then(function (j) { j.status = r.status; return j; }); });
  }
  function error(f, t) { var p = q("[data-pg-err]", f); p.textContent = t || ""; p.hidden = !t; }
  function barra(f, n) { var b = q("[data-pg-bar]", f); b.hidden = n === null; if (n !== null) { b.firstElementChild.style.width = n + "%"; b.setAttribute("aria-valuenow", n); q("[data-pg-dt] b", f).textContent = "Subiendo " + n + " %"; } }

  // ---------- subir ----------
  async function trozos(f, file, turno) {
    var size = +f.dataset.chunk, id = azar(), at = 0, fallos = 0;
    while (at < file.size) {
      if (f._turno !== turno || !f.isConnected) return null;            // ha elegido otro, o se ha ido de la página
      var j = null;
      try { j = await manda(f.dataset.up, { _csrf: q("[name=_csrf]", f).value, id: id, desde: at, total: file.size, nombre: file.name, trozo: file.slice(at, at + size) }); } catch (e) { /* sin conexión: se repite */ }
      if (j && j.ok && j.file) return j.file;
      if (j && j.ok) { at = j.desde; fallos = 0; barra(f, Math.min(99, Math.round(at / file.size * 100))); continue; }
      if (j && j.status === 409 && j.desde !== undefined) { at = j.desde; if (++fallos > 8) throw "No se ha podido subir. Vuelve a elegirlo."; continue; }
      if (j && j.error) throw j.error;
      if (++fallos > 4) throw "Se ha cortado la conexión. Vuelve a elegir el vídeo.";
      await espera(1500 * fallos);
    }
    throw "No se ha podido subir. Vuelve a elegirlo.";
  }
  function pon(f, r) {
    var h = q("[name=video]", f), v = q("[data-pg-ver]", f), largo = +f.dataset.largo || 0;
    h.value = r.id; v.src = r.src; v.hidden = false;
    Array.prototype.forEach.call(f.querySelectorAll("[data-pg-cuenta]"), function (a) { var u = new URL(a.href); u.searchParams.set("video", r.id); a.href = u.pathname + u.search; });
    if (largo && r.seconds > largo + 0.5) { h.value = ""; error(f, "Esta cuenta admite vídeos de hasta " + largo + " segundos. Elige uno más corto."); }
    h.dispatchEvent(new Event("change", { bubbles: true }));
    retrata(f, r);
  }
  function retrata(f, r) {                                              // la primera imagen, para la lista
    var v = document.createElement("video"); v.muted = true; v.playsInline = true; v.preload = "auto";
    v.onloadeddata = function () { v.currentTime = Math.min(0.1, v.duration / 2); };
    v.onseeked = function () {
      try {
        var c = document.createElement("canvas"), k = Math.min(1, 400 / Math.max(v.videoWidth, v.videoHeight)); c.width = Math.round(v.videoWidth * k); c.height = Math.round(v.videoHeight * k);
        c.getContext("2d").drawImage(v, 0, 0, c.width, c.height); manda(r.mini, { _csrf: q("[name=_csrf]", f).value, mini: c.toDataURL("image/jpeg", 0.8) }).catch(function () {});
      } catch (e) { /* se queda el icono */ }
      v.onseeked = null; v.removeAttribute("src"); v.load();
    };
    v.src = r.src;
  }
  async function entra(f, file) {
    if (!file) return;
    error(f, "");
    if (!/^video\/(mp4|quicktime)$/.test(file.type) && !/\.(mp4|mov|m4v)$/i.test(file.name)) return error(f, "Solo valen vídeos MP4 o MOV.");
    if (file.size > +f.dataset.max * 1048576) return error(f, "Pesa más de " + f.dataset.max + " MB. Expórtalo más ligero.");
    var turno = f._turno = (f._turno || 0) + 1, h = q("[name=video]", f), antes = h.value;
    h.value = ""; h.dispatchEvent(new Event("change", { bubbles: true })); barra(f, 0);
    try { var r = await trozos(f, file, turno); if (r) pon(f, r); }
    catch (e) { if (f._turno === turno) { error(f, typeof e === "string" ? e : "No se ha podido subir el vídeo."); h.value = antes; h.dispatchEvent(new Event("change", { bubbles: true })); } }
    if (f._turno === turno) { barra(f, null); q("[data-pg-dt] b", f).textContent = h.value ? "Cambiar el vídeo" : "Elegir vídeo"; }
  }

  // ---------- las horas, en la zona de quien lo mira ----------
  function horas(f) {
    var z = q("[name=tz]", f), d = q("[name=dia]", f), h = q("[name=hora]", f), t = "", at = z.dataset.at;
    try { t = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { /* se queda la de España */ }
    if (!t) return;
    if (at || !d.value) {
      var w = at ? new Date(at) : new Date(Date.now() + 36e5);
      if (!at) w.setMinutes(0, 0, 0);
      d.value = w.getFullYear() + "-" + dos(w.getMonth() + 1) + "-" + dos(w.getDate()); h.value = dos(w.getHours()) + ":" + dos(w.getMinutes()); z.removeAttribute("data-at");
    }
    z.value = t; q("[data-pg-tz]", f).textContent = "En tu hora (" + t.split("/").pop().replace(/_/g, " ") + ")";
  }
  function todo() { Array.prototype.forEach.call(document.querySelectorAll("[data-pg]"), function (f) { if (!f._pg) { f._pg = true; horas(f); } }); }
  if (!window._programar) {
    window._programar = true;
    document.addEventListener("change", function (e) { if (e.target.matches && e.target.matches("[data-pg-file]")) { entra(e.target.closest("[data-pg]"), e.target.files[0]); e.target.value = ""; } });
    document.addEventListener("dragover", function (e) { var z = e.target.closest && e.target.closest("[data-pg]"); if (z) { e.preventDefault(); } });
    document.addEventListener("drop", function (e) { var z = e.target.closest && e.target.closest("[data-pg]"); if (z) { e.preventDefault(); entra(z, e.dataTransfer.files[0]); } });
    document.addEventListener("turbo:load", todo); document.addEventListener("turbo:render", todo);
  }
  todo();
})();

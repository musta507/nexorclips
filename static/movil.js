// «Móviles»: manejar un Android enchufado por USB sin instalar nada (30 dic 2026, Mustapha). Solo Chrome y Edge en un PC.
//   1) El cable: habla con el móvil en su idioma (ADB) por WebUSB.
//   2) La pantalla: copia al móvil el programita de scrcpy 3.3.1 (Apache 2.0, static/movil), que manda el vídeo y obedece los toques; se borra solo al cerrar.
//   3) Los frenos: qué botones piden permiso y cuáles no se pulsan nunca. Se mira el botón, no lo que diga la IA.
//   4) La IA: cada paso se le pregunta a la web (movil_web.py) y lo hace este navegador.
//   5) Lo que se ve, y los móviles que se comparten con el equipo (movil_equipo.py): cada uno tiene su chat guardado, que ven todos.
// Las fotos, y el chat de un móvil sin compartir, viven en esta pestaña: al cerrarla no queda nada.
(function () {
  "use strict";
  if (window.CPMovil) { window.CPMovil.entra(); return; }                       // Turbo vuelve a leer este archivo en cada visita

  const letras = new TextEncoder(), lee8 = (b) => new TextDecoder().decode(b), une = (...bs) => {
    const r = new Uint8Array(bs.reduce((n, b) => n + b.length, 0)); let i = 0;
    for (const b of bs) { r.set(b, i); i += b.length; }
    return r;
  };
  const espera = (ms) => new Promise((r) => setTimeout(r, ms));
  const conTope = (p, ms, que) => { let t; return Promise.race([p, new Promise((_, no) => { t = setTimeout(() => no(new Fallo(que)), ms); })]).finally(() => clearTimeout(t)); };
  class Fallo extends Error {}                                                  // lo que se le puede enseñar tal cual al dueño

  // ================================================================ 1) el cable
  const ORDEN = { CNXN: 0x4e584e43, AUTH: 0x48545541, OPEN: 0x4e45504f, OKAY: 0x59414b4f, CLSE: 0x45534c43, WRTE: 0x45545257 };
  const FILTRO = { classCode: 255, subclassCode: 66, protocolCode: 1 };

  // La llave con la que el móvil reconoce a este navegador (la del aviso «¿Permitir depuración USB?»). Se guarda aquí, nunca en la web.
  const Llave = {
    async saca() {
      let k = null;
      try { k = JSON.parse(localStorage.getItem("cp-movil-llave")); } catch { /* se hace otra */ }
      if (!k || !k.n || !k.d) {
        const par = await crypto.subtle.generateKey({ name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-1" }, true, ["sign", "verify"]);
        const j = await crypto.subtle.exportKey("jwk", par.privateKey);
        k = { n: j.n, d: j.d };
        try { localStorage.setItem("cp-movil-llave", JSON.stringify(k)); } catch { /* sin sitio: volverá a preguntar */ }
      }
      return { n: Llave.num(k.n), d: Llave.num(k.d) };
    },
    num(t) { return BigInt("0x" + [...atob(t.replace(/-/g, "+").replace(/_/g, "/"))].map((c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join("")); },
    bytes(n, largo) { const h = n.toString(16).padStart(largo * 2, "0"); return Uint8Array.from({ length: largo }, (_, i) => parseInt(h.substr(i * 2, 2), 16)); },
    eleva(b, e, m) { let r = 1n; b %= m; while (e) { if (e & 1n) r = r * b % m; b = b * b % m; e >>= 1n; } return r; },
    firma(k, ficha) {                                                           // el móvil manda 20 bytes que hacen de resumen SHA-1: se firman tal cual
      const pre = [0x30, 0x21, 0x30, 0x09, 0x06, 0x05, 0x2b, 0x0e, 0x03, 0x02, 0x1a, 0x05, 0x00, 0x04, 0x14], t = new Uint8Array(256).fill(255);
      t[0] = 0; t[1] = 1; t[256 - 36] = 0; t.set(pre, 256 - 35); t.set(ficha, 256 - 20);
      return Llave.bytes(Llave.eleva(BigInt("0x" + [...t].map((x) => x.toString(16).padStart(2, "0")).join("")), k.d, k.n), 256);
    },
    publica(k) {                                                                // el formato de clave pública de Android
      const b = new Uint8Array(524), v = new DataView(b.buffer), M = 1n << 32n;
      let inv = 1n; for (let i = 0; i < 5; i++) inv = inv * (2n - (k.n % M) * inv % M + M) % M;
      v.setUint32(0, 64, true); v.setUint32(4, Number((M - inv) % M), true);
      b.set(Llave.bytes(k.n, 256).reverse(), 8); b.set(Llave.bytes((1n << 4096n) % k.n, 256).reverse(), 264); v.setUint32(520, 65537, true);
      return letras.encode(btoa(String.fromCharCode(...b)) + " ClipProfit\0");
    },
  };

  // Una conversación dentro del cable: una orden, un archivo que se copia, el vídeo…
  class Hilo {
    constructor(cable, id) { Object.assign(this, { cable, id, otro: 0, cola: [], hay: 0, fin: false, turno: Promise.resolve() }); }
    llega(b) { this.cola.push(b); this.hay += b.length; this.avisa(); }
    avisa() { const r = this.despierta; this.despierta = null; if (r) r(); }
    acaba() { if (this.fin) return; this.fin = true; this.avisa(); if (this.pasa) this.pasa(); this.cable.hilos.delete(this.id); }
    saca(n) {
      const r = new Uint8Array(n); let i = 0;
      while (i < n) { const b = this.cola[0], k = Math.min(b.length, n - i); r.set(b.subarray(0, k), i); i += k; if (k === b.length) this.cola.shift(); else this.cola[0] = b.subarray(k); }
      this.hay -= n; return r;
    }
    async lee(n) {
      while (this.hay < n) { if (this.fin) throw new Fallo("El móvil ha cortado."); await new Promise((r) => { this.despierta = r; }); }
      return this.saca(n);
    }
    async trozo() { while (!this.hay && !this.fin) await new Promise((r) => { this.despierta = r; }); return this.hay ? this.saca(this.hay) : null; }
    manda(b) {                                                                  // de uno en uno: el móvil da paso a cada trozo
      const p = this.turno.then(async () => {
        for (let i = 0; i < b.length; i += this.cable.tope) {
          if (this.fin) throw new Fallo("El móvil ha cortado.");
          const paso = new Promise((r) => { this.pasa = r; });
          await this.cable.manda(ORDEN.WRTE, this.id, this.otro, b.subarray(i, i + this.cable.tope));
          await paso;
        }
      });
      this.turno = p.catch(() => {});
      return p;
    }
    cierra() { if (this.fin) return; const o = this.otro; this.acaba(); return this.cable.manda(ORDEN.CLSE, this.id, o).catch(() => {}); }
  }

  class Cable {
    constructor(usb) { Object.assign(this, { usb, hilos: new Map(), sig: 1, tope: 4096, vivo: false, turno: Promise.resolve() }); }
    get nombre() { return this.usb.productName || "Móvil"; }
    async abre(alPedir) {
      const u = this.usb;
      let sitio = null;
      try {
        if (!u.opened) await u.open();
        for (const c of u.configurations) for (const i of c.interfaces) for (const a of i.alternates)
          if (a.interfaceClass === 255 && a.interfaceSubclass === 66 && a.interfaceProtocol === 1) sitio = sitio || { c, i, a };
        if (!sitio) throw new Fallo("Este móvil no tiene activada la depuración USB.");
        if (!u.configuration || u.configuration.configurationValue !== sitio.c.configurationValue) await u.selectConfiguration(sitio.c.configurationValue);
        await u.claimInterface(sitio.i.interfaceNumber);
        if (sitio.i.alternates.length > 1) await u.selectAlternateInterface(sitio.i.interfaceNumber, sitio.a.alternateSetting);
      } catch (e) {
        this.cerrado = true; await u.close().catch(() => {});
        if (e instanceof Fallo) throw e;
        if (e.name === "NotFoundError") throw new Fallo("Ese móvil ya no está enchufado. Quita el cable y vuelve a ponerlo.");
        throw new Fallo("Otro programa tiene cogido el móvil. Cierra el programa «Móviles» de tu PC (o cualquier otro que maneje el móvil), cierra otras pestañas con esta página, y prueba otra vez.");
      }
      this.sitio = sitio.i.interfaceNumber;
      this.entra = sitio.a.endpoints.find((x) => x.direction === "in"); this.sale = sitio.a.endpoints.find((x) => x.direction === "out");
      const llave = await Llave.saca();
      let firmado = false;
      const listo = new Promise((si, no) => {
        this.alAbrir = (cmd, a0, a1, datos) => {
          if (cmd === ORDEN.CNXN) { this.tope = Math.min(a1, 256 * 1024); this.vivo = true; this.alAbrir = null; si(); }
          else if (cmd === ORDEN.AUTH && a0 === 1) {
            if (!firmado) { firmado = true; this.manda(ORDEN.AUTH, 2, 0, Llave.firma(llave, datos)).catch(no); }
            else { alPedir(); this.pide = true; this.manda(ORDEN.AUTH, 3, 0, Llave.publica(llave)).catch(no); }
          }
        };
        this.alMorirAbriendo = no;
      });
      listo.catch(() => {});
      this.leyendo = this.bucle();
      try {
        await this.manda(ORDEN.CNXN, 0x01000001, 1 << 20, letras.encode("host::\0"));
        const mira = (async () => { for (let i = 0; i < 40 && !this.pide && !this.vivo; i++) await espera(250); if (!this.pide && !this.vivo) throw new Fallo("El móvil no contesta. Quita el cable, vuelve a ponerlo y prueba otra vez."); await listo; })();
        await conTope(mira, 120000, "No has pulsado «Permitir» en el móvil. Prueba otra vez.");
      } catch (e) { await this.cierra(); throw e instanceof Fallo ? e : new Fallo("El móvil no contesta. Quita el cable, vuelve a ponerlo y prueba otra vez."); }
      return this;
    }
    manda(cmd, a0, a1, datos = new Uint8Array(0)) {
      const p = this.turno.then(async () => {
        const c = new DataView(new ArrayBuffer(24)); let suma = 0;
        for (const x of datos) suma = (suma + x) >>> 0;
        [cmd, a0, a1, datos.length, suma, (cmd ^ 0xffffffff) >>> 0].forEach((x, i) => c.setUint32(i * 4, x, true));
        await this.usb.transferOut(this.sale.endpointNumber, c.buffer);
        if (datos.length) {
          await this.usb.transferOut(this.sale.endpointNumber, datos);
          if (datos.length % this.sale.packetSize === 0) await this.usb.transferOut(this.sale.endpointNumber, new Uint8Array(0));   // así sabe que ha acabado
        }
      });
      this.turno = p.catch(() => {});
      return p;
    }
    async bucle() {
      const n = this.entra.endpointNumber;
      try {
        for (;;) {
          const c = await this.usb.transferIn(n, this.entra.packetSize);
          if (c.status === "stall") { await this.usb.clearHalt("in", n); continue; }
          if (!c.data || c.data.byteLength !== 24) continue;                    // restos de una sesión anterior
          const [cmd, a0, a1, largo, , magia] = [0, 1, 2, 3, 4, 5].map((i) => c.data.getUint32(i * 4, true));
          if (magia !== ((cmd ^ 0xffffffff) >>> 0)) continue;
          const partes = []; let falta = largo;
          while (falta > 0) { const r = await this.usb.transferIn(n, falta); if (r.data && r.data.byteLength) { partes.push(new Uint8Array(r.data.buffer, r.data.byteOffset, r.data.byteLength)); falta -= r.data.byteLength; } }
          this.reparte(cmd, a0, a1, partes.length === 1 ? partes[0] : une(...partes));
        }
      } catch { this.muere(); }
    }
    reparte(cmd, a0, a1, datos) {
      if (this.alAbrir) return this.alAbrir(cmd, a0, a1, datos);
      const h = this.hilos.get(a1);
      if (cmd === ORDEN.WRTE) { if (!h) return void this.manda(ORDEN.CLSE, 0, a0).catch(() => {}); h.llega(datos); this.manda(ORDEN.OKAY, h.id, a0).catch(() => {}); }
      else if (cmd === ORDEN.OKAY && h) { if (!h.otro) { h.otro = a0; h.abierto(true); } else if (h.pasa) { const p = h.pasa; h.pasa = null; p(); } }
      else if (cmd === ORDEN.CLSE && h) { if (h.otro) { this.manda(ORDEN.CLSE, h.id, h.otro).catch(() => {}); h.acaba(); } else { h.acaba(); h.abierto(false); } }
    }
    muere() {
      if (this.muerto) return;
      this.muerto = true; this.vivo = false;
      if (this.alMorirAbriendo) this.alMorirAbriendo(new Fallo("El móvil se ha desconectado."));
      for (const h of [...this.hilos.values()]) { h.acaba(); if (h.abierto) h.abierto(false); }
      if (this.alMorir) this.alMorir();
    }
    async hilo(destino) {
      if (!this.vivo) throw new Fallo("El móvil se ha desconectado.");
      const h = new Hilo(this, this.sig++), si = new Promise((r) => { h.abierto = r; });
      this.hilos.set(h.id, h);
      await this.manda(ORDEN.OPEN, h.id, 0, letras.encode(destino + "\0"));
      if (!(await si)) throw new Fallo("El móvil no ha dejado abrir eso.");
      return h;
    }
    async orden(cmd, ms = 15000) {
      const h = await this.hilo("exec:" + cmd), partes = [];
      try { await conTope((async () => { for (let b; (b = await h.trozo());) partes.push(b); })(), ms, "El móvil tarda demasiado en contestar."); } finally { h.cierra(); }
      return lee8(une(...partes));
    }
    async copia(datos, ruta) {
      const h = await this.hilo("sync:"), jefe = (id, n) => { const b = new Uint8Array(8); b.set(letras.encode(id)); new DataView(b.buffer).setUint32(4, n, true); return b; };
      try {
        const r = letras.encode(ruta + ",33188");
        await h.manda(une(jefe("SEND", r.length), r));
        for (let i = 0; i < datos.length; i += 65536) { const t = datos.subarray(i, i + 65536); await h.manda(une(jefe("DATA", t.length), t)); }
        await h.manda(jefe("DONE", Math.floor(Date.now() / 1000)));
        if (lee8((await conTope(h.lee(8), 20000, "El móvil no contesta.")).subarray(0, 4)) !== "OKAY") throw new Fallo("El móvil no ha dejado copiar el programa de la pantalla.");
      } finally { h.cierra(); }
    }
    async cierra() {
      this.alMorir = null; this.muere();
      if (this.cerrado) return; this.cerrado = true;                            // una sola vez: el mismo enchufe puede estar ya abierto por otro
      await this.usb.releaseInterface(this.sitio).catch(() => {});
      await this.usb.close().catch(() => {});
    }
  }

  // ================================================================ 2) la pantalla
  const TECLA = { atras: 4, inicio: 3, recientes: 187, enter: 66, borrar: 67, tab: 61, izquierda: 21, derecha: 22, arriba: 19, abajo: 20 };
  const [ABAJO, ARRIBA, MOVER] = [0, 1, 2];
  function paquete(formato, ...v) {                                             // B 1 byte, H 2, h 2 con signo, I 4, i 4 con signo, Q 8
    const T = { B: 1, H: 2, h: 2, I: 4, i: 4, Q: 8 }, d = new DataView(new ArrayBuffer([...formato].reduce((n, c) => n + T[c], 0))); let p = 0;
    [...formato].forEach((c, i) => { const x = v[i]; if (c === "B") d.setUint8(p, x); else if (c === "H") d.setUint16(p, x); else if (c === "h") d.setInt16(p, x); else if (c === "I") d.setUint32(p, x); else if (c === "i") d.setInt32(p, x); else d.setBigUint64(p, x); p += T[c]; });
    return new Uint8Array(d.buffer);
  }
  const dedo = (n) => (n ? BigInt(n) : 0xfffffffffffffffen);

  function leerSps(b) {                                                         // tamaño y tipo del vídeo; cambia al girar el móvil
    let i = -1;
    for (let k = 0; k + 3 < b.length; k++) if (!b[k] && !b[k + 1] && b[k + 2] === 1 && (b[k + 3] & 31) === 7) { i = k + 4; break; }
    if (i < 0) return null;
    const s = []; for (let k = i; k < b.length; k++) { if (k + 2 < b.length && !b[k] && !b[k + 1] && b[k + 2] === 1) break; if (k >= i + 2 && b[k] === 3 && !b[k - 1] && !b[k - 2]) continue; s.push(b[k]); }
    const [perfil, limites, nivel] = s; let p = 24;
    const u = (n) => { let r = 0; while (n--) { r = r * 2 + ((s[p >> 3] >> (7 - (p & 7))) & 1); p++; } return r; };
    const ue = () => { let c = 0; while (p < s.length * 8 && !u(1)) c++; return 2 ** c - 1 + u(c); }, se = () => { const n = ue(); return n % 2 ? (n + 1) / 2 : -n / 2; };
    ue(); let croma = 1;
    if ([100, 110, 122, 244, 44, 83, 86, 118, 128].includes(perfil)) {
      croma = ue(); if (croma === 3) u(1);
      ue(); ue(); u(1);
      if (u(1)) for (let k = 0; k < (croma !== 3 ? 8 : 12); k++) if (u(1)) { let ult = 8, sig = 8; for (let j = 0; j < (k < 6 ? 16 : 64); j++) { if (sig) sig = (ult + se() + 256) % 256; ult = sig || ult; } }
    }
    ue(); const tipo = ue();
    if (tipo === 0) ue(); else if (tipo === 1) { u(1); se(); se(); for (let k = ue(); k > 0; k--) se(); }
    ue(); u(1);
    let ancho = (ue() + 1) * 16, alto = ue() + 1; const cuadros = u(1);
    alto *= 16 * (2 - cuadros); if (!cuadros) u(1);
    u(1);
    if (u(1)) { const [iz, de, ar, ab] = [ue(), ue(), ue(), ue()]; ancho -= (iz + de) * (croma === 0 || croma === 3 ? 1 : 2); alto -= (ar + ab) * (croma === 1 ? 2 : 1) * (2 - cuadros); }
    return { ancho, alto, codec: "avc1." + [perfil, limites, nivel].map((x) => x.toString(16).padStart(2, "0")).join("") };
  }

  class Directo {
    constructor(cable, motor, alCambiar) {
      Object.assign(this, { cable, motor, alCambiar, ancho: 0, alto: 0, aviso: "", vivo: false, pintados: 0 });
      this.lienzo = document.createElement("canvas"); this.lienzo.width = 9; this.lienzo.height = 19;
      this.pincel = this.lienzo.getContext("2d", { alpha: false });
    }
    async abre() {
      if (!("VideoDecoder" in window)) throw new Fallo("Este navegador no sabe enseñar la pantalla. Usa Chrome o Edge al día.");
      const scid = (crypto.getRandomValues(new Uint32Array(1))[0] >>> 1).toString(16).padStart(8, "0"), ruta = `/data/local/tmp/clipprofit-${scid}.jar`;
      await this.cable.copia(this.motor, ruta);
      const op = { scid, log_level: "info", audio: false, tunnel_forward: true, stay_awake: true, clipboard_autosync: false, max_size: 1280, max_fps: 30, video_bit_rate: 4000000 };
      this.proceso = await this.cable.hilo(`exec:CLASSPATH=${ruta} app_process / com.genymobile.scrcpy.Server 3.3.1 ${Object.entries(op).map((x) => x.join("=")).join(" ")} 2>&1`);
      this.leeAvisos();
      const entra = async () => {
        for (let i = 0; i < 100 && !this.proceso.fin; i++) { try { return await this.cable.hilo("localabstract:scrcpy_" + scid); } catch { await espera(100); } }
        throw new Fallo("El móvil no ha abierto su pantalla" + (this.aviso && this.aviso !== "toques" ? ": " + this.aviso : "."));
      };
      try {
        this.video = await entra(); await conTope(this.video.lee(1), 15000, "El móvil no ha abierto su pantalla.");
        this.control = await entra();
        await conTope(this.video.lee(64), 15000, "El móvil no ha abierto su pantalla.");
        const v = new DataView((await conTope(this.video.lee(12), 15000, "El móvil no ha abierto su pantalla.")).buffer); this.ancho = v.getUint32(4); this.alto = v.getUint32(8);
      } catch (e) { this.cierra(); throw e; }
      this.vivo = true; this.leeVideo(); this.vacia();
      return this;
    }
    async leeAvisos() {
      let t = "";
      for (let b; (b = await this.proceso.trozo());) {
        t = (t + lee8(b)).slice(-4000);
        if (/INJECT_EVENTS|injecting input events requires/i.test(t)) { if (this.aviso !== "toques") { this.aviso = "toques"; this.alCambiar(); } }     // Xiaomi: falta «Depuración USB (ajustes de seguridad)»
        else { const m = t.match(/ERROR: *(.+)/); if (m && !this.aviso) this.aviso = m[1].trim().slice(0, 160); }
      }
    }
    async vacia() { while (await this.control.trozo()); }
    async leeVideo() {
      try {
        for (;;) {
          const c = new DataView((await this.video.lee(12)).buffer), marca = c.getUint32(0), datos = await this.video.lee(c.getUint32(8));
          if (marca & 0x80000000) { this.config = datos; const m = leerSps(datos); if (m) { this.ancho = m.ancho; this.alto = m.alto; this.lector(m.codec); this.alCambiar(); } continue; }
          const clave = !!(marca & 0x40000000), l = this.dec;
          if (!l || l.state !== "configured" || (this.falta && !clave)) continue;
          if (!clave && l.decodeQueueSize > 25) { this.falta = true; this.refresca(); continue; }                         // va lento: salta al siguiente fotograma entero
          this.falta = false;
          l.decode(new EncodedVideoChunk({ type: clave ? "key" : "delta", timestamp: (marca & 0x3fffffff) * 2 ** 32 + c.getUint32(4), data: clave ? une(this.config, datos) : datos }));
        }
      } catch { /* se ha cortado */ }
      if (this.vivo) { this.cierra(); this.alCambiar(); }
    }
    lector(codec) {
      if (this.dec && this.dec.state !== "closed") this.dec.close();
      this.falta = true;
      const l = (this.dec = new VideoDecoder({
        output: (f) => {
          if (this.dec !== l) return f.close();
          if (this.lienzo.width !== f.displayWidth || this.lienzo.height !== f.displayHeight) { this.lienzo.width = f.displayWidth; this.lienzo.height = f.displayHeight; }
          this.pincel.drawImage(f, 0, 0); f.close();
          if (!this.pintados++) this.alCambiar();
        },
        error: () => { if (this.dec === l && this.vivo) { this.lector(codec); this.refresca(); } },
      }));
      l.configure({ codec, optimizeForLatency: true });
    }
    manda(b) { if (!this.vivo) throw new Fallo("El móvil se ha desconectado."); this.control.manda(b).catch(() => {}); }
    refresca() { this.manda(new Uint8Array([17])); }
    // x, y de 0 a 1
    donde(x, y) { const f = (n, t) => Math.round(Math.max(0, Math.min(1, n)) * (t - 1)); return [f(x, this.ancho), f(y, this.alto), this.ancho, this.alto]; }
    toque(a, x, y, n = 0) { this.manda(paquete("BBQiiHHHII", 2, a, dedo(n), ...this.donde(x, y), a === ARRIBA ? 0 : 0xffff, 0, 0)); }
    rueda(x, y, h, v) { const f = (n) => Math.min(0x7fff, Math.trunc(Math.max(-1, Math.min(1, n / 16)) * 0x8000)); this.manda(paquete("BiiHHhhI", 3, ...this.donde(x, y), f(h), f(v), 0)); }
    tecla(c, meta = 0) { this.manda(une(paquete("BBIII", 0, ABAJO, c, 0, meta), paquete("BBIII", 0, ARRIBA, c, 0, meta))); }
    escribe(t) {                                                                // letras normales como del teclado; con emojis, ¿, ¡ o saltos de línea, pegado
      const suelta = /^[áéíóúàèìòùâêîôûäëïöüãõñÁÉÍÓÚÀÈÌÒÙÂÊÎÔÛÄËÏÖÜÃÕÑ]$/.test(t), b = letras.encode(t);
      this.manda(suelta || (t.length < 200 && /^[ -~]+$/.test(t)) ? une(paquete("BI", 1, b.length), b) : une(paquete("BQBI", 9, 0n, 1, b.length), b));
    }
    app(p) { const b = letras.encode(p).subarray(0, 255); this.manda(une(paquete("BB", 16, b.length), b)); }
    cierra() {
      this.vivo = false;
      for (const h of [this.video, this.control, this.proceso]) if (h) h.cierra();
      if (this.dec && this.dec.state !== "closed") this.dec.close();
      this.dec = null;
    }
  }

  // ---------------------------------------------------------------- lo que Android dice que hay en pantalla
  function leerArbol(t) {
    const i = t.indexOf("<hierarchy"), f = t.lastIndexOf("</hierarchy>");
    if (i < 0 || f < 0) return null;
    const doc = new DOMParser().parseFromString(t.slice(i, f + 12), "text/xml");
    if (doc.querySelector("parsererror")) return null;
    const nodos = []; let app = "";
    const suyo = (e) => (e.getAttribute("text") || e.getAttribute("content-desc") || "").replace(/\s+/g, " ").trim();
    const dentro = (e) => [...e.children].flatMap((h) => (h.getAttribute("clickable") === "true" ? [] : [...(suyo(h) ? [suyo(h)] : []), ...dentro(h)]));
    (function pasa(e, tapado) {
      if (e.tagName === "node") {
        const a = (k) => e.getAttribute(k) || "", si = (k) => a(k) === "true"; app = app || a("package");
        const m = a("bounds").match(/^\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]$/), caja = m ? m.slice(1).map(Number) : [0, 0, 0, 0];
        const puls = si("clickable") || si("long-clickable"), texto = suyo(e), campo = a("class").split(".").pop().includes("EditText") || si("password");
        if (caja[2] - caja[0] > 3 && caja[3] - caja[1] > 3 && (puls || campo || (texto && !tapado)))
          nodos.push({ n: nodos.length + 1, texto: texto || (puls ? dentro(e).join(" · ").slice(0, 120) : ""), tipo: campo ? "campo" : si("checkable") ? "interruptor" : puls ? "botón" : "texto",
            id: a("resource-id").split("/").pop(), caja, puls, clave: si("password"), foco: si("focused"), marcado: si("checked"), campo, pista: a("hint") });
        tapado = tapado || puls;
      }
      for (const h of e.children) pasa(h, tapado);
    })(doc.documentElement, false);
    return { nodos, app };
  }

  class Vista {                                                                 // una foto de la pantalla con lo que hay en ella
    constructor(foto, ancho, alto, real, nodos, app, cuando) { Object.assign(this, { foto, ancho, alto, real, nodos, app, cuando }); }
    en(x, y) {                                                                  // lo que se pulsaría ahí: el botón más pequeño que lo contiene
      const px = x * this.real[0], py = y * this.real[1], d = (this.nodos || []).filter((n) => n.caja[0] <= px && px < n.caja[2] && n.caja[1] <= py && py < n.caja[3]), b = d.filter((n) => n.puls || n.campo);
      const area = (n) => (n.caja[2] - n.caja[0]) * (n.caja[3] - n.caja[1]);
      return (b.length ? b : d).sort((p, q) => area(p) - area(q))[0] || null;
    }
    punto(n) { return [(n.caja[0] + n.caja[2]) / 2 / this.real[0], (n.caja[1] + n.caja[3]) / 2 / this.real[1]]; }
    resumen(tope = 70) {
      if (!this.nodos) return "(Android no deja leer los botones de esta pantalla: guíate por la foto y toca con x, y.)";
      let f = this.nodos.filter((n) => n.texto || n.campo || n.puls).map((n) => {
        const [x, y] = this.punto(n);
        return `${n.n}. ${n.tipo} «${n.texto || n.pista || n.id || "sin nombre"}» (${Math.round(x * this.ancho)},${Math.round(y * this.alto)})` + (n.clave ? " · contraseña" : "") + (n.foco && n.campo ? " · escribiendo aquí" : "") + (n.marcado ? " · activado" : "");
      });
      if (f.length > tope) f = f.filter((x) => !x.includes("«sin nombre»"));
      return f.slice(0, tope).join("\n") + (f.length > tope ? `\n… y ${f.length - tope} más` : "") || "(No hay nada escrito en la pantalla.)";
    }
  }

  class Movil {
    constructor(cable, motor) { Object.assign(this, { cable, motor, nombre: cable.nombre, android: "", bateria: null, bloqueado: false, encendido: true, ultimoToque: 0 }); }
    async abre(alCambiar) {
      const d = Object.fromEntries([...(await this.cable.orden("getprop")).matchAll(/\[([^\]]+)\]: \[([^\]]*)\]/g)].map((m) => [m[1], m[2]]));
      const marca = d["ro.product.manufacturer"] || "";
      this.nombre = d["ro.product.marketname"] || d["ro.product.vendor.marketname"] || [marca && marca[0].toUpperCase() + marca.slice(1), d["ro.product.model"]].filter(Boolean).join(" ") || this.nombre;
      this.android = d["ro.build.version.release"] || "";
      const t = await this.cable.orden("wm size"), m = [...t.matchAll(/(\d+)x(\d+)/g)].pop();
      this.medida = m ? [+m[1], +m[2]].sort((a, b) => a - b) : null;
      await this.despierta();
      this.directo = await new Directo(this.cable, this.motor, alCambiar).abre();
      this.apps().catch(() => {});
      return this;
    }
    async mira() {
      const t = await this.cable.orden("dumpsys battery; dumpsys power | grep -E 'mWakefulness=|Display Power'; dumpsys window | grep -E 'mDreamingLockscreen|isKeyguardShowing|mShowingLockscreen'");
      const m = t.match(/^\s*level: (\d+)/m); this.bateria = m ? +m[1] : null;
      this.encendido = t.includes("mWakefulness=Awake") || !t.includes("mWakefulness");
      this.bloqueado = /(mDreamingLockscreen|isKeyguardShowing|mShowingLockscreen)=true/.test(t);
    }
    async despierta() {
      await this.mira();
      if (!this.encendido) { await this.cable.orden("input keyevent 224"); await this.pausa(600); }
      if (this.bloqueado) { await this.cable.orden("wm dismiss-keyguard"); await this.pausa(800); }
      if (!this.encendido || this.bloqueado) await this.mira();
      return this.encendido && !this.bloqueado;
    }
    // con la pestaña tapada el navegador frena los relojes hasta un minuto: entonces cuenta el tiempo el móvil
    pausa(ms) { return document.hidden && this.cable.vivo ? this.cable.orden("sleep " + ms / 1000, ms + 60000) : espera(ms); }
    async arbol() {                                                             // null si Android no puede leerla (pasa con un vídeo en marcha)
      const s = this.movida ? 2.5 : 5, t = await this.cable.orden(`timeout ${s} uiautomator dump /dev/tty 2>&1`, s * 1000 + 4000).catch(() => "");
      const a = leerArbol(t);
      if (a) { this.movida = false; return a; }
      if (!t.trim() || t.includes("idle")) { this.movida = true; return null; }
      const f = "/data/local/tmp/clipprofit-ui.xml";
      return leerArbol(await this.cable.orden(`rm -f ${f}; uiautomator dump ${f} >/dev/null 2>&1; cat ${f}; rm -f ${f}`, 9000).catch(() => ""));
    }
    async foto(ancho, calidad = .72) {
      const c = this.directo.lienzo, e = ancho ? Math.min(1, ancho / c.width) : 1, k = document.createElement("canvas");
      for (let i = 0; !this.directo.pintados && i < 50; i++) await this.pausa(100);
      if (!this.directo.pintados) throw new Fallo("La pantalla del móvil no llega.");
      k.width = Math.round(c.width * e); k.height = Math.round(c.height * e); k.getContext("2d").drawImage(c, 0, 0, k.width, k.height);
      return { datos: k.toDataURL("image/jpeg", calidad), ancho: k.width, alto: k.height };
    }
    async ve() {
      const cuando = Date.now();                                                // antes de leer: si toca mientras tanto, esta foto ya es vieja
      const a = await this.arbol(), f = await this.foto(), giro = f.ancho > f.alto, [c, l] = this.medida || [Math.min(f.ancho, f.alto), Math.max(f.ancho, f.alto)];
      return new Vista(f.datos, f.ancho, f.alto, giro ? [l, c] : [c, l], a && a.nodos, (a && a.app) || (await this.delante()), cuando);
    }
    async delante() { const m = (await this.cable.orden("dumpsys activity activities | grep -E 'ResumedActivity' | head -2", 8000).catch(() => "")).match(/\bu\d+ ([\w.]+)\//); return m ? m[1] : ""; }
    apps() {                                                                    // {paquete: nombre}; la primera vez tarda unos segundos
      if (!this.apps_) {
        this.apps_ = (async () => {
          const ruta = "/data/local/tmp/clipprofit-apps.jar";
          await this.cable.copia(this.motor, ruta);
          const t = await this.cable.orden(`CLASSPATH=${ruta} app_process / com.genymobile.scrcpy.Server 3.3.1 list_apps=true 2>&1; rm -f ${ruta}`, 45000);
          const r = Object.fromEntries([...t.matchAll(/^\s*[*-] (.+?)\s*\n?\s+([a-zA-Z]\w*(?:\.\w+)+)\s*$/gm)].map((m) => [m[2], m[1].trim()]));
          if (!Object.keys(r).length) throw new Fallo("No he podido leer las apps del móvil.");
          return (this.lista = r);
        })();
        this.apps_.catch(() => { this.apps_ = null; });
      }
      return this.apps_;
    }
    llama(p) { return (this.lista && this.lista[p]) || (/launcher|\.home$/.test(p) ? "la pantalla de inicio" : p || "el móvil"); }
    async busca(nombre) {
      const apps = await this.apps(), q = nombre.trim().toLowerCase();
      if (Object.hasOwn(apps, nombre)) return [nombre, apps[nombre]];
      for (const va of [(n) => n === q, (n) => n.startsWith(q), (n) => n.includes(q)]) {
        const hay = q && Object.entries(apps).filter(([, n]) => va(n.toLowerCase())).sort((a, b) => a[1].length - b[1].length);
        if (hay && hay.length) return hay[0];
      }
      return null;
    }
    async toca(x, y, ms = 70) { this.directo.toque(ABAJO, x, y); await this.pausa(ms); this.directo.toque(ARRIBA, x, y); }
    async desliza(x1, y1, x2, y2) {
      const n = document.hidden ? 6 : 20; this.directo.toque(ABAJO, x1, y1);
      for (let i = 1; i <= n; i++) { await this.pausa(document.hidden ? 20 : 16); this.directo.toque(MOVER, x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n); }
      await this.pausa(60); this.directo.toque(ARRIBA, x2, y2);                 // parado al final: la lista no sigue sola
    }
    async cierra() { if (this.directo) this.directo.cierra(); await espera(60); await this.cable.cierra(); }
  }

  // ================================================================ 3) los frenos
  const plano = (t) => (t || "").toLowerCase().normalize("NFD").replace(/\p{Mn}/gu, "").replace(/[^\p{L}\p{N}_\s@']+/gu, " ").replace(/\s+/g, " ").trim();
  const PUBLICAR = new Set(["publicar", "post", "publish", "publicar ahora", "publicar video", "publicar reel", "publicar historia", "compartir", "share", "compartir ahora", "share now", "post now", "postear",
    "subir short", "upload short", "subir video", "upload video", "tu historia", "your story", "programar", "schedule", "tweet", "publicar hilo",
    "mejores amigos", "close friends", "republicar", "repostear", "repost", "anadir a la historia", "anadir a tu historia", "add to story", "add to your story", "retwittear", "retweet"]);
  const SUBE = new Set(["subir", "upload"]);                                    // en YouTube es el botón que publica; en otras solo abre la galería
  const ENVIAR = new Set(["enviar", "send", "enviar mensaje", "send message", "responder", "reply", "comentar", "publicar comentario", "post comment", "reenviar", "forward", "llamar", "call", "videollamada"]);
  const ACEPTAR = new Set(["acepto", "aceptar y continuar", "aceptar condiciones", "aceptar terminos", "i agree", "agree and continue", "agree", "autorizar", "authorize", "aceptar todo", "accept all"]);
  const COMPRAR = /\b(comprar|pagar|(confirmar|finalizar|completar|tramitar) (la |el )?(compra|pago|pedido)|buy|purchase|pay|checkout|realizar pedido|hacer pedido|place order|recargar|donar|enviar regalo|send gift|suscribirme|promocionar|promote|transferir)\b/;
  const BORRAR = /\b(eliminar|borrar|delete|desinstalar|uninstall|vaciar|restablecer|factory reset|remove account|quitar cuenta|cerrar sesion|log out|sign out)\b/;
  const CUENTA = /\b(crear (una |nueva )*cuenta|registrarse|registrarte|registrate|sign up|create (a )?(new )?account|anadir (una )?cuenta|agregar (una )?cuenta|add account|iniciar sesion|log in|login|sign in)\b/;
  const GUSTAR = /^(seguir|follow|follow back|seguir tambien|me gusta|like|dar me gusta|indicar que te gusta|suscribirse|subscribe|unirse|join)\b/;
  const SUELTO = [["publicar", /\b(publicar|publica|publish|compartir|subir el (short|reel|video))\b/], ["enviar", /\b(enviar|envia|send|responder|comentar|llamar)\b/], ["comprar", COMPRAR], ["borrar", BORRAR], ["aceptar", /\b(aceptar (las |los )?(condiciones|terminos)|autorizar)\b/], ["gustar", /\b(me gusta|like|corazon|heart|seguir|follow|suscribir\w*|subscribe)\b/]];
  const DICE = { publicar: "publicar", enviar: "enviar", comprar: "gastar dinero", borrar: "borrar o cerrar algo", aceptar: "aceptar condiciones", final: "hacer algo que no se puede deshacer" };
  const TOPE_GUSTAR = 3;
  function deNombre(t) {
    const p = plano(t);
    if (!p) return "";
    if (CUENTA.test(p) && p.length < 60) return "cuenta";
    if (PUBLICAR.has(p)) return "publicar";
    if (ENVIAR.has(p)) return "enviar";
    if (ACEPTAR.has(p)) return "aceptar";
    if (p.length < 60) { if (COMPRAR.test(p)) return "comprar"; if (BORRAR.test(p)) return "borrar"; if (GUSTAR.test(p)) return "gustar"; }
    return "";
  }
  // Qué va a pasar al pulsar ahí: "", "cuenta" (nunca), "gustar" (con tope) o algo que necesita permiso
  function clase(nodo, que, final, app = "") {
    const nombre = nodo ? nodo.texto : "";
    let c = deNombre(nombre) || deNombre(que);
    if (!c && !nombre) { const p = plano(`${que} ${nodo ? (nodo.id || "").replaceAll("_", " ") : ""}`); c = (SUELTO.find(([, r]) => r.test(p)) || [""])[0]; }   // botón sin nombre: cuenta su código y lo que dice la IA
    if (!c && app.includes("youtube") && SUBE.has(plano(nombre || que))) c = "publicar";
    if (!c && final) c = "final";
    return c;
  }
  // Lo que la orden ya manda se pulsa sin preguntar (30 dic, Mustapha: «quiero que pulse lo que necesite pulsar para hacer la orden»).
  // Se pregunta antes de pagar, y cuando va a enviar, publicar, borrar, autorizar o abrir algo que nadie ha pedido: puede venir de un texto de la pantalla. Igual que frenos.py
  const verbo = (v, ...mas) => new RegExp(`\\b(?<!se )(?:${v})(?:a|e|ar|er|ir|as|es|an|en|ando|iendo|amos|emos)(?:te|se|nos)?(?:lo|la|le|los|las|les)?\\b` + mas.map((x) => "|" + x).join(""));
  const COSA = "(?:comentario|mensaje|publicacion|post|tuit|tweet|historia|story|reel|correo|email|dm|whatsapp)";
  const SACAR = verbo("envi|reenvi|mand|respond|contest|escrib|coment|avis|pregunt|llam|felicit|salud|invit|record|recuerd|confirm|agradec|public|publiqu|republic|sub|cuelg|colg|compart|tuite|poste|reposte|pas|atiend|atend",
    "\\b(?:dile|diles|diselo|decir|decirle|decirles|digas|digale)\\b", "\\bdi (?:a|al|que)\\b", "\\bhabl(?:a|ar|ale) con\\b", "\\b(?:send|reply|answer|publish|share|upload|tell)\\b",
    "\\b(?:pon|poner|ponle|deja|dejar|dejale|haz|hacer|hazle)\\b.*\\b" + COSA, `^(?:un )?${COSA} (?:a|al|para|en|de)\\b`);
  const BORRA = verbo("elimin|borr|quit|desinstal|vaci|limpi|cerr|cierr|restablec|liber", "\\bsal(?:ir)? de\\b", "\\bdelete\\b"), AUTORIZA = verbo("acept|autoriz|autoric|permit|conect|vincul|activ", "\\b(?:da|dar|dale|darle) permiso\\b");
  const REFIERE = /^(?:si|vale|ok|okay|okey|dale|adelante|venga|claro|perfecto|correcto|eso|listo|confirmo|hazlo|sigue|continua)\b|\b(?:lo mismo|igual|tambien|otra vez|de nuevo|repite\w*|ahora (?:a|al|con|en)|y (?:a|al|con) )/;
  const PRECIO = /\d[.,]\d{2} ?(?:€|\$|£|eur|usd)|[€$£] ?\d/i, PAGO = /\b(?:total|importe|tarjeta|pago|google play)\b/, REMATA = /^(?:confirm|acept|finaliz|realiz|complet|hecho|continu|tramit)/;
  function ordenado(c, nombre, orden) {
    if (c === "final" || (c === "aceptar" && !/autoriz|authoriz/.test(plano(nombre)))) return true;
    const r = { publicar: SACAR, enviar: SACAR, borrar: BORRA, aceptar: AUTORIZA }[c];
    return !!r && r.test(plano(orden));
  }
  // Un botón que no dice «pagar» en una pantalla con un precio y un total: también es pagar
  const cobra = (c, nombre, textos) => (c === "final" || ((c === "" || c === "aceptar") && REMATA.test(plano(nombre)))) && textos.some((t) => PRECIO.test(t)) && textos.some((t) => PAGO.test(plano(t)) || COMPRAR.test(plano(t)));
  // La orden entera: si lo que dice ahora se apoya en lo de antes («sí», «lo mismo con Pedro»), cuenta también lo hablado. antes: [[lo que pidió, lo que se le contestó]]
  const orden = (texto, antes) => (antes.length && REFIERE.test(plano(texto)) ? [...antes.slice(-3).map((a) => a[0]), antes[antes.length - 1][1], texto].join("\n") : texto);
  // Las de las redes, las que el dueño ha nombrado y las portadas. Otra puede venir de un texto de la pantalla y llevarse datos en la dirección
  function webConocida(url, dicho) {
    let u; try { u = new URL(url); } catch { return false; }
    const casa = u.hostname.replace(/^(www|m)\./, ""), p = casa.split(".");
    if (["tiktok.com", "instagram.com", "youtube.com", "youtu.be", "facebook.com", "wikipedia.org"].some((d) => casa === d || casa.endsWith("." + d)) || ["google.com", "google.es", "play.google.com", "maps.google.com"].includes(casa)) return true;
    if (new RegExp("(?<![\\w.-])(www\\.|m\\.)?" + casa.replace(/[.\\+*?^$()[\]{}|]/g, "\\$&") + "(?![\\w.-]*\\w)").test(dicho.toLowerCase())) return true;
    if (!(p.length === 2 || (p.length === 3 && ["com", "co", "org", "gob", "edu"].includes(p[1])))) return false;
    return (p[0].length > 3 && ` ${plano(dicho)} `.includes(` ${p[0]} `)) || /^https:\/\/[^/:?#@]+\/?$/.test(url);
  }
  function textoProhibido(t, nodo) {
    if (nodo && nodo.clave) return "Es un campo de contraseña. Las contraseñas y los códigos los escribe el dueño con su mano.";
    for (const m of t.matchAll(/(?:\d[ -]?){13,19}/g)) {
      const s = [...m[0].replace(/\D/g, "")].reverse().reduce((n, c, i) => n + (i % 2 ? (+c * 2 > 9 ? +c * 2 - 9 : +c * 2) : +c), 0);
      if (s % 10 === 0) return "Parece el número de una tarjeta. Eso lo escribe el dueño con su mano.";
    }
    return "";
  }

  // ================================================================ 4) la IA
  const ESPERA_SI = 600000, TOPES = { api: [40, 25], mio: [90, 45] };                                                       // pasos por encargo y fotos por conversación
  class Parado extends Error {}
  class Agente {
    constructor(movil, casa) { Object.assign(this, { movil, casa, estado: "libre", charla: [], nueva: true, fotos: 0, permiso: null, dichos: [], oido: "" }); }
    di(rol, texto) { this.casa.di(rol, texto); }
    paso(t) { this.di("paso", t); }
    sigue() { if (this.parado) throw new Parado(); }
    habla(texto) {
      if (this.estado !== "libre") { this.dichos.push(texto); this.oido += "\n" + texto; this.contesta(false, true); return; }        // a mitad: lo oye en el siguiente paso, y si esperaba un sí es un «todavía no»
      this.turno(texto);
    }
    async turno(texto) {
      Object.assign(this, { estado: "trabajando", parado: false, pasos: 0, gustar: 0, oido: this.casa.orden(texto), vista: null, corta: new AbortController() });
      this.casa.pinta();
      try {
        if (!(await this.movil.despierta())) throw new Fallo("El móvil está bloqueado. Desbloquéalo y vuelve a pedírmelo.");
        const mio = this.casa.mio(); this.topes = TOPES[mio ? "mio" : "api"];
        if (this.chat !== this.casa.chat() || this.fotos > this.topes[1] || (mio && (mio.modelo !== mio.toca() || (mio.de && mio.de !== this)))) this.olvida();                // al compartirlo o dejar de compartirlo, otra cabeza: lo hablado a solas no pasa al chat del equipo, ni al revés
        this.chat = this.casa.chat();
        if (mio && !mio.turno) { if (mio.de !== this) { mio.olvida(); mio.de = this; } }
        const antes = (this.nueva ? `El móvil es un ${this.movil.nombre} con Android ${this.movil.android}.\n` : "") + this.casa.resumen(this.nueva ? 0 : this.sabe); this.sabe = this.casa.ahora();
        const encargo = `${antes}[${new Date().toLocaleString("es-ES", { weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" })}]\n${texto}`;
        this.nueva = false;
        if (mio) for (let t = encargo; t; t = this.dichos.length ? this.oye() : "") await mio.encarga(t, this);
        else this.charla.push({ role: "user", content: encargo });
        for (let otra = !mio; otra;) {
          this.sigue();
          const r = await this.casa.pregunta(this.charla, this.corta.signal);
          this.sigue();
          if (r.fallo) { this.olvida(); throw new Fallo(r.fallo); }
          this.charla.push({ role: "assistant", content: r.content });
          for (const b of r.content) if (b.type === "text" && b.text.trim()) this.di("ia", b.text.trim());
          const manos = r.content.filter((b) => b.type === "tool_use"), hechas = [];
          for (const b of manos) hechas.push(await this.usa(b));
          if (hechas.length) this.charla.push({ role: "user", content: hechas });
          else if (this.dichos.length) this.charla.push({ role: "user", content: this.oye() });
          otra = this.charla[this.charla.length - 1].role === "user";
        }
      } catch (e) {
        if (e instanceof Parado || e.name === "AbortError") this.di("aviso", "Lo has parado.");
        else { if (!(e instanceof Fallo)) console.error(e); this.di("aviso", e instanceof Fallo ? e.message : "Algo ha fallado. Pídemelo otra vez."); }
        this.olvida();                                                          // lo de antes se queda a medias: se empieza otra con lo hablado
      }
      this.permiso = null; this.estado = "libre"; this.dichos = [];
      this.casa.acaba(); this.casa.pinta();
    }
    // Se lo queda el Claude Code de alguien del equipo: las manos llegan de una en una por la web. La orden es el encargo con el que lo abrió
    presta(encargo) { Object.assign(this, { estado: "trabajando", parado: false, pasos: 0, gustar: 0, oido: encargo, vista: null, topes: TOPES.mio, dichos: [], corta: new AbortController() }); this.casa.pinta(); }
    olvida() { this.charla = []; this.nueva = true; this.fotos = 0; this.casa.olvida(); }
    oye() { const t = "Tu dueño te acaba de decir por el chat: " + this.dichos.join("\n") + "\nHazle caso antes de seguir."; this.dichos = []; return t; }
    para() { if (this.estado === "libre") return; this.parado = true; this.contesta(null, true); this.corta.abort(); }
    async usa(b) {
      let r;
      try {
        this.sigue();
        if (++this.pasos > this.topes[0]) r = "Llevas demasiados pasos. Para aquí y cuenta en una frase dónde te has quedado.";
        else {
          const f = Object.hasOwn(MANOS, b.name) && MANOS[b.name];
          r = f ? await f.call(this, b.input && typeof b.input === "object" ? b.input : {}) : "Esa herramienta no existe.";
        }
        this.sigue();
      } catch (e) { if (!(e instanceof Fallo) || !this.movil.cable.vivo) throw e; r = "No ha salido: " + e.message; }
      const [texto, foto] = Array.isArray(r) ? r : [r], c = [{ type: "text", text: texto + (this.dichos.length ? "\n\n" + this.oye() : "") }];
      if (foto) c.push({ type: "image", source: { type: "base64", media_type: "image/jpeg", data: foto.split(",")[1] } });
      return { type: "tool_result", tool_use_id: b.id, content: c };
    }
    async mira(antes = "", ms = 900) {
      for (let q = ms; q > 0; q -= 1000) { await this.movil.pausa(Math.min(q, 1000)); this.sigue(); }
      const v = (this.vista = await this.movil.ve()); this.fotos++; this.casa.foto(v.foto);
      return [(antes ? antes + "\n" : "") + `App: ${this.movil.llama(v.app)} · foto de ${v.ancho}x${v.alto}\n${v.resumen()}`, v.foto];
    }
    async delDueno() {                                                          // si está tocando él, se espera a que acabe y se mira otra vez
      if (!this.vista || this.movil.ultimoToque <= this.vista.cuando) return null;
      while (Date.now() - this.movil.ultimoToque < 3000) { await this.movil.pausa(500); this.sigue(); }
      return this.mira("El dueño ha tocado la pantalla mientras tanto. No he hecho lo que pedías. Así está ahora:", 0);
    }
    async pide(cl, boton, vista) {                                              // true, false o null (nadie contesta)
      const img = await this.movil.foto(320, .8);
      const r = await new Promise((si) => {
        const t = setTimeout(() => si(null), ESPERA_SI);
        this.permiso = { clase: cl, boton, app: this.movil.llama(vista.app), foto: img.datos, si: (x) => { clearTimeout(t); si(x); } };
        this.estado = "te_necesita"; this.casa.pinta(); this.casa.llama(`La IA quiere tu permiso: ${boton}`);
      });
      this.permiso = null; this.estado = "trabajando"; this.casa.pinta(); this.sigue();
      return r;
    }
    contesta(x, callado) {
      const p = this.permiso;
      if (!p) return;
      this.permiso = null;
      if (!callado) this.paso(`Has dicho que ${x ? "sí" : "no"} a ${p.clase === "enlace" ? "abrir " + p.boton : `pulsar «${p.boton}»`}`);
      p.si(x);
    }
  }

  const MANOS = {
    async ver() { this.paso("Mira la pantalla"); return this.mira("", 0); },
    async tocar({ que, final, elemento, x, y, largo }) {
      que = String(que || "");
      if (!this.vista) return this.mira("Primero hay que mirar. Así está la pantalla:", 0);
      const d = await this.delDueno(); if (d) return d;
      const v = this.vista; let nodo, punto;
      if (elemento != null) { nodo = (v.nodos || []).find((n) => n.n === elemento); if (!nodo) return "Ese número no está en la última lista."; punto = v.punto(nodo); }
      else if (Number.isFinite(x) && Number.isFinite(y)) { punto = [x / v.ancho, y / v.alto]; if (punto.some((k) => k < 0 || k > 1)) return "Ese punto está fuera de la pantalla."; nodo = v.en(...punto); }
      else return "Di el número del elemento o x, y.";
      const nombre = ((nodo && nodo.texto) || que).trim().slice(0, 80) || "sin nombre", de = clase(nodo, que, final !== false, v.app), c = cobra(de, nombre, (v.nodos || []).map((n) => n.texto)) ? "comprar" : de;          // si no dice que no es final, se toma como que sí
      if (c === "cuenta") { this.paso(`No toca «${nombre}»: eso lo haces tú`); return "Crear cuentas o entrar en ellas lo hace el dueño con su mano. No lo toques; díselo y termina."; }
      if (c === "gustar") { if (++this.gustar > TOPE_GUSTAR) return "Ya has dado bastantes me gusta o seguir en este encargo. En cantidad no se hace. Díselo y termina."; }
      else if (c && !ordenado(c, nombre, this.oido)) {
        const r = await this.pide(c, nombre, v);
        if (r === null) { this.paso(`No ha pulsado «${nombre}»: nadie contestó`); return "El dueño no ha contestado y no se ha pulsado. Deja la pantalla como está y dile que te lo pida otra vez cuando pueda."; }
        if (!r) return "El dueño ha dicho que no. No lo pulses ni busques otro camino. Pregúntale qué quiere cambiar.";
        const a = await this.movil.ve(); this.sigue();                          // ha pasado un rato: se comprueba que el botón sigue ahí
        if (nodo && nodo.texto) {
          const mismo = (a.nodos || []).find((n) => n.texto === nodo.texto && n.tipo === nodo.tipo);
          if (a.nodos ? !mismo : a.app !== v.app) return this.mira("La pantalla ha cambiado mientras esperabas y ese botón ya no está. No se ha pulsado nada:", 0);
          if (mismo) punto = a.punto(mismo);
        } else if (a.app !== v.app) return this.mira("La pantalla ha cambiado mientras esperabas. No se ha pulsado nada:", 0);
      }
      this.paso(`${largo ? "Mantiene pulsado" : "Toca"} «${nombre}»`);
      await this.movil.toca(...punto, largo ? 900 : 70);
      const r = await this.mira();
      if (this.movil.directo.aviso === "toques") return "El móvil no deja que se le toque desde el PC. Falta activar «Depuración USB (ajustes de seguridad)» en las opciones de desarrollador. Díselo al dueño y termina.";
      return r;
    },
    async deslizar({ hacia, cuanto, elemento }) {
      const d = await this.delDueno(); if (d) return d;
      const k = { poco: .12, mucho: .36 }[cuanto] || .25, m = { abajo: [0, -k], arriba: [0, k], derecha: [-k, 0], izquierda: [k, 0] }[hacia];
      if (!m) return "Di hacia dónde: abajo, arriba, derecha o izquierda.";
      const n = this.vista && (this.vista.nodos || []).find((q) => q.n === elemento), dentro = (z, a, b) => Math.min(Math.max(z, a), b);
      let [x, y] = n ? this.vista.punto(n) : [.5, .5];
      if (m[0]) x = dentro(x, k + .06, .94 - k); else y = dentro(y, k + .1, .9 - k);
      this.paso(`Desliza hacia ${hacia}`);
      await this.movil.desliza(x - m[0], y - m[1], x + m[0], y + m[1]);
      return this.mira();
    },
    async escribir({ texto, vaciar }) {
      if (typeof texto !== "string") return "Falta el texto.";
      const d = await this.delDueno(); if (d) return d;
      const a = await this.movil.arbol(), foco = a && a.nodos.find((n) => n.foco && n.campo);
      if (a && !a.nodos.some((n) => n.foco)) return "No hay ningún campo activo. Toca primero donde quieras escribir.";
      const m = textoProhibido(texto, foco); if (m) { this.paso("No escribe aquí: eso lo haces tú"); return m + " Díselo y termina."; }
      if (vaciar) { this.movil.directo.tecla(29, 0x3000); await this.movil.pausa(150); this.movil.directo.tecla(TECLA.borrar); await this.movil.pausa(150); }
      this.paso(`Escribe «${texto.slice(0, 60)}${texto.length > 60 ? "…" : ""}»`);
      this.movil.directo.escribe(texto.replace(/\n+$/, "").slice(0, 5000));
      return this.mira();
    },
    async tecla({ tecla }) {
      const d = await this.delDueno(); if (d) return d;
      const D = { atras: "Vuelve atrás", inicio: "Va al inicio", recientes: "Abre las apps recientes", enter: "Pulsa Intro", borrar: "Borra una letra" };
      if (!Object.hasOwn(D, tecla)) return "Esa tecla no se puede usar.";
      if (tecla === "enter") {
        const a = await this.movil.arbol();
        if (this.enviaIntro(a && a.nodos.find((n) => n.foco && n.campo)) && !ordenado("enviar", "Intro", this.oido) && !(await this.pide("enviar", "Intro", this.vista || (await this.movil.ve())))) return "No se ha pulsado Intro: puede enviar lo escrito y el dueño no ha dicho que sí.";
      }
      this.paso(D[tecla]); this.movil.directo.tecla(TECLA[tecla]);
      return this.mira();
    },
    async abrir_app({ nombre }) {
      const app = await this.movil.busca(String(nombre || ""));
      if (!app) return "No hay ninguna app que se llame así. Las que hay: " + [...new Set(Object.values(await this.movil.apps()))].sort().slice(0, 120).join(", ");
      this.paso(`Abre ${app[1]}`); this.movil.directo.app(app[0]);
      return this.mira("", 2500);
    },
    async abrir_enlace({ url }) {
      if (!/^https:\/\/[^\s"'<>\\`$]{3,1500}$/.test(url || "")) return "Solo direcciones que empiecen por https://";
      if (!webConocida(url, this.oido) && !(await this.pide("enlace", url.slice(0, 90), this.vista || (await this.movil.ve())))) return "El dueño no ha dicho que sí a abrir esa web. No la abras.";
      this.paso(`Abre ${url.slice(0, 70)}`);
      await this.movil.cable.orden(`am start -a android.intent.action.VIEW -d '${url}'`);
      return this.mira("", 2500);
    },
    async esperar({ segundos }) { const s = Math.max(1, Math.min(30, Math.trunc(+segundos) || 1)); this.paso(`Espera ${s} s`); return this.mira("", s * 1000); },
  };
  Agente.prototype.enviaIntro = (campo) => !/busca|search|url|direccion/.test(campo ? plano(`${campo.id} ${campo.pista} ${campo.texto}`.replaceAll("_", " ")) : "");

  // ================================================================ 5) «Mi Claude»: el programa del PC del dueño que presta su Claude (su plan, sin créditos)
  const PUERTA = "ws://127.0.0.1:8786/claude";
  async function permisoRed() {                                                 // el navegador pregunta antes de dejar que una web hable con un programa del PC
    for (const name of ["loopback-network", "local-network-access"]) try { return (await navigator.permissions.query({ name })).state; } catch { /* este navegador no lo llama así */ }
    return "granted";
  }
  class Puente {
    constructor(cerebro, cambia) { Object.assign(this, { cerebro, cambia, estado: "buscando", ws: null, fuera: false, turno: null, modelo: "", cola: Promise.resolve() }); this.busca(); }
    pon(e) { if (this.estado !== e) { this.estado = e; this.cambia(); } }
    async busca() {                                                             // hasta que el dueño lo abra: cada 3 segundos, y con más calma si tarda
      for (let i = 0; !this.fuera; i++) {
        const p = await permisoRed(); if (this.fuera) return;
        if (p === "denied") this.pon("bloqueado");
        else {
          // si no hay nadie detrás falla al momento y no pregunta; si tarda, es que la pregunta está en la pantalla
          let preguntado = false; const t = setTimeout(() => { if (p === "prompt" && !this.fuera) { preguntado = true; this.pon("pregunta"); } }, 900);
          const ya = await this.llama(); clearTimeout(t);
          if (ya || this.fuera) return;
          const q = await permisoRed(); if (this.fuera) return;
          if (preguntado && q === "prompt") return this.pon("pulsa");                                                             // la ha cerrado: no se le insiste
          this.pon(q === "denied" ? "bloqueado" : "no");
        }
        do await espera(i < 40 ? 3000 : 10000); while (document.hidden && !this.fuera);
      }
    }
    llama() {
      return new Promise((si) => {
        let ws; try { ws = new WebSocket(PUERTA); } catch { return si(false); }
        this.ws = ws;
        ws.onopen = () => ws.send(JSON.stringify({ t: "hola", sistema: this.cerebro.sistema, manos: this.cerebro.manos }));
        ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.t === "listo") { this.pon(m.claude ? "listo" : "falta"); si(true); } else this.oye(m); };
        ws.onclose = () => { const estaba = this.estado === "listo" || this.estado === "falta"; if (this.ws === ws) this.ws = null; this.acaba(new Fallo("«Mi Claude» se ha cerrado en tu PC. Ábrelo otra vez y pídemelo de nuevo.")); si(false); if (estaba && !this.fuera) { this.modelo = ""; this.pon("no"); this.busca(); } };
      });
    }
    toca() { return this.cerebro.modelos[ia.modelo]; }
    encarga(texto, ag) {
      return new Promise((si, no) => {
        if (this.estado !== "listo") return no(new Fallo("Abre «Mi Claude» en tu PC y pídemelo otra vez."));
        if (this.turno) return no(new Fallo("Tu Claude está trabajando con otro móvil. Espera a que acabe."));
        this.turno = { ag, si, no }; this.modelo = this.toca();
        ag.corta.signal.addEventListener("abort", () => this.acaba(new Parado()), { once: true });
        this.ws.send(JSON.stringify({ t: "encargo", texto, modelo: this.modelo }));
      }).finally(() => this.cola);                                              // si se para, que la mano a medias termine de soltarse antes de otro encargo
    }
    acaba(e) {
      const t = this.turno; this.turno = null; if (!t) return;
      if (!e) return t.si();
      t.ag.parado = true; t.ag.contesta(null, true); t.no(e);                   // lo que estuviera haciendo o preguntando se suelta sin pulsar nada
    }
    oye(m) {
      const t = this.turno;
      if (m.t === "olvidado") { if (this.de) this.de.olvida(); return; }
      if (!t) return;
      if (m.t === "texto") t.ag.di("ia", m.texto);
      // las manos, de una en una y en orden
      this.cola = this.cola.then(async () => {
        if (this.turno !== t) return;
        if (m.t === "usa") { const r = await t.ag.usa({ id: m.id, name: m.nombre, input: m.datos }); if (this.turno === t && this.ws) this.ws.send(JSON.stringify({ t: "hecho", id: m.id, content: r.content })); }
        if (m.t === "fin") this.acaba(m.fallo ? new Fallo(m.fallo) : null);
      }).catch((e) => this.acaba(e));
    }
    olvida() { this.modelo = ""; if (this.ws && this.ws.readyState === 1) this.ws.send('{"t":"olvida"}'); }
    cierra() { this.fuera = true; if (this.ws) this.ws.close(); this.acaba(new Parado()); }
  }

  // ================================================================ 6) lo que se ve
  const TRAZO = { atras: "M15 5l-7 7 7 7", inicio: "M12 6a6 6 0 1 0 0 12a6 6 0 0 0 0-12", recientes: "M7 7h10v10H7z", manda: "M12 19V6M6 11l6-6 6 6", para: "M8 8h8v8H8z", mas: "M9 6l6 6-6 6" };
  function icono(n) {
    const N = "http://www.w3.org/2000/svg", s = document.createElementNS(N, "svg"), p = document.createElementNS(N, "path");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); p.setAttribute("d", TRAZO[n]); s.append(p); return s;
  }
  // Todo texto entra como texto, nunca como HTML
  function h(que, a, ...hijos) {
    const [tag, ...cl] = que.split("."), e = document.createElement(tag || "div");
    if (cl.length) e.className = cl.join(" ");
    for (const [k, v] of Object.entries(a || {})) { if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v === true) e.setAttribute(k, ""); else if (v !== false && v != null) e.setAttribute(k, v); }
    e.append(...hijos.flat().filter((x) => x != null && x !== false)); return e;
  }

  // Un móvil enchufado aquí. Puede haber varios a la vez: «yo» es el que se está viendo; los demás siguen trabajando para el equipo
  const azar = () => [...crypto.getRandomValues(new Uint8Array(12))].map((n) => n.toString(16).padStart(2, "0")).join("");
  class Puesto {
    constructor(usb) { Object.assign(this, { usb, clave: usb.serialNumber || usb.productName || "movil", nombre: usb.productName || "Móvil", estado: "abriendo", texto: "Conectando con el móvil…", movil: null, agente: null, charla: [], sesion: azar(), id: 0, tarea: 0, web: false, nota: "", prestado: false, mano: null, cola: Promise.resolve() }); }
  }
  let raiz = null, puestos = [], yo = null, enchufados = [], ia = {}, tecnico = false, aviso = "", falla = "", borrador = "", ojo = false, motor = null, puente = null, C = null, piezas = {}, cerrando = Promise.resolve();
  const depago = () => !!(ia.encendida && ia.clave), lista = () => tecnico && (depago() || !!(puente && puente.estado === "listo"));             // la de pago solo si la enciende: de serie, su Claude
  const suelto = () => !!(tecnico && yo && yo.estado === "puesto" && !yo.id && !equipo.ver);                                                    // su móvil sin compartir: el chat es solo suyo y al desconectar se va de la pantalla
  const casaDe = (p) => ({
    mio() { if (depago()) return null; if (!puente) throw new Fallo("Abre «Mi Claude» en tu PC y pídemelo otra vez."); return puente; },
    olvida() { if (puente && puente.de === p.agente) puente.olvida(); },
    di(rol, texto) {
      if (p.tarea) return equipo.apunta(p, rol, texto);
      const t = p.charla[p.charla.length - 1]; if (p.prestado || !t) return;
      if (rol === "paso") t.pasos.push(texto); else { const k = rol === "ia" ? "dice" : "nota"; t[k] = [t[k], texto].filter(Boolean).join("\n"); }
      copia.apunta(p); if (p === yo) pintaCharla();
    },
    foto(url) { if (!p.tarea && !p.prestado) copia.foto(p, url).catch(() => {}); },
    acaba() { if (p.tarea && p.web) equipo.fin(p); else if (!p.tarea && p.charla.length) { p.charla[p.charla.length - 1].estado = "hecho"; copia.apunta(p); } },
    pinta() { if (p.tarea) equipo.permiso(p); if (p === yo) pintaCharla(); },
    llama(t) { if (document.hidden) { const a = document.title; document.title = "● " + t; document.addEventListener("visibilitychange", () => { document.title = a; }, { once: true }); } },
    hablado() { return (!p.id ? p.charla.slice(0, -1) : equipo.ver !== p.id ? [] : [...equipo.tareas.values()].filter((t) => t.id !== p.tarea).sort((a, b) => a.id - b.id)); },               // los encargos de antes de este
    orden(texto) { return orden(texto, this.hablado().slice(-4).map((t) => [t.texto, t.dice])); },
    chat: () => p.id || 0,
    ahora: () => p.tarea || p.charla.length,
    resumen(desde) {                                                            // el chat entero de este móvil, lo haya pedido quien lo haya pedido y sin nombres: entre todos los Claude parecen uno solo
      const v = []; let n = 0;
      for (const t of this.hablado().reverse()) {
        const x = "Persona: " + t.texto.slice(0, 1500) + (t.dice || t.nota ? "\nTú: " + (t.dice || t.nota.replace(/^Lo ha parado .*/, "Lo ha parado una persona.")).slice(0, 1500) : "");
        if (t.id <= desde || (n += x.length) > 14000) break; v.unshift(x);
      }
      return v.length ? `${desde ? "Mientras, en este chat se ha hablado" : "La conversación de este chat hasta ahora"} (para que te sitúes; ya está hecho, no lo repitas):\n${v.join("\n")}\n\nAhora te dicen:\n` : "";
    },
    async pregunta(mensajes, corta) {
      const b = new Blob([JSON.stringify(mensajes)], { type: "application/json" });
      if (b.size > 7.5e6) return { fallo: "Este encargo se ha hecho muy largo. Pídeme lo que falte en otro mensaje." };
      const f = new FormData(); f.append("_csrf", raiz.dataset.token); f.append("mensajes", b, "m.json");
      const r = await manda(raiz.dataset.iaUrl, f, corta);
      if (r.ia) { ia = r.ia; pintaIA(); }
      return r;
    },
  });
  async function manda(url, cuerpo, signal) {
    let r; try { r = await fetch(url, { method: "POST", body: cuerpo, signal, headers: { "X-Requested-With": "fetch" } }); } catch (e) { if (e.name === "AbortError") throw e; throw new Fallo("No hay conexión con la web. Mira tu internet y prueba otra vez."); }
    if (!r.ok || !(r.headers.get("content-type") || "").includes("json")) throw new Fallo(r.status === 400 ? "La página lleva mucho rato abierta. Recárgala y prueba otra vez." : "La web no contesta. Prueba otra vez en un momento.");
    return r.json();
  }
  async function ajusta(datos) {
    const f = new FormData(); f.append("_csrf", raiz.dataset.token); for (const [k, v] of Object.entries(datos)) f.append(k, v);
    try { ia = await manda(raiz.dataset.url, f); } catch (e) { falla = e.message; }
    if (datos.act === "ia") for (const p of puestos) if (p.agente && !p.prestado) { p.agente.para(); p.agente.olvida(); }                 // cambia de cabeza: se empieza otra conversación con lo hablado
    llamaPuente(); pintaIA(); pintaCharla();
  }

  // ---------------------------------------------------------------- «Mis chats» (movil_web.py)
  // Lo que el técnico habla con un móvil sin compartir se va de la pantalla al desconectar. Aparte queda una copia que solo abre él (30 dic, Mustapha: «que sea
  // imposible que lo vean los demás»). Se cierra aquí, antes de salir: a la web solo llegan sobres. Cerrar no pide nada (llave pública); abrir pide su
  // contraseña, que no sale de esta página, no se guarda en ningún sitio y se olvida al cerrar la ventana
  const cofre = {
    RSA: { name: "RSA-OAEP", hash: "SHA-256" }, pega: (b) => btoa(Array.from(new Uint8Array(b), (x) => String.fromCharCode(x)).join("")), saca: (t) => Uint8Array.from(atob(t), (c) => c.charCodeAt(0)),
    azar: (n) => crypto.getRandomValues(new Uint8Array(n)), publica(t) { return crypto.subtle.importKey("spki", this.saca(t), this.RSA, false, ["encrypt"]); },
    async clave(frase, sal) {                                                   // de la contraseña salen dos cosas: lo que abre la caja (se queda aquí) y la prueba de que se sabe
      const b = await crypto.subtle.importKey("raw", letras.encode(frase.normalize("NFKC")), "PBKDF2", false, ["deriveBits"]);
      const s = new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-512", salt: this.saca(sal), iterations: 600000 }, b, 512));
      return { caja: await crypto.subtle.importKey("raw", s.slice(0, 32), "AES-GCM", false, ["wrapKey", "unwrapKey"]), prueba: this.pega(s.slice(32)) };
    },
    async nueva(frase) {
      const sal = this.pega(this.azar(16)), c = await this.clave(frase, sal), iv = this.azar(12);
      const par = await crypto.subtle.generateKey({ ...this.RSA, modulusLength: 3072, publicExponent: new Uint8Array([1, 0, 1]) }, true, ["encrypt", "decrypt"]);
      const caja = await crypto.subtle.wrapKey("pkcs8", par.privateKey, c.caja, { name: "AES-GCM", iv });
      return { sal, pub: this.pega(await crypto.subtle.exportKey("spki", par.publicKey)), caja: this.pega(une(iv, new Uint8Array(caja))), prueba: c.prueba };
    },
    abre(caja, c) { const b = this.saca(caja); return crypto.subtle.unwrapKey("pkcs8", b.slice(12), c.caja, { name: "AES-GCM", iv: b.slice(0, 12) }, this.RSA, false, ["decrypt"]); },
    async mete(pub, donde, b) {                                                 // «donde» va atado al sobre: uno no se puede hacer pasar por otro
      const k = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, true, ["encrypt"]), iv = this.azar(12);
      const c = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: letras.encode(donde) }, k, b);
      return [new Uint8Array(await crypto.subtle.encrypt(this.RSA, pub, await crypto.subtle.exportKey("raw", k))), une(iv, new Uint8Array(c))];
    },
    async quita(llave, donde, k, b) {
      const aes = await crypto.subtle.importKey("raw", await crypto.subtle.decrypt(this.RSA, llave, k), "AES-GCM", false, ["decrypt"]);
      return new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: b.slice(0, 12), additionalData: letras.encode(donde) }, aes, b.slice(12)));
    },
    async cierra(pub, donde, x) { const [k, c] = await this.mete(pub, donde, letras.encode(JSON.stringify(x))); return "1." + this.pega(k) + "." + this.pega(c); },
    async lee(llave, donde, t) { const [, k, c] = t.split("."); return JSON.parse(lee8(await this.quita(llave, donde, this.saca(k), this.saca(c)))); },
    async cierraFoto(pub, donde, x, img) { return une(letras.encode("CP1"), ...(await this.mete(pub, donde, une(letras.encode(JSON.stringify(x) + "\n"), img)))); },
    async leeFoto(llave, donde, t) {
      const s = this.saca(t), b = await this.quita(llave, donde, s.slice(3, 387), s.slice(387)), i = b.indexOf(10);
      return { ...JSON.parse(lee8(b.slice(0, i))), src: "data:image/webp;base64," + this.pega(b.slice(i + 1)) };
    },
  };
  const CLAVES = /\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA\w{16}|AIza[\w-]{30,}|xox[abpr]-[\w-]{10,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})/g;
  const copia = {
    sucias: new Map(), sin: new Map(), fotos: new Map(), sinFotos: [], va: false, url: "", token: "", pub: null, sal: "", ve: null, RATO: 300000,
    entra(r) {
      this.deja(); this.url = r.dataset.copiaUrl || ""; this.token = r.dataset.token; this.pone(JSON.parse(r.dataset.copia || "{}"));
      const b = document.getElementById("mv-copia"); if (b) b.onclick = () => this.abre(b);
    },
    pone(x) { this.sal = x.sal || ""; this.pub = x.pub ? cofre.publica(x.pub) : null; },
    async apunta(p, t = p.charla[p.charla.length - 1]) {
      if (!this.url || !t) return;
      const k = p.sesion + "." + t.id, rev = (t.rev = (t.rev || 0) + 1);
      if (!this.pub) return void this.sin.set(k, [p, t]);                       // aún no hay contraseña: espera aquí, sin salir de la página
      const l = this.limpio;
      await this.mete(p.sesion, t.id, rev, { movil: l(p.nombre, 80), texto: l(t.texto, 20000), dice: l(t.dice, 40000), pasos: t.pasos.slice(0, 300).map((x) => l(x, 300)), nota: l(t.nota, 400), hecho: t.estado !== "abierto" });
      this.gira();
    },
    limpio: (v, n) => String(v || "").slice(0, n).replace(CLAVES, "[oculto]"),
    // Los pantallazos que la IA mira para moverse, los mismos y en su orden (30 dic, Mustapha: «en vez de grabar, poner la secuencia de pantallazos»).
    // No se le pide nada más al móvil: es la foto que ya se le ha mandado a la IA, más pequeña
    async foto(p, url) {
      const t = p.charla[p.charla.length - 1]; if (!this.url || !t) return;
      const i = (t.fotos = (t.fotos || 0) + 1), x = { paso: this.limpio(t.pasos[t.pasos.length - 1], 300), cuando: new Date().toISOString() };
      const m = await createImageBitmap(new Blob([cofre.saca(url.split(",")[1])], { type: "image/jpeg" })), e = Math.min(1, 540 / Math.min(m.width, m.height)), k = document.createElement("canvas");
      k.width = Math.round(m.width * e); k.height = Math.round(m.height * e); k.getContext("2d").drawImage(m, 0, 0, k.width, k.height); m.close();
      const img = new Uint8Array(await (await new Promise((si) => k.toBlob(si, "image/webp", .6))).arrayBuffer());
      if (this.pub) await this.meteFoto(p.sesion, t.id, i, x, img); else if (this.sinFotos.push([p.sesion, t.id, i, x, img]) > 300) this.sinFotos.shift();
    },
    async meteFoto(chat, n, i, x, img) {
      this.fotos.set(chat + "." + n + "." + i, { chat, n, i, b: await cofre.cierraFoto(await this.pub, chat + "/" + n + "/" + i, x, img) });
      if (this.fotos.size > 400) this.fotos.delete(this.fotos.keys().next().value); this.gira();             // mucho rato sin internet
    },
    async mete(chat, n, rev, x) {
      const k = chat + "." + n, sobre = await cofre.cierra(await this.pub, chat + "/" + n, x), ya = this.sucias.get(k);
      if (!ya || ya.rev < rev) this.sucias.set(k, { chat, n, rev, sobre });
    },
    cuerpo(d) { const f = new FormData(); f.append("_csrf", this.token); f.append("d", new Blob([JSON.stringify(d)], { type: "application/json" }), "d.json"); return f; },
    async lleva() {
      const l = []; let largo = 0;
      for (const v of this.sucias) { largo += v[1].sobre.length; if (l.length && (l.length === 20 || largo > 3e6)) break; l.push(v); }
      if (l.length) { await manda(this.url, this.cuerpo({ lista: l.map(([, v]) => v) })); for (const [k, v] of l) if (this.sucias.get(k) === v) this.sucias.delete(k); }
      const q = [...this.fotos].slice(0, 12); if (!q.length) return;
      const f = this.cuerpo({ fotos: q.map(([, { chat, n, i }]) => ({ chat, n, i })) }); q.forEach(([, v], j) => f.append("f" + j, new Blob([v.b]), "f"));
      await manda(this.url, f); for (const [k] of q) this.fotos.delete(k);
    },
    async gira() {                                                              // junta lo de cada momento; si no hay internet, lo intenta otra vez
      if (this.va) return; this.va = true;
      for (let mal = 0; (this.sucias.size || this.fotos.size) && mal < 9;) { await espera(mal ? Math.min(30000, 1000 * 2 ** mal) : 700); try { await this.lleva(); mal = 0; } catch { mal++; } }
      this.va = false;
    },
    adios() {
      const l = []; let largo = 0; for (const v of [...this.sucias.values()].reverse()) { largo += v.sobre.length; if (largo > 60000) break; l.push(v); }
      if (this.url && l.length) navigator.sendBeacon(this.url, this.cuerpo({ lista: l }));
    },
    pide(d) { return manda(this.url, this.cuerpo({ prueba: this.ve && this.ve.prueba, ...d })); },
    abre(boton) {
      if (this.ve) { if (this.ve.d.open) return; this.deja(); }                    // con la página en segundo plano, el navegador no avisa de que se cerró
      const x = (this.ve = { tit: h("h2"), caja: h("div.mv-cop-c", { tabindex: "-1" }), atras: h("button.mv-cop-a", { type: "button", "aria-label": "Volver a la lista", onclick: () => (x.vis ? x.vis.fuera() : this.lista()) }, icono("atras")) });
      const vive = () => { clearTimeout(x.fin); x.fin = setTimeout(() => { if (this.ve === x) { x.d.close(); this.deja(); } }, this.RATO); };             // si se queda abierta y sin tocar, se cierra sola
      x.d = h("dialog.wd-dialog.pn-dlg.mv-cop", { "aria-label": "Mis chats", onpointerdown: vive, onkeydown: (e) => { vive(); if (x.vis && /^Arrow(Left|Right)$/.test(e.key)) x.vis.va(e.key === "ArrowLeft" ? -1 : 1); }, onwheel: vive, onclose: () => { if (this.ve === x) this.deja(); boton.focus(); } }, h("div.pn-dlg-h", {}, x.atras, x.tit, h("button.pn-dlg-x", { type: "button", "data-close": "", "aria-label": "Cerrar" }, "×")), x.caja);
      raiz.append(x.d); this.puerta(); x.d.showModal(); vive();
    },
    deja() { const x = this.ve; if (!x) return; this.ve = null; clearTimeout(x.fin); x.llave = x.prueba = null; x.caja.replaceChildren(); x.d.remove(); },             // sin la ventana no queda nada abierto en la página
    puerta() {
      const x = this.ve, nueva = !this.pub, no = h("p.mv-cop-no", { role: "alert" }), b = h("button.btn.accent", {}, nueva ? "Crear contraseña" : "Abrir");
      const campo = (t, id) => { const i = h("input", { id, type: "text", autocomplete: "off", autocapitalize: "none", autocorrect: "off", spellcheck: "false", maxlength: "200", required: true, autofocus: id === "mv-k1", "data-1p-ignore": "", "data-lpignore": "true" }); return [h("div.field", {}, h("label", { for: id }, t), i), i]; };
      const [c1, i1] = campo(nueva ? "Contraseña nueva" : "Contraseña", "mv-k1"), [c2, i2] = campo("Repítela", "mv-k2");
      x.tit.textContent = "Mis chats"; x.atras.hidden = true;
      x.caja.replaceChildren(h("form.mv-cop-p", { novalidate: true, "data-chat-form": "", onsubmit: async (e) => {
        e.preventDefault(); if (b.disabled) return;
        const pon = (t) => { b.textContent = t; }, di = (t, i = i1) => { no.textContent = t; b.disabled = false; pon(nueva ? "Crear contraseña" : "Abrir"); i.focus(); i.select(); }, f = i1.value;
        if (nueva && f.length < 10) return di("Pon al menos 10 letras o números.");
        if (nueva && f !== i2.value) return di("No son iguales.", i2);
        if (!f) return di("Escribe tu contraseña.");
        no.textContent = ""; b.disabled = true; pon(nueva ? "Creando…" : "Abriendo…");
        try { const mal = await this.entrar(x, f, nueva); if (mal) return di(mal); } catch (y) { return di(y instanceof Fallo ? y.message : "No se ha podido abrir. Recarga la página y prueba otra vez."); }
        if (this.ve === x) this.lista();
      } }, c1, nueva && c2, nueva && h("p.mv-cop-ojo", {}, "Apúntala: si la olvidas, nadie puede recuperar estos chats."), no, b));
    },
    async entrar(x, frase, nueva) {
      if (nueva) {
        const crea = await cofre.nueva(frase); await manda(this.url, this.cuerpo({ crea }));
        this.pone(crea); if (raiz) raiz.dataset.copia = JSON.stringify({ pub: crea.pub, sal: crea.sal });
        const l = [...this.sin.values()], q = this.sinFotos.splice(0); this.sin.clear(); await Promise.all([...l.map(([p, t]) => this.apunta(p, t)), ...q.map((f) => this.meteFoto(...f))]);
      }
      const c = await cofre.clave(frase, this.sal); let r = await manda(this.url, this.cuerpo({ prueba: c.prueba, caja: true }));
      if (r.espera) return "Demasiados intentos. Espera 15 minutos."; if (r.mal) return "No es esa.";
      x.llave = await cofre.abre(r.caja, c); x.prueba = c.prueba;
      while (r.viejas.length) {                                                 // lo de antes de la contraseña: se mete en sobres
        for (const { chat, n, rev, ...t } of r.viejas) await this.mete(chat, n, rev + 1, t);
        while (this.sucias.size) await this.lleva(); r = await manda(this.url, this.cuerpo({ prueba: c.prueba, caja: true }));
      }
    },
    async pon(tit, atras, trae) {                                               // la ventana enseña la lista o un chat; si mientras se ha pedido otra cosa, no la pisa
      const x = this.ve, v = (x.v = {}); x.vis = null; x.tit.textContent = tit; x.atras.hidden = !atras; x.caja.replaceChildren(h("div.mv-abre", { role: "status", "aria-label": "Cargando" }, h("i.mv-rueda")));
      let n; try { n = await trae(x); } catch { n = [h("p.mv-aviso", { role: "alert" }, "No se ha podido abrir. Mira tu internet y prueba otra vez.")]; }
      if (this.ve !== x || x.v !== v) return false;
      x.caja.replaceChildren(...n); x.caja.scrollTop = 0; return true;
    },
    leidos(l) { const { llave } = this.ve; return Promise.all(l.map(async (c) => ({ ...c, ...(await cofre.lee(llave, c.chat + "/" + c.n, c.sobre).catch(() => ({ movil: "", texto: "Esto no se puede leer.", dice: "", pasos: [], nota: "", hecho: true }))) }))); },
    async filas(r) {
      const l = (await this.leidos(r.chats)).map((c) => h("button.mv-cop-f", { type: "button", onclick: () => this.chat(c) }, h("b", {}, c.texto.slice(0, 200)), h("small", {}, `${c.movil} · ${cuando(c.cuando)}`)));
      if (r.mas) { const b = h("button.mv-ant", { type: "button", onclick: async () => { b.disabled = true; try { b.replaceWith(...(await this.filas(await this.pide({ antes: r.mas })))); } catch { b.disabled = false; } } }, "Ver anteriores"); l.push(b); }
      return l;
    },
    async lista() {
      const ya = await this.pon("Mis chats", false, async () => { await this.lleva().catch(() => {}); const l = await this.filas(await this.pide({})); return l.length ? l : [h("p.mv-cop-0", {}, "Todavía no hay nada guardado.")]; });
      if (ya) this.ve.caja.focus();
    },
    async chat(c) {
      const ya = await this.pon(c.movil, true, async () => {
        const v = { hechas: new Map() }, l = await this.leidos((await this.pide({ chat: c.chat })).hablado);
        return [h("div.agt-log.mv-hilo", {}, h("div.agt-hilo", {}, l.flatMap((t) => [...puesta(v, { ...t, id: t.n, mio: true, estado: "hecho", nota: t.nota || (t.hecho || t.viva ? "" : "Se quedó a medias.") }), ...(t.fotos ? [this.tira(c.chat, t)] : [])])))];
      });
      if (ya) this.ve.atras.focus();
    },
    tira(chat, t) {                                                             // los pantallazos de un encargo: se van trayendo según se baja
      const x = this.ve, v = { l: [], total: t.fotos, desde: 0, va: null }, fin = h("span.mv-cop-s", { "aria-hidden": "true" }), g = h("div.mv-cop-g", { role: "group", "aria-label": "Pantallazos" }, fin);
      v.mas = () => (v.va = v.va || (async () => {
        const r = (await this.pide({ ver: { chat, n: t.n, desde: v.desde } })).fotos; if (!r.length) v.total = v.l.length;
        for (const q of await Promise.all(r.map(async (q) => ({ i: q.i, ...(await cofre.leeFoto(x.llave, chat + "/" + t.n + "/" + q.i, q.sobre)) })))) {
          const k = v.l.push(q) - 1; v.desde = q.i; g.insertBefore(h("button.mv-cop-m", { type: "button", "aria-label": `Pantallazo ${k + 1} de ${v.total}${q.paso ? ": " + q.paso : ""}`, onclick: () => this.visor(v, k) }, h("img", { src: q.src, alt: "" })), fin);
        }
      })().finally(() => { v.va = null; }));
      const sigue = async () => { try { while (v.cerca && this.ve === x && v.l.length < v.total) await v.mas(); } catch { if (this.ve === x && !v.no) { v.no = h("button.mv-ant", { type: "button", onclick: () => { v.no.remove(); v.no = null; sigue(); } }, "Cargar el resto"); g.after(v.no); } } };
      new IntersectionObserver((e) => { v.cerca = e[e.length - 1].isIntersecting; if (v.cerca) sigue(); }, { root: x.caja, rootMargin: "400px" }).observe(fin);
      return g;
    },
    visor(v, k) {                                                               // uno en grande, y a los lados el de antes y el de después
      const x = this.ve, hilo = x.caja.firstChild, y = x.caja.scrollTop, img = h("img", { alt: "" }), pie = h("p", { role: "status" }), boca = document.activeElement;
      const b = (d, t) => h("button.mv-cop-a", { type: "button", "aria-label": t, onclick: () => va(d) }, icono(d < 0 ? "atras" : "mas")), antes = b(-1, "El de antes"), luego = b(1, "El siguiente");
      const pinta = () => { const f = v.l[k]; img.src = f.src; pie.replaceChildren(h("b", {}, `${k + 1} de ${v.total}`), f.paso || "Cómo estaba al empezar"); antes.disabled = !k; luego.disabled = k + 1 >= v.total; };
      const va = async (d) => { const q = k + d; if (q < 0 || q >= v.total) return; if (!v.l[q]) await v.mas().catch(() => {}); if (v.l[q] && x.vis) { k = q; } if (x.vis) pinta(); };
      x.vis = { va, fuera: () => { x.vis = null; n.remove(); hilo.hidden = false; x.caja.scrollTop = y; boca.focus({ preventScroll: true }); } };
      const n = h("div.mv-cop-v", {}, img, h("div.mv-cop-n", {}, antes, pie, luego)); hilo.hidden = true; x.caja.append(n); x.caja.scrollTop = 0; pinta(); luego.focus();
    },
  };

  // ---------------------------------------------------------------- los móviles compartidos (movil_equipo.py)
  // Cada uno escribe en su Claude Code; lo que pide llega aquí como una mano, y la hace el mismo «Agente», con los mismos frenos
  const equipo = {
    tab: "", abierto: false, conector: "no", moviles: [], usos: [], ver: 0, desde: "", tareas: new Map(), mas: false, cuaderno: new Map(), cola: Promise.resolve(), fallos: 0, falla: "", ya: () => {},
    entra(x) { Object.assign(this, { tab: azar(), cuaderno: new Map(), tareas: new Map(), mas: false, ver: x.ver, desde: "", fallos: 0, falla: "" }); this.llega(x); this.gira(); },
    mira(id) { if (this.ver === id) return; Object.assign(this, { ver: id, desde: "", tareas: new Map(), mas: false }); this.ya(); pintaEquipo(); pintaIA(); pintaCharla(); },             // el chat de otro móvil
    nuestros() { return puestos.filter((p) => p.movil).map((p) => ({ k: p.clave, a: p.movil.android, b: p.movil.bateria })); },
    manda(datos) { const va = this.cola.then(() => this.lleva(datos)); this.cola = va.catch(() => {}); return va; },             // de uno en uno: así llega todo en orden
    async lleva(datos) {
      const r = raiz; if (!r) throw new Parado();
      const notas = [...this.cuaderno].map(([t, n]) => ({ t, ...n })); this.cuaderno.clear();
      const f = new FormData(); f.append("_csrf", r.dataset.token);
      f.append("d", new Blob([JSON.stringify({ tab: this.tab, moviles: this.nuestros(), ver: this.ver, desde: this.desde, apunta: notas, ...datos })], { type: "application/json" }), "d.json");
      let x;
      try { x = await manda(r.dataset.equipoUrl, f); } catch (e) { for (const n of notas) { const c = this.hoja(n.t); c.pasos.unshift(...n.pasos); c.dice = [n.dice, c.dice].filter(Boolean).join("\n"); } throw e; }
      if (raiz === r) this.llega(x);
      return x;
    },
    async gira() {
      const r = raiz;
      while (raiz === r) {
        const aqui = puestos.find((p) => p.id && p.movil);
        if (document.hidden && !aqui) await new Promise((si) => document.addEventListener("visibilitychange", si, { once: true }));
        if (raiz !== r) return;
        try { await this.manda({}); this.fallos = 0; } catch { this.fallos++; }
        if (raiz !== r) return;
        if (this.fallos) pintaEquipo();
        const ms = this.fallos > 2 ? 5000 : puestos.some((p) => p.tarea) ? 450 : this.usos.length ? 1200 : aqui ? 2000 : 3000;
        await Promise.race([aqui && aqui.movil ? aqui.movil.pausa(ms).catch(() => espera(ms)) : espera(ms), new Promise((si) => { this.ya = si; })]);
      }
    },
    llega(x) {
      for (const k of ["abierto", "conector", "moviles", "usos"]) this[k] = x[k];
      for (const p of puestos) {
        const id = x.mios[p.clave] || 0; if (p.id !== id) { p.id = id; if (p === yo) { pintaCompartir(); if (id) this.mira(id); } pintaFila(); }
        if (p.tarea && !x.abiertos.includes(p.tarea)) this.corta(p);
        const q = p.agente && p.agente.permiso; if (p.tarea && q && !q.va) this.permiso(p);
      }
      for (const [t, n, si] of x.dichos) { const p = puestos.find((q) => q.tarea === t), q = p && p.agente.permiso; if (q && q.n === n) { q.dicho = true; p.agente.contesta(si, true); } }
      for (const o of x.ordenes) this.obedece(o);
      if (x.ver === this.ver) {                                                 // si no, es la respuesta de cuando se miraba otro
        this.desde = x.desde; if (x.mas !== undefined) this.mas = x.mas;
        for (const t of [...x.chat, ...(x.antes || [])]) { const v = JSON.stringify(t); if (!this.tareas.has(t.id) || this.tareas.get(t.id).v !== v) this.tareas.set(t.id, { ...t, v }); }
      }
      const hay = (id) => this.moviles.some((m) => m.id === id);
      if (!hay(this.ver)) this.mira(0);
      if (!this.ver && !suelto()) this.mira(yo && hay(yo.id) ? yo.id : this.moviles.length ? this.moviles[0].id : 0);
      pintaEquipo(); pintaIA(); pintaCharla();
    },
    // ---- una mano pedida desde el Claude de alguien
    obedece(o) {
      const p = puestos.find((q) => q.id === o.m); if (!p || !p.agente) return;
      const id = o.t + "." + o.n;
      if (p.mano && p.mano.id === id) { if (p.mano.r && !p.mano.va) this.entrega(p.mano); return; }                               // la web la repite hasta que tiene el resultado
      const m = (p.mano = { id, t: o.t, n: o.n, r: null, va: false });
      p.cola = p.cola.then(async () => {
        const ag = p.agente, mal = (texto) => ({ texto, mal: true }), hace = async (name, input) => { const [t, f] = (await ag.usa({ id, name, input })).content; return { texto: t.text, foto: f && f.source.data }; };
        if (p.fuera) return;
        if (o.nombre !== "empezar") m.r = p.tarea === o.t ? await hace(o.nombre, o.datos) : mal("Ese encargo ya no está en marcha.");
        else if (ag.estado !== "libre") m.r = mal("Quien tiene el móvil lo está usando ahora mismo. Prueba en un rato.");
        else {
          p.tarea = o.t; p.prestado = true; ag.presta(String((o.datos || {}).encargo || "")); if (p === yo) pintaCharla();
          m.r = (await p.movil.despierta()) ? await hace("ver", {}) : mal("El móvil está bloqueado. Alguien tiene que desbloquearlo con la mano.");
        }
        await this.entrega(m);
      }).catch((e) => { if (e instanceof Parado || p.fuera) return; if (!(e instanceof Fallo)) console.error(e); m.r = { texto: "No ha salido: " + (e instanceof Fallo ? e.message : "algo ha fallado en la página del móvil."), mal: true }; return this.entrega(m); });
    },
    async entrega(m) { m.va = true; try { await this.manda({ act: "hecho", t: m.t, n: m.n, ...m.r }); m.r = {}; } catch { m.va = false; } },
    corta(p) {                                                                  // ha acabado, o lo ha parado alguien: se suelta sin pulsar nada más
      const ag = p.agente;
      if (p.web) { p.cortada = true; ag.para(); return; }
      p.tarea = 0; p.pedia = null; ag.parado = true; ag.contesta(null, true); ag.corta.abort();
      p.cola = p.cola.then(() => { p.prestado = false; ag.estado = "libre"; if (p === yo) pintaCharla(); });
    },
    hoja(t) { if (!this.cuaderno.has(t)) this.cuaderno.set(t, { pasos: [], dice: "" }); return this.cuaderno.get(t); },
    apunta(p, rol, texto) {                                                     // lo que se va guardando en el chat del móvil
      if (rol === "aviso") { p.nota = texto; return; }
      const c = this.hoja(p.tarea); if (rol === "paso") c.pasos.push(texto); else if (rol === "ia") c.dice = [c.dice, texto].filter(Boolean).join("\n");
      this.ya();
    },
    fin(p) { const t = p.tarea, nota = p.nota; Object.assign(p, { tarea: 0, web: false, nota: "", pedia: null }); if (!p.cortada) this.manda({ act: "fin", t, nota }).catch(() => {}); p.cortada = false; },
    permiso(p) {                                                                // el sí lo da cualquiera del equipo desde esta misma página
      const q = p.agente.permiso, t = p.tarea;
      if (q && !q.va) { q.va = true; p.pedia = q; this.manda({ act: "pide", t, clase: q.clase, boton: q.boton, app: q.app, foto: q.foto.split(",")[1] }).then((r) => { q.n = r.pide_n; }, () => { q.va = false; }); }
      else if (!q && p.pedia) { if (!p.pedia.dicho) this.manda({ act: "retira", t }).catch(() => {}); p.pedia = null; }
    },
    pulsa(datos) { this.falla = ""; return this.manda(datos).catch((e) => { if (raiz) { this.falla = e.message; pintaEquipo(); } return {}; }); },
    adios() { if (!raiz || !puestos.some((p) => p.id)) return; const f = new FormData(); f.append("_csrf", raiz.dataset.token); f.append("d", new Blob([JSON.stringify({ tab: this.tab, moviles: [] })]), "d.json"); navigator.sendBeacon(raiz.dataset.equipoUrl, f); },
  };

  // ---------------------------------------------------------------- conectar
  async function conecta(usb) {
    aviso = "";
    if (!usb) { try { usb = await navigator.usb.requestDevice({ filters: [FILTRO] }); } catch (e) { if (e.name !== "NotFoundError") { aviso = "No se ha podido conectar. Quita el cable, vuelve a ponerlo y prueba otra vez."; pintaTodo(); } return; } }   // ha cerrado la ventana sin elegir
    const ya = puestos.find((p) => p.usb === usb); if (ya) return elige(ya);
    const p = new Puesto(usb), dice = (t) => { if (!p.fuera) { p.texto = t; if (p === yo) pintaIzq(); } };
    puestos.push(p); elige(p);
    try {
      await cerrando;                                                           // si se acaba de soltar, que termine: cerraría también lo nuevo
      motor = motor || fetch(raiz.dataset.motor).then((r) => { if (!r.ok) throw new Fallo("No se ha podido cargar el programa. Prueba otra vez."); return r.arrayBuffer(); }).then((b) => new Uint8Array(b));
      const m = await motor.catch((e) => { motor = null; throw e; });
      if (p.fuera) return;
      const cable = (p.cable = new Cable(usb));
      await cable.abre(() => dice("Mira el móvil: marca «Permitir siempre» y pulsa «Permitir»."));
      if (p.fuera) return void cable.cierra();
      dice("Abriendo la pantalla…");
      const nuevo = new Movil(cable, m); cable.alMorir = () => quita(p, "El móvil se ha desconectado.");
      await nuevo.abre(() => { if (p.movil === nuevo) { if (!nuevo.directo.vivo && nuevo.cable.vivo) return quita(p, "La pantalla del móvil se ha cortado. Conéctalo otra vez."); if (p === yo) pintaMovil(); } }).catch(async (e) => { await nuevo.cierra(); throw e; });
      if (p.fuera) return void nuevo.cierra();
      Object.assign(p, { movil: nuevo, estado: "puesto", nombre: nuevo.nombre }); p.agente = new Agente(nuevo, casaDe(p));
      manos(nuevo); llamaPuente(); pintaTodo(); reloj(p);
      await equipo.manda({}).catch(() => {}); if (tecnico && p === yo && !p.id && !p.fuera) equipo.mira(0);                    // la web dice si ya estaba compartido; si no, su chat privado
    } catch (e) { if (!p.fuera) { if (!(e instanceof Fallo)) console.error(e); quita(p, e instanceof Fallo ? e.message : "No se ha podido conectar. Quita el cable, vuelve a ponerlo y prueba otra vez."); } }
  }
  function elige(p) { yo = p; ojo = false; falla = ""; llamaPuente(); if (p.id || (tecnico && p.estado === "puesto")) equipo.mira(p.id); pintaTodo(); }
  function llamaPuente() {                                                      // con la de pago encendida no hace falta, y así el navegador no pregunta por él
    if (tecnico && puestos.some((p) => p.movil) && !depago()) { if (!puente) { const x = (puente = new Puente(JSON.parse(raiz.dataset.cerebro), () => { if (puente === x) { pintaIA(); pintaCharla(); } })); } }
    else if (puente) { const x = puente; puente = null; x.cierra(); }
  }
  function quita(p, porque = "") {
    if (p.fuera) return;
    p.fuera = true; if (p.agente) p.agente.para();
    puestos = puestos.filter((q) => q !== p); if (yo === p) yo = puestos[0] || null;
    aviso = porque && puestos.length ? `${p.nombre}: ${porque}` : porque; ojo = false; llamaPuente();
    const c = p.movil || p.cable; if (c) cerrando = Promise.all([cerrando, c.cierra().catch(() => {})]);
    if (raiz) { equipo.ya(); mirarEnchufados(); pintaTodo(); }
  }
  async function reloj(p) {                                                     // batería y candado, cada 15 segundos
    while (!p.fuera) { await espera(15000); if (!p.fuera && !document.hidden) { await p.movil.mira().catch(() => {}); if (p === yo) pintaMovil(); } }
  }
  async function mirarEnchufados() {                                            // los que ya se eligieron otra vez y están enchufados
    if (!navigator.usb) return;
    const suyos = await navigator.usb.getDevices().catch(() => []);
    enchufados = suyos.filter((x) => x.configurations.some((c) => c.interfaces.some((i) => i.alternates.some((a) => a.interfaceClass === 255 && a.interfaceSubclass === 66))));
    if (raiz) yo ? pintaFila() : pintaIzq();
  }

  // ---------------------------------------------------------------- tocar y escribir con el ratón y el teclado
  function manos(m) {
    const c = m.directo.lienzo, d = m.directo, dedos = new Map(); let mueve = null;
    const hecho = (f) => { m.ultimoToque = Date.now(); try { f(); } catch { /* se acaba de desconectar */ } };
    const punto = (e) => { const r = c.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]; };
    c.setAttribute("role", "img"); c.setAttribute("aria-label", "Pantalla del móvil");
    const caja = (m.caja = teclado((f) => hecho(() => f(d))));
    c.addEventListener("pointerdown", (e) => {
      if (e.button === 2) return;
      e.preventDefault(); try { c.setPointerCapture(e.pointerId); } catch { /* ya se ha soltado */ } if (e.pointerType === "mouse") caja.focus({ preventScroll: true });
      const n = [...Array(10).keys()].find((k) => ![...dedos.values()].includes(k)); dedos.set(e.pointerId, n);
      hecho(() => d.toque(ABAJO, ...punto(e), n));
    });
    c.addEventListener("pointermove", (e) => {
      if (!dedos.has(e.pointerId)) return;
      if (!mueve) { mueve = new Map(); setTimeout(() => { for (const [k, p] of mueve) if (dedos.has(k)) hecho(() => d.toque(MOVER, ...p, dedos.get(k))); mueve = null; }, 12); }
      mueve.set(e.pointerId, punto(e));
    });
    const arriba = (e) => { if (!dedos.has(e.pointerId)) return; const n = dedos.get(e.pointerId); dedos.delete(e.pointerId); hecho(() => { d.toque(MOVER, ...punto(e), n); d.toque(ARRIBA, ...punto(e), n); }); };
    c.addEventListener("pointerup", arriba); c.addEventListener("pointercancel", arriba);
    c.addEventListener("contextmenu", (e) => { e.preventDefault(); hecho(() => d.tecla(TECLA.atras)); });
    c.addEventListener("wheel", (e) => { e.preventDefault(); const k = e.deltaMode ? 1 : 1 / 100; hecho(() => d.rueda(...punto(e), -e.deltaX * k, -e.deltaY * k)); }, { passive: false });
  }
  // Lo que se escribe cae en una caja invisible: así valen las tildes, el corrector y pegar
  function teclado(hecho) {
    const FIJO = "\u200b\u200b", c = h("textarea.mv-caja", { autocomplete: "off", autocapitalize: "off", autocorrect: "off", spellcheck: "false", "aria-label": "Escribir en el móvil" }); let antes = FIJO;
    const limpia = () => { c.value = antes = FIJO; c.setSelectionRange(2, 2); }, K = { Enter: "enter", Backspace: "borrar", Escape: "atras", ArrowLeft: "izquierda", ArrowRight: "derecha", ArrowUp: "arriba", ArrowDown: "abajo", Home: "inicio" };
    limpia(); c.addEventListener("focus", limpia);
    c.addEventListener("keydown", (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if ((e.ctrlKey || e.metaKey) && !e.getModifierState("AltGraph")) { if (e.key.toLowerCase() !== "v") e.preventDefault(); return; }
      if (K[e.key]) { e.preventDefault(); hecho((d) => d.tecla(TECLA[K[e.key]])); }
    });
    const pasa = () => {
      const va = c.value; let n = 0; while (n < antes.length && n < va.length && antes[n] === va[n]) n++;
      for (let i = n; i < antes.length; i++) hecho((d) => d.tecla(TECLA.borrar));
      const t = va.slice(n).replaceAll("\u200b", ""); antes = va;
      if (t === "\n") hecho((d) => d.tecla(TECLA.enter)); else if (t) hecho((d) => d.escribe(t));
    };
    c.addEventListener("input", (e) => { if (e.isComposing && matchMedia("(hover:hover)").matches) return; pasa(); if (!e.isComposing) limpia(); });     // en el PC se espera a que la tilde esté puesta
    c.addEventListener("compositionend", () => { pasa(); limpia(); });
    return c;
  }

  // ---------------------------------------------------------------- pintar
  const PASOS = [["En el móvil, entra en Ajustes → Información del teléfono", "Toca 7 veces seguidas «Número de compilación» (en Xiaomi, Redmi y POCO, «Versión del SO» o «Versión de MIUI»)."],
    ["Entra en «Opciones de desarrollador»", "Está en Ajustes → Sistema o en Ajustes adicionales. Activa «Depuración USB»."],
    ["Si es Xiaomi, Redmi o POCO", "Activa también «Depuración USB (ajustes de seguridad)». Sin eso se ve la pantalla, pero no se puede tocar."],
    ["Enchúfalo al PC con el cable y pulsa «Conectar móvil»", "Elígelo en la ventana del navegador. En el móvil sale un aviso: marca «Permitir siempre» y pulsa «Permitir»."]];
  function pintaMarco() {                                                       // el chat se pinta una vez y se queda; lo de la izquierda cambia con el móvil
    const p = (piezas = {});
    p.izq = h("section.mv-tel"); p.eq = h("section.v2-card.mv-eq", { "aria-label": "Móviles del equipo" }); p.filas = new Map(); p.tit = h("h2.mv-tit"); p.ia = h("div.mv-ia"); p.pie = h("div.mv-pie");
    C = window.CPCharla.crea(() => p.hilo);                                      // el mismo motor que el chat del agente de Mensajes (social.js)
    p.log = h("div.agt-log.mv-hilo", { role: "log", "aria-live": "polite", tabindex: "0", "aria-label": "Conversación", onclick: () => C.corta() }, p.hilo = h("div.agt-hilo"));      // con prisa: tocar y sale entero
    p.texto = h("textarea", { rows: "1", placeholder: "Escríbele…", "aria-label": "Escríbele a la IA", maxlength: "4000",
      oninput: () => crece(), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && matchMedia("(pointer:fine)").matches) { e.preventDefault(); envia(); } } });      // con teclado, Intro manda; en el móvil, salta de línea
    p.manda = h("button.btn.accent.mv-manda", { type: "button", onmousedown: (e) => e.preventDefault(), onclick: () => (yo.agente.estado !== "libre" && !p.texto.value.trim() ? para() : envia()) });
    p.barra = h("div.agt-in-f", {}, h("div.agt-w.mv-escribe", {}, p.texto, p.modelo = h("div.agt-ai"), p.manda)); p.pegado = true;
    p.log.addEventListener("scroll", () => { p.pegado = C.fondo(p.hilo) - p.log.scrollTop < 90; }, { passive: true });
    new ResizeObserver(() => { if (p.pegado) C.down(); }).observe(p.log);          // si se estaba al final, se sigue al final
    raiz.replaceChildren(p.dos = h("div.mv-dos", {}, p.izq, h("div.mv-der", {}, p.eq, p.chat = h("section.v2-card.mv-chat", {}, p.tit, p.ia, p.log, p.pie))));
  }
  function pintaTodo() { if (!raiz) return; pintaIzq(); pintaEquipo(); pintaIA(); pintaCharla(); }
  function pintaIzq() {
    const p = piezas; if (!raiz || !p.izq) return;
    p.nombre = null; p.dos.classList.toggle("sin", !yo || yo.estado !== "puesto"); p.dos.classList.toggle("nousb", !navigator.usb);
    if (!navigator.usb) return p.izq.replaceChildren(h("div.v2-card.mv-guia", {}, h("h2", {}, "Ábrelo en un PC con Chrome o Edge"), h("p", {}, "Este navegador no puede usar un móvil enchufado por cable.")));
    if (!yo) return p.izq.replaceChildren(h("div.v2-card.mv-guia", {}, aviso && h("p.mv-aviso", { role: "alert" }, aviso), h("h2", {}, "Conecta tu móvil Android"),
      h("ol.mv-pasos", {}, PASOS.map(([a, b]) => h("li", {}, h("span", {}, h("b", {}, a), h("small", {}, b))))),
      h("div.mv-bot", {}, enchufados.length ? enchufados.map((u) => h("button.btn.accent", { type: "button", onclick: () => conecta(u) }, `Conectar ${u.productName || "móvil"}`)) : h("button.btn.accent", { type: "button", onclick: () => conecta() }, "Conectar móvil"),
        !!enchufados.length && h("button.btn.soft", { type: "button", onclick: () => conecta() }, "Elegir otro"))));
    const este = yo; p.fila = h("div.mv-fila", { role: "group", "aria-label": "Móviles conectados aquí" }); pintaFila();
    if (este.estado === "abriendo") return p.izq.replaceChildren(p.fila, h("div.v2-card.mv-guia", { role: "status" }, h("div.mv-abre", {}, h("i.mv-rueda"), h("b", {}, este.texto)), h("button.btn.soft", { type: "button", onclick: () => quita(este) }, "Cancelar")));
    const m = este.movil, d = m.directo, bot = (n, t) => h("button", { type: "button", "aria-label": t, onclick: () => { m.ultimoToque = Date.now(); d.tecla(TECLA[n]); } }, icono(n));
    p.nombre = h("b"); p.dato = h("small"); p.velo = h("div.mv-velo"); p.aviso = h("div"); p.comp = h("div.mv-comp");
    p.izq.replaceChildren(p.fila, h("div.mv-cab", {}, h("span", {}, p.nombre, p.dato), h("button.btn.soft", { type: "button", onclick: () => quita(este) }, "Desconectar")), p.comp, p.aviso,
      h("div.mv-marco", {}, d.lienzo, m.caja, p.velo), h("div.mv-teclas", {}, bot("atras", "Atrás"), bot("inicio", "Inicio"), bot("recientes", "Apps recientes")));
    pintaCompartir(); pintaMovil();
  }
  function pintaFila() {                                                        // un botón por móvil enchufado, y otro para añadir más
    const p = piezas; if (!p.fila || !yo) return;
    const libres = enchufados.filter((u) => !puestos.some((q) => q.usb === u));
    p.fila.replaceChildren(aviso ? h("p.mv-aviso", { role: "alert" }, aviso) : "", ...(puestos.length < 2 ? [] : puestos).map((q) => h("button", { type: "button", "aria-pressed": String(q === yo), onclick: () => elige(q) }, h("i" + (q.id ? ".si" : "")), q.nombre)),
      ...libres.map((u) => h("button.pon", { type: "button", onclick: () => conecta(u) }, `Conectar ${u.productName || "móvil"}`)), h("button.pon", { type: "button", onclick: () => conecta() }, libres.length ? "Otro" : "Conectar otro"));
  }
  function llavin(texto, puesto, alPulsar) { return h("button.mv-sw", { type: "button", role: "switch", "aria-checked": String(puesto), onclick: alPulsar }, h("i"), h("span", {}, texto)); }
  function pintaCompartir() {
    const p = piezas, q = yo; if (!p.comp || !q || q.estado !== "puesto") return;
    const di = async (on) => { ojo = false; const { nombre: n, android: a, bateria: b } = q.movil; await equipo.pulsa({ act: "comparte", on, k: q.clave, n, a, b }); if (raiz) { pintaCompartir(); pintaFila(); } };
    p.comp.replaceChildren(llavin("Compartir con el equipo", !!q.id, () => { if (q.id) di(false); else { ojo = !ojo; pintaCompartir(); } }), ojo && !q.id ? h("div.mv-ojo", {},
      h("p", {}, (tecnico && !equipo.abierto ? "Podrás manejarlo desde tu Claude Code. Cuando abras «Móviles» al equipo, ellos también." : "El equipo podrá verlo y manejarlo desde su Claude Code.") + " Se ve todo lo que salga en la pantalla: mensajes, fotos y cuentas. Solo funciona con el móvil conectado y esta página abierta."),
      h("div", {}, h("button.btn.accent", { type: "button", onclick: () => di(true) }, "Compartir"), h("button.btn.soft", { type: "button", onclick: () => { ojo = false; pintaCompartir(); } }, "Cancelar"))) : "");
  }
  function crece() { const t = piezas.texto; borrador = t.value; if (!CSS.supports("field-sizing", "content")) { t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; } botonManda(); }
  function botonManda() {
    const p = piezas, parar = yo && yo.agente && yo.agente.estado !== "libre" && !p.texto.value.trim(), k = parar ? "para" : "manda";
    if (p.va) return;                                                           // la flecha está saliendo: lo que toque entra detrás
    p.manda.disabled = !parar && !p.texto.value.trim();
    if (p.manda.dataset.k !== k) { p.manda.dataset.k = k; p.manda.setAttribute("aria-label", parar ? "Parar" : "Enviar"); p.manda.replaceChildren(icono(k)); }
  }
  async function envia() {
    const t = piezas.texto.value.trim(), p = yo; if (!t || !p || !p.agente || p.prestado) return;
    const x = piezas.texto, z = piezas, v = z.vez, sigue = p.agente.estado !== "libre"; C.corta(); falla = "";
    if (!window.CPCharla.quieto()) { z.va = true; z.manda.classList.remove("agt-va"); void z.manda.offsetWidth; z.manda.classList.add("agt-va"); setTimeout(() => { z.va = false; if (z === piezas) botonManda(); }, 190); }
    x.value = ""; crece();
    if (!p.id) {
      if (sigue) p.charla[p.charla.length - 1].texto += "\n" + t; else p.charla.push({ id: p.charla.length + 1, mio: true, texto: t, pasos: [], dice: "", nota: "", estado: "abierto" });
      copia.apunta(p); pintaCharla(); return p.agente.habla(t);
    }
    if (p.tarea) { const e = equipo.tareas.get(p.tarea); if (e) { e.texto += "\n" + t; pintaCharla(); } equipo.pulsa({ act: "anade", t: p.tarea, texto: t }); return p.agente.habla(t); }
    const b = (v.prov = { texto: t, dice: "", desde: Date.now() }), l = pedido({ mio: true, cuando: Date.now() }, t, true);                    // se ve al momento; cuando la web lo guarda, es el mismo
    C.mover(() => { sinIdeas(v); z.hilo.append(...l); }, true);
    const r = await equipo.pulsa({ act: "encargo", k: p.clave, texto: t });
    if (!raiz || p.fuera) return;
    if (!r.t) { falla = r.fallo || "No ha salido. Prueba otra vez."; if (v.prov === b) v.prov = null; if (z.vez === v) C.mover(() => l.forEach((n) => n.remove())); if (!x.value) { x.value = t; crece(); } return pintaPie(); }
    Object.assign(p, { tarea: r.t, web: true, nota: "" }); p.agente.habla(t);
  }
  function para() { const p = yo; if (p.tarea) equipo.pulsa({ act: "para", t: p.tarea }); p.agente.para(); }
  function pintaMovil() {
    const p = piezas, m = yo && yo.movil; if (!m || !p.nombre) return;
    p.dos.style.setProperty("--r", (m.directo.ancho / m.directo.alto || .46).toFixed(3));
    p.nombre.textContent = m.nombre; p.dato.textContent = [m.android && "Android " + m.android, m.bateria != null && m.bateria + " %"].filter(Boolean).join(" · ");
    p.velo.hidden = !!m.directo.pintados; p.velo.textContent = "Abriendo la pantalla…";
    const t = m.directo.aviso === "toques" ? "Se ve, pero no se puede tocar. Activa «Depuración USB (ajustes de seguridad)» en las Opciones de desarrollador y conéctalo otra vez." : m.bloqueado ? "El móvil está bloqueado. Pon tu PIN en el móvil o aquí, en la pantalla." : "";
    if (p.aviso.textContent !== t) p.aviso.replaceChildren(...(t ? [h("p.mv-aviso", { role: "status" }, t)] : []));
  }
  const FALTA = {
    buscando: ["Buscando tu Claude…", "Un momento."],
    no: ["Abre «Mi Claude» en tu PC", "Así el chat usa tu plan de Claude y no gasta créditos. En cuanto lo abras, se conecta solo."],
    pregunta: ["Pulsa «Permitir» en el navegador", "Pregunta si esta página puede hablar con un programa de tu PC: es tu Claude."],
    pulsa: ["Falta tu permiso", "Pulsa el botón y, cuando el navegador pregunte, elige «Permitir»."],
    bloqueado: ["El navegador no deja hablar con tu Claude", "Pulsa el icono que hay a la izquierda de la dirección de la web y permite el acceso a la red local o a las apps del dispositivo. Luego recarga la página."],
    falta: ["No encuentro Claude en este PC", "Instala Claude Code, entra con tu cuenta y abre otra vez «Mi Claude»."],
  };
  const CONECTOR = {
    si: ["Escríbele desde tu Claude Code", "Dile qué quieres que haga y en qué móvil. Se guarda aquí y lo ve todo el equipo."],
    mira: ["Tu Claude todavía no puede manejar móviles", "Dale permiso y después cierra y abre tu Claude Code."],
    no: ["Conecta tu Claude Code", "Solo la primera vez. Después le escribes a él, y todo se guarda aquí."],
  };
  const dinero = (n) => (n > 0 && n < .01 ? "menos de 0,01" : n.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })) + " $";
  function pintaIA() {
    const p = piezas; if (!p.ia) return;
    const abre = document.getElementById("mv-abrir");
    if (abre && tecnico && abre.dataset.v !== String(equipo.abierto)) { abre.dataset.v = equipo.abierto; abre.replaceChildren(llavin("Abierto al equipo", equipo.abierto, () => { if (equipo.abierto || confirm("Verán «Móviles» los administradores y quien lo tenga marcado en Equipo. ¿Abrirlo?")) equipo.pulsa({ act: "abrir", on: !equipo.abierto }).then(() => { if (raiz) { pintaIA(); pintaCompartir(); } }); })); }
    const m = equipo.moviles.find((x) => x.id === equipo.ver), aqui = suelto() || (m && yo && yo.id === m.id);
    p.chat.hidden = tecnico && !m && !suelto(); p.tit.hidden = !m; const t = m ? `Chat de ${m.n}` : ""; if (p.tit.textContent !== t) p.tit.textContent = t;
    pintaPie();
    if (aqui && lista()) { const v = JSON.stringify([ia.modelos, ia.modelo]); if (p.vMod !== v) { p.vMod = v; p.modelo.replaceChildren(selModelo()); if (window.desplegables) window.desplegables(); } }      // con el desplegable de la web, como el del agente
    if (!aqui || !depago()) { p.vIa = ""; return p.ia.replaceChildren(); }
    const v = JSON.stringify(ia); if (p.vIa === v && p.ia.firstChild) return; p.vIa = v;
    if (document.activeElement && p.ia.contains(document.activeElement) && document.activeElement.tagName === "INPUT") { p.vIa = ""; return; }            // está escribiendo el tope
    p.ia.replaceChildren(h("span.mv-gasto", {}, `Hoy ${dinero(ia.hoy)} de `, selTope(), " $"), h("button.mv-apaga", { type: "button", onclick: () => ajusta({ act: "ia", on: "" }) }, "Apagar"));
  }
  const selModelo = () => h("select", { "aria-label": "Modelo de la IA", "data-ico": "ia", "data-no-chips": "", onchange: async (e) => { const k = e.target.value; await ajusta({ act: "modelo", modelo: k }); const m = (ia.modelos || []).find((x) => x.k === ia.modelo); if (raiz && m && window.toast) ia.modelo === k ? window.toast(`Ahora usa ${m.n}.`, "ok") : window.toast("No se ha podido cambiar. Prueba otra vez.", "error"); if (raiz && ia.modelo !== k) { piezas.vMod = ""; pintaIA(); } } },
    (ia.modelos || []).map((m) => h("option", { value: m.k, "data-sub": m.q, selected: m.k === ia.modelo }, m.n)));
  const selTope = () => h("input", { type: "text", inputmode: "decimal", value: String(ia.tope).replace(".", ","), "aria-label": "Tope de gasto al día, en dólares", onchange: (e) => { e.target.blur(); ajusta({ act: "tope", tope: e.target.value }); } });
  function pintaPie() {                                                         // abajo del chat: donde se escribe, o lo que falta para poder escribir
    const p = piezas; if (!p.pie || p.chat.hidden) return;
    const aqui = suelto() || (yo && yo.id && yo.id === equipo.ver);
    const que = aqui && lista() ? (yo.prestado ? "ajeno" : "barra") : suelto() ? "claude-" + (puente ? puente.estado : "no") : "conector-" + equipo.conector + (equipo.moviles.length ? "" : "-0"), v = que + falla + (que.startsWith("claude") ? JSON.stringify(ia) : "");
    if (p.quePie === v) return;                                                 // sin cambios no se toca: no se pierde lo que se está escribiendo
    p.quePie = v;
    const malo = falla && h("p.mv-aviso", { role: "alert" }, falla);
    if (que === "barra") { const foco = document.activeElement === p.texto; p.texto.value = borrador; p.pie.replaceChildren(...[malo, p.barra].filter(Boolean)); if (foco) p.texto.focus(); return botonManda(); }
    if (que === "ajeno") return p.pie.replaceChildren(...[malo, h("p.mv-ajeno", {}, "Lo está usando un Claude Code del equipo. Cuando acabe podrás escribir.")].filter(Boolean));
    if (que.startsWith("conector")) {
      const [t, x] = equipo.conector === "si" && !equipo.moviles.length ? ["Todavía no hay ningún móvil compartido", "Conecta uno aquí y pulsa «Compartir con el equipo»."] : CONECTOR[equipo.conector];
      return p.pie.replaceChildren(h("div.mv-off.mv-corto", {}, malo || "", h("div", {}, h("b", {}, t), h("p", {}, x)),
        equipo.conector === "mira" && h("button.btn.accent", { type: "button", onclick: () => equipo.pulsa({ act: "permite" }) }, "Dar permiso"),
        equipo.conector === "no" && h("a.btn.accent", { href: raiz.dataset.claudeUrl }, "Conectar")));
    }
    const [t, x] = FALTA[puente ? puente.estado : "no"] || FALTA.no, abierto = p.pie.querySelector("details[open]");
    p.pie.replaceChildren(h("div.mv-off", {}, malo || "", h("div", { role: "status" }, h("b", {}, t), h("p", {}, x)),
      puente && puente.estado === "pulsa" && h("button.btn.accent", { type: "button", onclick: () => puente && puente.busca() }, "Conectar mi Claude"),
      ia.clave && h("details", { open: !!abierto }, h("summary", {}, "O usar la IA de pago"), h("div", {},
        h("p", {}, "Cada encargo gasta créditos: unos céntimos, según lo largo que sea. Al llegar al tope del día, se para sola."),
        h("label", {}, h("span", {}, "Modelo"), selModelo()), h("label", {}, h("span", {}, "Tope al día"), h("span.mv-din", {}, selTope(), "$")),
        h("button.btn.soft", { type: "button", onclick: (e) => { e.currentTarget.disabled = true; ajusta({ act: "ia", on: "1" }); } }, "Encender la IA de pago")))));
  }
  function tarjeta(q, foto, di, de) {
    return h("div.mv-pide", { role: "alertdialog", "aria-label": "La IA pide permiso" }, h("img", { src: foto, alt: "Cómo está la pantalla" }), h("div", {},
      h("p", {}, q.clase === "enlace" ? `La IA quiere abrir ${q.boton}` : `La IA quiere pulsar «${q.boton}» en ${q.app}. Es para ${DICE[q.clase] || DICE.final}.`), de && h("small", {}, de),
      h("div", {}, h("button.btn.accent", { type: "button", onclick: () => di(true) }, q.clase === "enlace" ? "Sí, ábrela" : "Sí, púlsalo"), h("button.btn.soft", { type: "button", onclick: () => di(false) }, "No"))));
  }
  const cuando = (z) => { const d = new Date(z), hora = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }); return d.toDateString() === new Date().toDateString() ? hora : d.toLocaleDateString("es-ES", { day: "numeric", month: "short" }) + ", " + hora; };
  const permisoDe = (t, de) => { const c = tarjeta(t.pide, `${raiz.dataset.fotoUrl.replace(/0$/, t.id)}?n=${t.pide.n}`, (si) => { for (const b of c.querySelectorAll("button")) b.disabled = true; equipo.pulsa({ act: "contesta", t: t.id, n: t.pide.n, si }); }, de); c.querySelector("img").addEventListener("load", () => { if (piezas.hilo && piezas.hilo.contains(c) && piezas.pegado) C.down(); }); return c; };
  // Los móviles compartidos: quién los tiene, quién los usa y «Parar». Al pulsar uno se ve su chat
  function pintaEquipo() {
    const p = piezas, e = equipo; if (!p.eq) return;
    const malo = e.falla || (e.fallos > 2 ? "No hay conexión con la web. Mira tu internet." : "");
    p.eq.hidden = !e.moviles.length && !malo; p.dos.classList.toggle("hay", !!e.moviles.length);
    for (const id of [...p.filas.keys()]) if (!e.moviles.some((m) => m.id === id)) p.filas.delete(id);
    for (const m of e.moviles) {                                                // cada fila se guarda y solo cambia lo que cambia: un botón no se mueve mientras se pulsa
      const u = e.usos.find((x) => x.m === m.id), que = !m.vivo ? "no" : u ? "usa" : "si", pide = u && u.pide && e.ver !== m.id ? `${u.id}.${u.pide.n}` : "";                              // el permiso del que se está mirando sale en su chat
      let f = p.filas.get(m.id);
      if (!f) {
        p.filas.set(m.id, (f = { uso: 0, pide: "" }));
        f.e = h("div.mv-uno", {}, h("div.mv-linea", {}, (f.ver = h("button.mv-ver", { type: "button", onclick: () => { const q = puestos.find((x) => x.id === m.id); if (q) elige(q); else e.mira(m.id); } }, (f.punto = h("i")), h("span", {}, h("b", {}, m.n), (f.dato = h("small"))))),
          (f.para = h("button.btn.soft", { type: "button", onclick: () => { f.para.disabled = true; e.pulsa(f.uso ? { act: "para", t: f.uso } : { act: "quita", m: m.id }).then(() => { f.para.disabled = false; }); } }))), (f.caja = h("div")));
      }
      f.uso = u ? u.id : 0; f.para.hidden = !(u || (!m.vivo && m.suyo)); const pt = u ? "Parar" : "Quitar"; if (f.para.textContent !== pt) f.para.textContent = pt;
      f.punto.className = "mv-punto " + que; f.ver.setAttribute("aria-pressed", String(e.ver === m.id));
      const t = !m.vivo ? `Sin conexión · lo tiene ${m.de}` : u ? [u.mio ? "Lo usas tú" : `Lo usa ${u.de}`, u.paso].filter(Boolean).join(" · ") : `Libre · lo tiene ${m.de}`;
      if (f.dato.textContent !== t) f.dato.textContent = t;
      if (f.pide !== pide) { f.pide = pide; f.caja.replaceChildren(...(pide ? [permisoDe(u, `${u.mio ? "Se lo has pedido tú" : `Se lo ha pedido ${u.de}`}: «${u.texto}»`)] : [])); }
    }
    const v = JSON.stringify([malo, e.moviles.map((m) => m.id)]); if (p.vEq === v) return; p.vEq = v;
    p.eq.replaceChildren(...[malo && h("p.mv-aviso", { role: "alert" }, malo), e.moviles.length && h("h2", {}, "Móviles del equipo"), ...e.moviles.map((m) => p.filas.get(m.id).e)].filter(Boolean));
  }
  // ---------------------------------------------------------------- la conversación
  // Se ve y se mueve igual que la del agente de Mensajes (30 dic, Mustapha: «hazlo igual que el chat del agente de mensajes»): mismas clases (agt-) y mismo motor (CPCharla).
  // De cada encargo se guarda lo que ya se ha enseñado, y al llegar algo solo se añade eso. Al abrir un chat sale todo puesto, sin animar
  const charla = () => (suelto() ? yo.charla : [...equipo.tareas.values()].sort((a, b) => a.id - b.id));
  const globo = (cl, texto) => h("div.agt-b." + cl, {}, h("p", {}, texto));
  const resto = (antes, ahora) => (antes.startsWith(ahora) ? "" : ahora.startsWith(antes) ? ahora.slice(antes.length).trim() : ahora);
  const sinIdeas = (v) => { if (v.ideas) { v.ideas.remove(); v.ideas = null; } };
  const pedido = (t, texto, nombre) => [nombre && t.cuando && h("p.mv-quien", {}, `${t.mio ? "Tú" : t.de} · ${cuando(t.cuando)}`), globo("yo.mv-b.mia.agt-sube" + (t.mio ? "" : ".mv-otro"), texto)].filter(Boolean);
  function hechos(l) {                                                          // los pasos, plegados: al abrirlos, cada uno con su ✓
    return h("details.mv-hechos", {}, h("summary", {}, l.length === 1 ? "1 paso" : `${l.length} pasos`), h("ul", {}, l.map((x, i) => h("li" + (/^No |ha dicho que no |^Has dicho que no /.test(x) ? ".no" : ""), { style: `--n:${Math.min(i, 8)}` }, x))));
  }
  function remata(b, t) {                                                       // al acabar quedan en lo último que ha dicho; si no ha dicho nada, solos
    if (!t.pasos.length) return null;
    const d = hechos(t.pasos); if (b.ia) { b.ia.append(d); return null; }
    return (b.ia = h("div.agt-b.el.mv-b.agt-ya", {}, d));
  }
  function puesta(v, t) {                                                       // un encargo de antes, entero y quieto
    const b = { texto: t.texto, dice: t.dice, fin: t.estado !== "abierto" }, l = pedido(t, t.texto, true), dice = (x) => { if (x) l.push((b.ia = globo("el.mv-b.agt-ya", x))); };
    dice(t.dice); if (b.fin) { dice(t.nota); l.push(remata(b, t)); }
    v.hechas.set(t.id, b); for (const n of l) if (n) n.classList.remove("agt-sube");
    return l.filter(Boolean);
  }
  function pregunta(t) {                                                        // el permiso que espera, si lo hay
    const q = suelto() ? t.estado === "abierto" && yo.agente.permiso : t.pide; if (!q) return null;
    return { k: suelto() ? q : t.pide.n, hace: () => { const c = suelto() ? tarjeta(q, q.foto, (si) => yo.agente.contesta(si)) : permisoDe(t); c.classList.add("agt-b", "el", "agt-sube"); return c; } };
  }
  function calla(b) { if (!b.esc) return null; const e = b.esc; b.esc = null; b.avisos.forEach(clearTimeout); return e; }
  function habla(b, texto, pasos) { const n = globo("el.mv-b", texto); if (pasos && pasos.length) n.append(hechos(pasos)); b.ia = n; b.hablo = true; return C.contestar(n, calla(b)); }
  async function sigue(v, id) {
    const p = piezas, H = p.hilo, hay = () => (p === piezas && p.vez === v ? charla().find((x) => x.id === id) : null), quitaCarta = () => { if (b.carta) { b.carta.e.remove(); b.carta = null; } };
    let t = hay(), b = v.hechas.get(id); if (!t) return;
    if (!b) { b = v.prov && t.mio && v.prov.texto === t.texto ? v.prov : { texto: "", dice: "", desde: Date.now() }; if (b === v.prov) v.prov = null; v.hechas.set(id, b); }
    const dicho = resto(b.texto, t.texto);
    if (dicho) { const l = pedido(t, dicho, !b.texto); b.texto = t.texto; C.mover(() => { sinIdeas(v); H.append(...l); if (b.esc) H.append(b.esc); }, t.mio); }
    const dice = resto(b.dice, t.dice), ya = t.estado !== "abierto";
    if (dice) { b.dice = t.dice; if (b.carta) C.mover(quitaCarta); await habla(b, dice, ya && !t.nota && t.pasos); if (!(t = hay())) return; }
    if (t.estado !== "abierto") {
      b.fin = true; if (b.carta) C.mover(quitaCarta);
      if (t.nota) await habla(b, t.nota, t.pasos);
      const e = calla(b); if (e || !b.ia || !b.ia.querySelector("details")) C.mover(() => { if (e) e.remove(); if (!b.ia || !b.ia.querySelector("details")) { const n = remata(b, t); if (n) H.append(n); } });
      return;
    }
    const q = pregunta(t);
    if (q) { if (!b.carta || b.carta.k !== q.k) { const c = q.hace(); C.mover(() => { const e = calla(b); if (e) e.remove(); quitaCarta(); H.append(c); }, true); b.carta = { k: q.k, e: c }; } return; }
    if (b.carta) C.mover(quitaCarta);
    if (!b.esc) {
      await window.CPCharla.espera(b.hablo ? 250 : Math.max(0, 450 - (Date.now() - (b.desde || 0))));
      if (!(t = hay()) || t.estado !== "abierto" || pregunta(t) || resto(b.dice, t.dice)) { v.otra = true; return; }
      const e = (b.esc = window.CPCharla.puntos()), avisa = (x) => { if (b.esc === e && e.isConnected && !e.querySelector("em")) C.nota(e, x); };
      e.classList.add("mv-piensa"); b.avisos = [setTimeout(avisa, 7000, "Pensándolo bien…")]; C.mover(() => H.append(e), t.mio);
    }
    if (t.pasos.length) C.nota(b.esc, t.pasos[t.pasos.length - 1]);                                                                         // al lado de los puntos, lo que está haciendo ahora
  }
  async function anda(v) {                                                      // de uno en uno: lo que llega mientras habla, sale cuando acaba
    if (v.va) { v.otra = true; return; }
    v.va = true;
    try {
      do {
        v.otra = false; const l = charla();
        for (const t of l) {
          const b = v.hechas.get(t.id); if (b && b.fin) continue;
          if (!b && t.estado !== "abierto" && t !== l[l.length - 1]) { C.mover(() => { sinIdeas(v); piezas.hilo.append(...puesta(v, t)); }); continue; }      // han llegado varios de golpe: solo se anima el último
          await sigue(v, t.id); if (piezas.vez !== v) return;
        }
      } while (v.otra);
    } catch (e) { console.error(e); if (piezas.vez === v && !piezas.mal) { piezas.mal = true; piezas.vez = null; pintaCharla(); } } finally { v.va = false; }
  }
  async function saluda(v) {                                                    // un chat sin estrenar: saluda delante de ti, y debajo unas ideas
    v.hola = true; const e = window.CPCharla.puntos(), sirve = () => piezas.vez === v && !charla().length && !v.prov;
    C.mover(() => piezas.hilo.append(e), true); await window.CPCharla.espera(900);
    if (!sirve()) return C.mover(() => e.remove());
    await C.contestar(globo("el.mv-hola", "¡Hola! Dime qué quieres que haga en el móvil."), e);
    if (sirve()) C.mover(() => piezas.hilo.append((v.ideas = h("div.mv-ideas.agt-sube", {}, ["¿Qué hay en la pantalla?", "Abre TikTok y dime en qué cuenta estoy", "Mira cuánta batería y espacio le queda"].map((t) => h("button", { type: "button", onclick: () => { piezas.texto.value = t; envia(); } }, t))))), true);
  }
  function pintaCharla() {
    const p = piezas; if (!p.hilo || p.chat.hidden) return;
    const clave = suelto() ? yo : equipo.ver;
    if (!p.vez || p.vez.clave !== clave) { C.corta(); p.vez = { clave, hechas: new Map() }; p.hilo.replaceChildren(); }
    const v = p.vez, l = charla(); pintaPie();
    if (suelto() || equipo.desde) {                                             // hasta que llega lo guardado no se enseña nada
      const viejas = v.abierto ? l.filter((t) => t.id < Math.min(...v.hechas.keys())) : l, alto = p.log.scrollHeight;
      if (viejas.length && (!v.abierto || v.hechas.size)) { const n = viejas.flatMap((t) => puesta(v, t)); if (!v.abierto) p.hilo.append(...n); else { if (p.ant && p.ant.isConnected) p.ant.after(...n); else p.hilo.prepend(...n); p.log.scrollTop += p.log.scrollHeight - alto; } }      // al traer los de antes no salta
      const mas = !suelto() && equipo.mas && l.length; p.ant = p.ant || h("button.mv-ant", { type: "button", onclick: () => equipo.pulsa({ act: "antes", id: Math.min(...equipo.tareas.keys()) }) }, "Ver anteriores");
      if (mas && p.hilo.firstChild !== p.ant) p.hilo.prepend(p.ant); else if (!mas && p.ant.isConnected) p.ant.remove();
      if (!v.abierto) { v.abierto = true; C.down(); }
      if (l.some((t) => t.estado === "abierto" && pregunta(t))) C.corta();        // pide permiso: no se le hace esperar a que acabe de hablar
      if (!l.length && !v.prov && !v.hola && p.pie.contains(p.barra)) saluda(v);
      anda(v);
      p.chat.classList.toggle("vacio", !p.hilo.childElementCount && !p.pie.contains(p.barra));
    }
    if (p.pie.contains(p.barra)) botonManda();
  }

  // ---------------------------------------------------------------- entrar y salir de la página
  function entra() {
    const r = document.getElementById("mv");
    if (!r || r === raiz) return;
    if (raiz) sale();
    const x = JSON.parse(r.dataset.equipo);
    raiz = r; ia = JSON.parse(r.dataset.ia); tecnico = x.tecnico; piezas = {}; puestos = []; yo = null; enchufados = []; aviso = falla = borrador = "";
    copia.entra(r); pintaMarco(); equipo.entra(x); pintaTodo(); mirarEnchufados();
  }
  function sale() { if (!raiz) return; copia.deja(); equipo.adios(); const r = raiz; raiz = null; piezas = {}; for (const p of [...puestos]) quita(p); equipo.ya(); r.replaceChildren(); }
  const PREGUNTA = "La IA está trabajando con el móvil. Si sales, se para. ¿Salir?";
  const ocupada = () => !!(raiz && puestos.some((p) => p.agente && p.agente.estado !== "libre"));
  document.addEventListener("turbo:before-visit", (e) => { if (ocupada() && !confirm(PREGUNTA)) e.preventDefault(); });
  document.addEventListener("turbo:before-render", () => { if (raiz) sale(); });
  document.addEventListener("turbo:before-cache", () => { if (raiz) sale(); });
  addEventListener("beforeunload", (e) => { if (ocupada()) e.preventDefault(); });
  addEventListener("pagehide", () => { equipo.adios(); copia.adios(); for (const p of puestos) if (p.movil) p.movil.cierra(); });
  if (navigator.usb) {
    navigator.usb.addEventListener("connect", () => { if (raiz) { if (!yo) aviso = ""; mirarEnchufados(); } });
    navigator.usb.addEventListener("disconnect", (e) => { const p = puestos.find((q) => q.usb === e.device); if (p && p.movil) p.movil.cable.muere(); else if (raiz) mirarEnchufados(); });
  }
  window.CPMovil = { entra, prueba: { clase, ordenado, cobra, orden, webConocida, textoProhibido, leerSps, leerArbol, Llave, plano } };
  entra();
})();

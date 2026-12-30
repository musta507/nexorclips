// «Móvil»: manejar un Android enchufado por USB sin instalar nada (30 dic 2026, Mustapha). Solo Chrome y Edge en un PC.
//   1) El cable: habla con el móvil en su idioma (ADB) por WebUSB.
//   2) La pantalla: copia al móvil el programita de scrcpy 3.3.1 (Apache 2.0, static/movil), que manda el vídeo y obedece los toques; se borra solo al cerrar.
//   3) Los frenos: qué botones piden permiso y cuáles no se pulsan nunca. Se mira el botón, no lo que diga la IA.
//   4) La IA: cada paso se le pregunta a la web (movil_web.py) y lo hace este navegador.
//   5) Lo que se ve.
// Las fotos y la conversación viven en esta pestaña: al cerrarla no queda nada.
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
        await u.close().catch(() => {});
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
    if ((c === "" || c === "gustar") && final) c = "final";
    return c;
  }
  // Las de las redes y las que el dueño ha escrito. Otra puede venir de un texto de la pantalla y llevarse datos en la dirección
  function webConocida(url, dicho) {
    let casa; try { casa = new URL(url).hostname.replace(/^(www|m)\./, ""); } catch { return false; }
    return ["tiktok.com", "instagram.com", "youtube.com", "youtu.be", "facebook.com"].some((d) => casa === d || casa.endsWith("." + d)) || new RegExp("(?<![\\w.-])(www\\.|m\\.)?" + casa.replace(/[.\\+*?^$()[\]{}|]/g, "\\$&") + "(?![\\w.-]*\\w)").test(dicho.toLowerCase());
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
      Object.assign(this, { estado: "trabajando", parado: false, pasos: 0, gustar: 0, oido: texto, vista: null, corta: new AbortController() });
      this.casa.pinta();
      try {
        if (!(await this.movil.despierta())) throw new Fallo("El móvil está bloqueado. Desbloquéalo y vuelve a pedírmelo.");
        const mio = this.casa.mio(); this.topes = TOPES[mio ? "mio" : "api"];
        if (this.fotos > this.topes[1] || (mio && mio.modelo !== mio.toca())) this.olvida();
        const antes = !this.nueva ? "" : `El móvil es un ${this.movil.nombre} con Android ${this.movil.android}.\n` + this.casa.resumen(texto);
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
      this.casa.pinta();
    }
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
      const v = (this.vista = await this.movil.ve()); this.fotos++;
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
      if (!callado) this.di("tu", p.clase === "enlace" ? (x ? "Sí, ábrela." : "No, no la abras.") : x ? `Sí, pulsa «${p.boton}».` : `No, no pulses «${p.boton}».`);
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
      const nombre = ((nodo && nodo.texto) || que).trim().slice(0, 80) || "sin nombre", c = clase(nodo, que, final !== false, v.app);          // si no dice que no es final, se toma como que sí
      if (c === "cuenta") { this.paso(`No toca «${nombre}»: eso lo haces tú`); return "Crear cuentas o entrar en ellas lo hace el dueño con su mano. No lo toques; díselo y termina."; }
      if (c === "gustar") { if (++this.gustar > TOPE_GUSTAR) return "Ya has dado bastantes me gusta o seguir en este encargo. En cantidad no se hace. Díselo y termina."; }
      else if (c) {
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
        if (this.enviaIntro(a && a.nodos.find((n) => n.foco && n.campo)) && !(await this.pide("enviar", "Intro", this.vista || (await this.movil.ve())))) return "No se ha pulsado Intro: puede enviar lo escrito y el dueño no ha dicho que sí.";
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
      if (m.t === "olvidado") { if (agente) agente.olvida(); return; }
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

  let raiz = null, movil = null, agente = null, charla = [], ia = {}, estado = "suelto", aviso = "", motor = null, puente = null, piezas = {}, vez = 0, cerrando = Promise.resolve();
  const depago = () => !!(ia.encendida && ia.clave), lista = () => depago() || !!(puente && puente.estado === "listo");             // la de pago solo si la enciende: de serie, su Claude
  const casa = {
    mio() { if (depago()) return null; if (!puente) throw new Fallo("Abre «Mi Claude» en tu PC y pídemelo otra vez."); return puente; },
    olvida() { if (puente) puente.olvida(); },
    di(rol, texto) { charla.push({ rol, texto }); pintaCharla(); },
    pinta() { pintaCharla(); },
    llama(t) { if (document.hidden) { const a = document.title; document.title = "● " + t; document.addEventListener("visibilitychange", () => { document.title = a; }, { once: true }); } },
    resumen(ahora) {
      const v = charla.filter((m) => m.rol === "tu" || m.rol === "ia"); if (v.length && v[v.length - 1].texto === ahora) v.pop();
      return v.length ? "Lo último que habéis hablado (para que te sitúes, no lo repitas):\n" + v.slice(-8).map((m) => (m.rol === "tu" ? "Dueño: " : "Tú: ") + m.texto.slice(0, 400)).join("\n") + "\n\nAhora te dice:\n" : "";
    },
    async pregunta(mensajes, corta) {
      const b = new Blob([JSON.stringify(mensajes)], { type: "application/json" });
      if (b.size > 7.5e6) return { fallo: "Este encargo se ha hecho muy largo. Pídeme lo que falte en otro mensaje." };
      const f = new FormData(); f.append("_csrf", raiz.dataset.token); f.append("mensajes", b, "m.json");
      const r = await manda(raiz.dataset.iaUrl, f, corta);
      if (r.ia) { ia = r.ia; pintaIA(); }
      return r;
    },
  };
  async function manda(url, cuerpo, signal) {
    let r; try { r = await fetch(url, { method: "POST", body: cuerpo, signal, headers: { "X-Requested-With": "fetch" } }); } catch (e) { if (e.name === "AbortError") throw e; throw new Fallo("No hay conexión con la web. Mira tu internet y prueba otra vez."); }
    if (!r.ok || !(r.headers.get("content-type") || "").includes("json")) throw new Fallo(r.status === 400 ? "La página lleva mucho rato abierta. Recárgala y prueba otra vez." : "La web no contesta. Prueba otra vez en un momento.");
    return r.json();
  }
  async function ajusta(datos) {
    const f = new FormData(); f.append("_csrf", raiz.dataset.token); for (const [k, v] of Object.entries(datos)) f.append(k, v);
    try { ia = await manda(raiz.dataset.url, f); } catch (e) { casa.di("aviso", e.message); }
    if (datos.act === "ia" && agente) { agente.para(); agente.olvida(); }        // cambia de cabeza: se empieza otra conversación con lo hablado
    llamaPuente(); pintaIA(); pintaCharla();
  }

  // ---------------------------------------------------------------- conectar
  async function conecta(usb) {
    if (estado === "abriendo") return;
    const yo = ++vez; aviso = "";
    try {
      if (!usb) { try { usb = await navigator.usb.requestDevice({ filters: [FILTRO] }); } catch (e) { if (e.name === "NotFoundError") return; throw e; } }   // ha cerrado la ventana sin elegir
      estado = "abriendo"; pintaTodo("Conectando con el móvil…");
      await cerrando;                                                           // si se acaba de soltar, que termine: cerraría también lo nuevo
      motor = motor || fetch(raiz.dataset.motor).then((r) => { if (!r.ok) throw new Fallo("No se ha podido cargar el programa. Prueba otra vez."); return r.arrayBuffer(); }).then((b) => new Uint8Array(b));
      const m = await motor.catch((e) => { motor = null; throw e; }), cable = new Cable(usb);
      await cable.abre(() => { if (yo === vez) pintaTodo("Mira el móvil: marca «Permitir siempre» y pulsa «Permitir»."); });
      if (yo !== vez) return cable.cierra();
      pintaTodo("Abriendo la pantalla…");
      const nuevo = new Movil(cable, m); cable.alMorir = () => { if (yo === vez) suelta("El móvil se ha desconectado."); };
      await nuevo.abre(() => { if (movil === nuevo) { if (!nuevo.directo.vivo && nuevo.cable.vivo) return suelta("La pantalla del móvil se ha cortado. Conéctalo otra vez."); pintaMovil(); } }).catch(async (e) => { await nuevo.cierra(); throw e; });
      if (yo !== vez) return nuevo.cierra();
      movil = nuevo; agente = new Agente(movil, casa); estado = "puesto"; charla = [];
      llamaPuente(); manos(movil); pintaTodo();
      reloj();
    } catch (e) { if (yo === vez) { if (!(e instanceof Fallo)) console.error(e); suelta(e instanceof Fallo ? e.message : "No se ha podido conectar. Quita el cable, vuelve a ponerlo y prueba otra vez."); } }
  }
  function llamaPuente() {                                                      // con la de pago encendida no hace falta, y así el navegador no pregunta por él
    if (movil && !depago()) { if (!puente) { const p = (puente = new Puente(JSON.parse(raiz.dataset.cerebro), () => { if (puente === p) { pintaIA(); pintaCharla(); } })); } }
    else if (puente) { const p = puente; puente = null; p.cierra(); }
  }
  function suelta(porque = "") {
    vez++; const m = movil;
    if (agente) agente.para();
    movil = agente = null; estado = "suelto"; aviso = porque; llamaPuente();
    if (m) cerrando = m.cierra().catch(() => {});
    if (raiz) pintaTodo();
  }
  async function reloj() {                                                      // batería y candado, cada 15 segundos
    const m = movil;
    while (movil === m && m) { await espera(15000); if (movil === m && !document.hidden) { await m.mira().catch(() => {}); if (movil === m) pintaMovil(); } }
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
  async function pintaTodo(espera_) {
    if (!raiz) return;
    piezas = {};
    if (estado === "puesto") return pintaPuesto();
    if (!navigator.usb) return raiz.replaceChildren(h("section.v2-card.mv-guia", {}, h("h2", {}, "Ábrelo en un PC con Chrome o Edge"), h("p", {}, "Este navegador no puede usar un móvil enchufado por cable.")));
    if (estado === "abriendo") return raiz.replaceChildren(h("section.v2-card.mv-guia", { role: "status" }, h("div.mv-abre", {}, h("i.mv-rueda"), h("b", {}, espera_)), h("button.btn.soft", { type: "button", onclick: () => suelta() }, "Cancelar")));
    const sitio = raiz, suyos = await navigator.usb.getDevices().catch(() => []);                                                             // los que ya se eligieron otra vez y están enchufados
    if (raiz !== sitio || estado !== "suelto") return;
    const u = suyos.find((x) => x.configurations.some((c) => c.interfaces.some((i) => i.alternates.some((a) => a.interfaceClass === 255 && a.interfaceSubclass === 66))));
    raiz.replaceChildren(h("section.v2-card.mv-guia", {}, aviso && h("p.mv-aviso", { role: "alert" }, aviso), h("h2", {}, "Conecta tu móvil Android"),
      h("ol.mv-pasos", {}, PASOS.map(([a, b]) => h("li", {}, h("span", {}, h("b", {}, a), h("small", {}, b))))),
      h("div.mv-bot", {}, h("button.btn.accent", { type: "button", onclick: () => conecta(u) }, u ? `Conectar ${u.productName || "móvil"}` : "Conectar móvil"), u && h("button.btn.soft", { type: "button", onclick: () => conecta() }, "Elegir otro"))));
  }
  function pintaPuesto() {
    const d = movil.directo, bot = (n, t) => h("button", { type: "button", "aria-label": t, onclick: () => { movil.ultimoToque = Date.now(); d.tecla(TECLA[n]); } }, icono(n));
    const p = piezas;
    p.nombre = h("b"); p.dato = h("small"); p.velo = h("div.mv-velo"); p.aviso = h("div");
    p.hilo = h("div.mv-hilo", { role: "log", "aria-live": "polite", tabindex: "0", "aria-label": "Conversación con la IA" }); p.pie = h("div.mv-pie"); p.ia = h("div.mv-ia");
    p.texto = h("textarea", { rows: "1", placeholder: "Pídele algo a la IA", "aria-label": "Pídele algo a la IA", maxlength: "4000",
      oninput: () => crece(), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); envia(); } } });
    p.manda = h("button.mv-manda", { type: "button", onclick: () => (agente.estado !== "libre" && !p.texto.value.trim() ? agente.para() : envia()) });
    p.barra = h("div.mv-escribe", {}, p.texto, p.manda);
    raiz.replaceChildren(p.dos = h("div.mv-dos", {},
      h("section.mv-tel", {}, h("div.mv-cab", {}, h("span", {}, p.nombre, p.dato), h("button.btn.soft", { type: "button", onclick: () => suelta() }, "Desconectar")), p.aviso,
        h("div.mv-marco", {}, d.lienzo, movil.caja, p.velo), h("div.mv-teclas", {}, bot("atras", "Atrás"), bot("inicio", "Inicio"), bot("recientes", "Apps recientes"))),
      h("section.v2-card.mv-chat", {}, p.ia, p.hilo, p.pie)));
    pintaMovil(); pintaIA(); pintaCharla();
  }
  function crece() { const t = piezas.texto; t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 140) + "px"; botonManda(); }
  function botonManda() {
    const p = piezas, para = agente && agente.estado !== "libre" && !p.texto.value.trim(), k = para ? "para" : "manda";
    p.manda.disabled = !para && !p.texto.value.trim();
    if (p.manda.dataset.k !== k) { p.manda.dataset.k = k; p.manda.setAttribute("aria-label", para ? "Parar" : "Enviar"); p.manda.replaceChildren(icono(k)); }
  }
  function envia() { const t = piezas.texto.value.trim(); if (!t || !agente) return; piezas.texto.value = ""; crece(); casa.di("tu", t); agente.habla(t); }
  function pintaMovil() {
    const p = piezas; if (!movil || !p.nombre) return;
    p.dos.style.setProperty("--r", (movil.directo.ancho / movil.directo.alto || .46).toFixed(3));
    p.nombre.textContent = movil.nombre; p.dato.textContent = [movil.android && "Android " + movil.android, movil.bateria != null && movil.bateria + " %"].filter(Boolean).join(" · ");
    p.velo.hidden = !!movil.directo.pintados; p.velo.textContent = "Abriendo la pantalla…";
    const t = movil.directo.aviso === "toques" ? "Se ve, pero no se puede tocar. Activa «Depuración USB (ajustes de seguridad)» en las Opciones de desarrollador y conéctalo otra vez." : movil.bloqueado ? "El móvil está bloqueado. Pon tu PIN en el móvil o aquí, en la pantalla." : "";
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
  const dinero = (n) => (n > 0 && n < .01 ? "menos de 0,01" : n.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })) + " $";
  function pintaIA() {
    const p = piezas; if (!p.ia) return;
    const modelo = h("select", { "aria-label": "Modelo de la IA", onchange: (e) => ajusta({ act: "modelo", modelo: e.target.value }) }, (ia.modelos || []).map((m) => h("option", { value: m.k, selected: m.k === ia.modelo }, `${m.n} · ${m.q}`)));
    const tope = h("input", { type: "text", inputmode: "decimal", value: String(ia.tope).replace(".", ","), "aria-label": "Tope de gasto al día, en dólares", onchange: (e) => { e.target.blur(); ajusta({ act: "tope", tope: e.target.value }); } });
    if (!lista()) {
      const [t, x] = FALTA[puente ? puente.estado : "no"] || FALTA.no, abierto = p.pie.querySelector("details[open]");
      p.ia.replaceChildren();
      p.pie.replaceChildren(h("div.mv-off", {}, h("div", { role: "status" }, h("b", {}, t), h("p", {}, x)),
        puente && puente.estado === "pulsa" && h("button.btn.accent", { type: "button", onclick: () => puente && puente.busca() }, "Conectar mi Claude"),
        ia.clave && h("details", { open: !!abierto }, h("summary", {}, "O usar la IA de pago"), h("div", {},
          h("p", {}, "Cada encargo gasta créditos: unos céntimos, según lo largo que sea. Al llegar al tope del día, se para sola."),
          h("label", {}, h("span", {}, "Modelo"), modelo), h("label", {}, h("span", {}, "Tope al día"), h("span.mv-din", {}, tope, "$")),
          h("button.btn.soft", { type: "button", onclick: (e) => { e.currentTarget.disabled = true; ajusta({ act: "ia", on: "1" }); } }, "Encender la IA de pago")))));
      return;
    }
    if (document.activeElement && p.ia.contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;            // está escribiendo el tope
    if (!depago()) p.ia.replaceChildren(modelo, h("span.mv-gasto", {}, "Con tu Claude, sin créditos"));
    else p.ia.replaceChildren(modelo, h("span.mv-gasto", {}, `Hoy ${dinero(ia.hoy)} de `, tope, " $"), h("button.mv-apaga", { type: "button", onclick: () => ajusta({ act: "ia", on: "" }) }, "Apagar"));
    if (!p.pie.contains(p.barra)) { p.pie.replaceChildren(p.barra); botonManda(); }
  }
  function pintaCharla() {
    const p = piezas; if (!p.hilo || !agente) return;
    const abajo = p.hilo.scrollHeight - p.hilo.scrollTop - p.hilo.clientHeight < 80, filas = [];
    for (const m of charla) filas.push(m.rol === "paso" ? h("p.mv-paso", {}, m.texto) : m.rol === "aviso" ? h("p.mv-dice", {}, m.texto) : h("p.mv-b" + (m.rol === "tu" ? ".mia" : ""), {}, m.texto));
    if (!charla.length && lista()) filas.push(h("div.mv-ideas", {}, ["¿Qué hay en la pantalla?", "Abre TikTok y dime en qué cuenta estoy", "Mira cuánta batería y espacio le queda"].map((t) => h("button", { type: "button", onclick: () => { piezas.texto.value = t; envia(); } }, t))));
    if (agente.estado === "trabajando") filas.push(h("p.mv-piensa", {}, h("i"), h("i"), h("i"), h("span.sr-only", {}, "La IA está trabajando")));
    const q = agente.permiso;
    if (q) filas.push(h("div.mv-pide", { role: "alertdialog", "aria-label": "La IA pide permiso" }, h("img", { src: q.foto, alt: "Cómo está la pantalla" }), h("div", {},
      h("p", {}, q.clase === "enlace" ? `La IA quiere abrir ${q.boton}` : `La IA quiere pulsar «${q.boton}» en ${q.app}. Es para ${DICE[q.clase]}.`),
      h("div", {}, h("button.btn.accent", { type: "button", onclick: () => agente && agente.contesta(true) }, q.clase === "enlace" ? "Sí, ábrela" : "Sí, púlsalo"), h("button.btn.soft", { type: "button", onclick: () => agente && agente.contesta(false) }, "No")))));
    p.hilo.replaceChildren(...filas);
    if (abajo || q) p.hilo.scrollTop = p.hilo.scrollHeight;
    if (p.pie.contains(p.barra)) botonManda();
  }

  // ---------------------------------------------------------------- entrar y salir de la página
  function entra() {
    const r = document.getElementById("mv");
    if (!r || r === raiz) return;
    if (movil) suelta();
    raiz = r; ia = JSON.parse(r.dataset.ia); charla = []; aviso = ""; estado = "suelto"; pintaTodo();
  }
  function sale() { if (!raiz) return; const r = raiz; raiz = null; piezas = {}; suelta(); r.replaceChildren(); }
  const PREGUNTA = "La IA está trabajando con el móvil. Si sales, se para. ¿Salir?";
  const ocupada = () => !!(raiz && agente && agente.estado !== "libre");
  document.addEventListener("turbo:before-visit", (e) => { if (ocupada() && !confirm(PREGUNTA)) e.preventDefault(); });
  document.addEventListener("turbo:before-render", () => { if (raiz) sale(); });
  document.addEventListener("turbo:before-cache", () => { if (raiz) sale(); });
  addEventListener("beforeunload", (e) => { if (ocupada()) e.preventDefault(); });
  addEventListener("pagehide", () => { if (movil) movil.cierra(); });
  if (navigator.usb) {
    navigator.usb.addEventListener("connect", () => { if (raiz && estado === "suelto") { aviso = ""; pintaTodo(); } });
    navigator.usb.addEventListener("disconnect", (e) => { if (movil && e.device === movil.cable.usb) movil.cable.muere(); else if (raiz && estado === "suelto") pintaTodo(); });
  }
  window.CPMovil = { entra, prueba: { clase, webConocida, textoProhibido, leerSps, leerArbol, Llave, plano } };
  entra();
})();

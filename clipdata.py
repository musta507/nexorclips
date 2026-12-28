"""Cómo ha ido creciendo un clip: de sus lecturas guardadas a la gráfica del desplegable (28 dic).

Aquí no hay base de datos ni páginas: solo cuentas. app.py le pasa las lecturas y pinta lo que sale.
Reglas:
- La línea empieza en 0 el día que se publicó y pasa por cada lectura.
- Si entre dos lecturas hay varios días sin datos nuevos, no se inventa un número: ese tramo va con línea de rayas
  y en «Diario» se enseña la media de esos días (lo que subió repartido entre los días que pasaron).
"""
from datetime import timedelta

METRICS = ("views", "likes", "comments", "shares")
MAX_POINTS = 62          # con más días, se juntan de varios en varios


def _zero():
    return {m: 0 for m in METRICS}


def growth(start, reads, now, checked=None):
    """Puntos de la gráfica, uno por día.
    start: día de publicación. reads: [(día, {métrica: valor})] en orden. now: las cifras de ahora.
    checked: día de la última lectura (si no trajo nada nuevo, no hay lectura guardada de ese día).
    Devuelve [{d, e, acc, day, read, avg}]: d–e = primer y último día del punto."""
    known = {}
    for d, vals in reads:
        known[max(d, start)] = {m: int(vals.get(m) or 0) for m in METRICS}      # si hay varias el mismo día, la última
    now = {m: int(now.get(m) or 0) for m in METRICS}
    last = max(known) if known else None
    flat = set()                                          # tramos en los que se sabe que no subió nada
    if checked and (last is None or checked > last):
        same = last is not None and known[last] == now
        known[max(checked, start)] = now
        if same:
            flat.add(max(checked, start))
    elif last is not None:
        known[last] = now
    else:
        known[start] = now
    if start not in known:
        known[start] = _zero()
    if len(known) == 1:                                   # publicado y leído el mismo día: del 0 a lo que lleva
        return [{"d": start, "e": start, "acc": _zero(), "day": _zero(), "read": False, "avg": False, "zero": True},
                {"d": start, "e": start, "acc": now, "day": now, "read": True, "avg": False}]
    days = sorted(known)
    out = [{"d": start, "e": start, "acc": known[start], "day": known[start], "read": True, "avg": False,
            "zero": not any(known[start].values())}]
    for a, b in zip(days, days[1:]):
        va, vb, gap = known[a], known[b], (b - a).days
        for k in range(1, gap + 1):
            d = a + timedelta(days=k)
            out.append({"d": d, "e": d, "acc": {m: va[m] + (vb[m] - va[m]) * k / gap for m in METRICS},
                        "day": {m: max(0, vb[m] - va[m]) / gap for m in METRICS},
                        "read": k == gap or b in flat, "avg": gap > 1 and b not in flat, "from": a, "to": b})
    return _group(out)


def _group(pts):
    """Clips de muchos días: se juntan de varios en varios para que la gráfica se lea."""
    if len(pts) <= MAX_POINTS:
        return pts
    step = -(-len(pts) // MAX_POINTS)
    out = []
    for i in range(len(pts), 0, -step):
        g = pts[max(0, i - step):i]
        out.append({"d": g[0]["d"], "e": g[-1]["e"], "acc": g[-1]["acc"],
                    "day": {m: sum(p["day"][m] for p in g) for m in METRICS},
                    "read": any(p["read"] for p in g), "avg": all(p["avg"] for p in g), "zero": g[-1].get("zero", False)})
    return out[::-1]


def nice_top(v):
    """El tope del eje: un número redondo que se pueda partir en 4."""
    v = max(4, v * 1.04)
    p = 1
    while p * 10 <= v:
        p *= 10
    for k in (1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10):
        if k * p >= v and (k * p) % 4 == 0:
            return int(k * p)
    return int(-(-v // 4) * 4)


def paths(vals, dashed, top):
    """Trazos de la línea (0–100 de ancho y alto): relleno, tramos seguidos y tramos de rayas, y dónde cae cada punto.
    dashed[i]: el tramo que llega al punto i es de días sin datos. Curva suave que no se pasa de ningún punto."""
    n = len(vals)
    xy = [(round((i + 0.5) / n * 100, 2), round(100 - v / top * 100, 2)) for i, v in enumerate(vals)]
    seg = []
    for i in range(n - 1):
        (x0, y0), (x1, y1) = xy[i], xy[i + 1]
        xp, yp = xy[i - 1] if i else xy[i]
        xn, yn = xy[i + 2] if i + 2 < n else xy[i + 1]
        dx, m0, m1 = (x1 - x0) / 3, (y1 - yp) / ((x1 - xp) or 1), (yn - y0) / ((xn - x0) or 1)
        lo, hi = min(y0, y1), max(y0, y1)
        c1, c2 = min(max(y0 + m0 * dx, lo), hi), min(max(y1 - m1 * dx, lo), hi)
        seg.append(f"C{x0 + dx:.2f},{c1:.2f} {x1 - dx:.2f},{c2:.2f} {x1:.2f},{y1:.2f}")
    def run(want):
        out, pen = [], False
        for i, s in enumerate(seg):
            if bool(dashed[i + 1]) == want:
                if not pen:
                    out.append(f"M{xy[i][0]:.2f},{xy[i][1]:.2f}")
                out.append(s)
                pen = True
            else:
                pen = False
        return " ".join(out)
    whole = f"M{xy[0][0]:.2f},{xy[0][1]:.2f} " + " ".join(seg)
    return {"fill": f"{whole} L{xy[-1][0]:.2f},100 L{xy[0][0]:.2f},100 Z", "line": run(False), "dash": run(True), "xy": xy}


def labels(n, most=5):
    """Qué puntos llevan fecha debajo: el último y, hacia atrás, uno de cada tantos (siempre el mismo hueco entre fechas)."""
    return set(range(n - 1, -1, -max(1, -(-(n - 1) // (most - 1)))))

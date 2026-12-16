"""
familia_lab.py — Estrategias intradía del Nasdaq de la "familia" del bot de HMAQuant, todas con la misma gestión
================================================================================================================
Todas: Nasdaq (QQQ → MNQ), una idea simple de rotura/tendencia del día, stop en ATR o en el rango, 1 % de riesgo
por operación (máx. 4x), salida por take profit o al cierre. Se elige con 2016-21 y se comprueba en 2022→.
  A) ORB: rotura del rango de los primeros 15 / 30 / 60 min (stop: otro lado del rango o mitad; TP 2R o al cierre;
     filtro: ninguno / lado del VWAP / tendencia diaria)
  B) Rango de ayer: rotura del máximo/mínimo de ayer después de las 10:00 (stop 1 ATR; TP 2 ATR o al cierre)
  C) Hueco y sigue: abre con hueco > 0,3 / 0,6 % y la primera media hora sigue en esa dirección → entrar a las 10:00
  D) Zona de ruido con stop 1 ATR / TP 2 ATR (la nuestra)
Además: cuánto gana cada una los días que el Nasdaq cae más del 1,5 % y del 2 % (lo que presume HMAQuant).
Informe: docs/lab/familia.html
"""
import itertools
import json
import os
import time

import numpy as np
import pandas as pd

import indice_btc_lab as IB
import intradia_lab as ID
import ruido_lab as RL
import stops_lab as SL

COSTE = 0.00003
CORTE = pd.Timestamp("2022-01-01")
HTML = os.path.join("docs", "lab", "familia.html")
OUT = os.path.join("data", "familia_lab.json")
N = ID.NMIN


def log(*a):
    print(*a, flush=True)


def sh(r):
    r = r.dropna()
    return round(float(r.mean() / r.std() * np.sqrt(252)), 2) if len(r) > 50 and r.std() > 0 else 0.0


def met(r):
    m = IB.metricas(r, 252)
    m.update({"entreno": sh(r[r.index < CORTE]), "prueba": sh(r[r.index >= CORTE])})
    return m


class Motor:
    def __init__(self, X):
        self.o, self.h, self.l, self.c = X["o"], X["h"], X["l"], X["c"]

    def operar(self, d, m, dirc, stop, tp, peso=1.0, riesgo=0.01):
        px = self.c[d, m]
        dist = abs(px - stop) / px
        if dist <= 0 or not np.isfinite(dist):
            return 0.0
        tam = min(riesgo / dist, 4.0) * peso
        a = m + 1
        if a >= N:
            return 0.0
        hh, ll = self.h[d, a:], self.l[d, a:]
        if dirc > 0:
            hs = np.flatnonzero(ll <= stop)
            ht = np.flatnonzero(hh >= tp) if tp is not None else []
        else:
            hs = np.flatnonzero(hh >= stop)
            ht = np.flatnonzero(ll <= tp) if tp is not None else []
        i_s = hs[0] if len(hs) else 10 ** 6
        i_t = ht[0] if len(ht) else 10 ** 6
        if i_s == 10 ** 6 and i_t == 10 ** 6:
            sal = self.c[d, -1]
        elif i_s <= i_t:
            om = self.o[d, a + i_s]
            sal = min(stop, om) if dirc > 0 else max(stop, om)
        else:
            om = self.o[d, a + i_t]
            sal = max(tp, om) if dirc > 0 else min(tp, om)
        return tam * (dirc * (sal / px - 1) - 2 * COSTE)


def orb(Mo, P, A, n, stop_modo, tp_r, filtro):
    c, h, l, vw = P.X["c"], P.X["h"], P.X["l"], P.vw
    out = np.zeros(len(P.dias))
    for d in range(len(P.dias)):
        if not np.isfinite(A[d]):
            continue
        hi, lo = h[d, :n].max(), l[d, :n].min()
        for m in range(n, N - 30):
            dirc = 1 if c[d, m] > hi else -1 if c[d, m] < lo else 0
            if not dirc:
                continue
            if filtro == "vwap" and dirc * (c[d, m] - vw[d, m]) <= 0:
                break
            peso = 1.0
            if filtro == "tendencia" and dirc * P.tend[d] < 0:
                peso = 0.5
            stop = (lo if dirc > 0 else hi) if stop_modo == "rango" else (hi + lo) / 2
            riesgo_pts = abs(c[d, m] - stop)
            tp = c[d, m] + dirc * tp_r * riesgo_pts if tp_r else None
            out[d] = Mo.operar(d, m, dirc, stop, tp, peso)
            break
    return pd.Series(out, index=P.dias)


def rango_ayer(Mo, P, A, k_sl, k_tp):
    c, h, l = P.X["c"], P.X["h"], P.X["l"]
    out = np.zeros(len(P.dias))
    for d in range(1, len(P.dias)):
        if not np.isfinite(A[d]):
            continue
        hi, lo = h[d - 1].max(), l[d - 1].min()
        if c[d, 29] > hi or c[d, 29] < lo:      # ya fuera a las 10:00: se busca la rotura desde dentro
            continue
        for m in range(30, N - 30):
            dirc = 1 if c[d, m] > hi else -1 if c[d, m] < lo else 0
            if dirc:
                stop = c[d, m] - dirc * k_sl * A[d]
                tp = c[d, m] + dirc * k_tp * A[d] if k_tp else None
                out[d] = Mo.operar(d, m, dirc, stop, tp)
                break
    return pd.Series(out, index=P.dias)


def hueco_sigue(Mo, P, A, umbral, k_tp):
    c = P.X["c"]
    out = np.zeros(len(P.dias))
    for d in range(len(P.dias)):
        if not (np.isfinite(A[d]) and np.isfinite(P.ca[d])):
            continue
        g = P.ap[d] / P.ca[d] - 1
        r30 = c[d, 29] / P.ap[d] - 1
        if abs(g) > umbral and np.sign(g) == np.sign(r30):
            dirc = int(np.sign(g))
            stop = c[d, 29] - dirc * A[d]
            tp = c[d, 29] + dirc * k_tp * A[d] if k_tp else None
            out[d] = Mo.operar(d, 29, dirc, stop, tp)
    return pd.Series(out, index=P.dias)


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    df = ID.falsos(0) if test else ID.alpaca("QQQ")
    X, dias = ID.matrices(df)
    P = RL.Prep(X, dias)
    A = SL.atr30(X)
    Mo = Motor(X)
    filas = []
    for n, sm, tp, fi in itertools.product([15, 30, 60], ["rango", "mitad"], [2.0, None], ["no", "vwap", "tendencia"]):
        filas.append(("A) ORB", f"{n} min, stop {sm}, TP {'2R' if tp else 'cierre'}, filtro {fi}", orb(Mo, P, A, n, sm, tp, fi)))
    log(f"ORB hecho ({time.time() - t0:.0f}s)")
    for ks, kt in itertools.product([1.0, 2.0], [2.0, None]):
        filas.append(("B) Rango de ayer", f"stop {ks} ATR, TP {str(kt) + ' ATR' if kt else 'cierre'}", rango_ayer(Mo, P, A, ks, kt)))
    for u, kt in itertools.product([0.003, 0.006], [2.0, None]):
        filas.append(("C) Hueco y sigue", f"hueco >{u:.1%}, TP {str(kt) + ' ATR' if kt else 'cierre'}", hueco_sigue(Mo, P, A, u, kt)))
    rz, _ = SL.sim(P, A, {"sl": 1.0, "tp": 2.0, "tp_modo": "total", "reentra": True})
    filas.append(("D) Zona de ruido", "stop 1 ATR, TP 2 ATR (la nuestra)", rz))
    log(f"todo hecho ({time.time() - t0:.0f}s)\n")
    qqq = pd.Series(X["c"][:, -1], index=dias).pct_change()
    caida15, caida2 = qqq < -0.015, qqq < -0.02
    res = []
    for tipo, p, r in filas:
        m = met(r)
        f = {"tipo": tipo, "p": p, "m": m, "caida15": round(float(r[caida15].mean() * 100), 2), "caida2": round(float(r[caida2].mean() * 100), 2),
             "dias_op": round(float((r != 0).mean()), 2), "_r": r}
        res.append(f)
        log(f"{tipo:18s} {p:52s} entreno {m['entreno']:5.2f} prueba {m['prueba']:5.2f} cagr {m.get('cagr')} dd {m.get('maxdd')} "
            f"| días −1,5%: {f['caida15']:+.2f}% días −2%: {f['caida2']:+.2f}% | opera {f['dias_op']:.0%} días")
    log("\nMEJOR DE CADA FAMILIA (elegida con 2016-21) y lo que hace después:")
    elegidas = []
    for tipo in ("A) ORB", "B) Rango de ayer", "C) Hueco y sigue", "D) Zona de ruido"):
        b = max([f for f in res if f["tipo"] == tipo], key=lambda f: f["m"]["entreno"])
        elegidas.append(b)
        log(f"  {tipo:18s} {b['p']:52s} entreno {b['m']['entreno']} → PRUEBA {b['m']['prueba']} | cagr {b['m'].get('cagr')} dd {b['m'].get('maxdd')} | días −2%: {b['caida2']:+.2f}%")
    rz_ = elegidas[-1]["_r"]
    log("\nCORRELACIÓN con la zona de ruido y COMBINACIÓN (mismo riesgo):")
    combos = {}
    for b in elegidas[:-1]:
        co = round(float(np.corrcoef(b["_r"], rz_)[0, 1]), 2)
        ent = rz_.index < CORTE
        k = rz_[ent].std() / max(b["_r"][ent].std(), 1e-12)
        cb = (rz_ + b["_r"] * k) / 2
        cb = cb * rz_[ent].std() / cb[ent].std()
        mc = met(cb)
        combos[b["tipo"]] = {"corr": co, "m": mc}
        log(f"  zona de ruido + {b['tipo']:18s} corr {co:+.2f} → entreno {mc['entreno']} prueba {mc['prueba']} cagr {mc.get('cagr')} dd {mc.get('maxdd')}")
    series = [(f"{b['tipo']}: {b['p']}", b["_r"]) for b in elegidas] + [("Comprar y mantener QQQ", qqq.fillna(0))]
    bloques = [{"titulo": "Familia de estrategias intradía del Nasdaq (1 % de riesgo por operación)",
                "series": [{"n": n, "curva": IB.curva(r)} for n, r in series],
                "filas": [{"n": n, "m": met(r), "e": met(r)["entreno"], "p": met(r)["prueba"]} for n, r in series]}]
    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Estrategias intradía tipo HMAQuant en el Nasdaq").replace("<title>Índice y Bitcoin", "<title>Familia")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "filas": [{k: v for k, v in f.items() if k != "_r"} for f in res], "combos": combos},
                  fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()

"""
ruido_lab.py — Mejorar la estrategia intradía de la zona de ruido (Beat the Market) en QQQ y SPY
================================================================================================
Base: banda = movimiento medio desde la apertura a cada hora (últimos N días) × multiplicador, anclada en
max/min(apertura, cierre de ayer); cada X minutos largo si sale por arriba, corto si sale por abajo; salida;
cierre al final del día; tamaño por volatilidad (objetivo 2 % diario, máximo 4x).
Se prueba (todas las combinaciones):
  cada cuánto mira: 15 / 30 / 60 min          multiplicador de la banda: 1 / 1,25 / 1,5
  días para la banda: 10 / 14 / 20            salida: VWAP (original) / al volver a la banda / solo al cierre
  filtro de tendencia diario (media 200): ninguno / solo a favor / a favor con más peso
  saltarse la hora de la comida (12:00-13:30 Nueva York): sí / no
Elige con ENTRENO (2016-2021) y comprueba en PRUEBA (2022→). Coste: futuro MNQ/MES ≈ 0,3 pb por lado.
Además: efecto medio de cada opción (más fiable que la mejor combinación) y cartera QQQ + SPY.
Informe: docs/lab/ruido.html
"""
import itertools
import json
import os
import time

import numpy as np
import pandas as pd

import indice_btc_lab as IB
import intradia_lab as ID

COSTE = 0.00003
CORTE = pd.Timestamp("2022-01-01")
HTML = os.path.join("docs", "lab", "ruido.html")
OUT = os.path.join("data", "ruido_lab.json")
N = ID.NMIN


def log(*a):
    print(*a, flush=True)


class Prep:
    def __init__(self, X, dias):
        self.X, self.dias = X, dias
        o, c, v = X["o"], X["c"], X["v"]
        self.ap = o[:, 0]
        self.ca = np.r_[np.nan, c[:-1, -1]]
        self.mov = np.abs(c / self.ap[:, None] - 1)
        self.vw = np.cumsum(c * v, axis=1) / np.maximum(np.cumsum(v, axis=1), 1)
        cd = c[:, -1]
        ret_d = cd / self.ca - 1
        self.vol_d = pd.Series(ret_d).rolling(14).std().shift(1).values
        m200 = pd.Series(cd).rolling(200).mean().values
        self.tend = np.r_[0, np.where(cd[:-1] > m200[:-1], 1, np.where(cd[:-1] < m200[:-1], -1, 0))]   # con el cierre de AYER
        self.sig = {}

    def sigma(self, n):
        if n not in self.sig:
            self.sig[n] = pd.DataFrame(self.mov).rolling(n).mean().shift(1).values
        return self.sig[n]


def ruido(P, p, coste=COSTE, vol_obj=0.02):
    c = P.X["c"]
    sg = P.sigma(p["look"]) * p["mult"]
    sup = np.maximum(P.ap, P.ca)[:, None] * (1 + sg)
    inf = np.minimum(P.ap, P.ca)[:, None] * (1 - sg)
    lev = np.clip(vol_obj / P.vol_d, 0, 4)
    checks = list(range(p["freq"], N, p["freq"]))
    out = np.zeros(len(P.dias))
    for d in range(len(P.dias)):
        if not np.isfinite(sg[d, p["freq"]]) or not np.isfinite(lev[d]) or not np.isfinite(P.ca[d]):
            continue
        t = P.tend[d]
        pos, r, prev = 0.0, 0.0, None
        for m in checks + [N - 1]:
            px = c[d, m]
            if prev is not None and pos:
                r += pos * (px / prev - 1)
            nueva = pos
            if m == N - 1:
                nueva = 0.0
            else:
                if p["salida"] == "vwap":
                    if pos > 0 and px < max(sup[d, m], P.vw[d, m]):
                        nueva = 0.0
                    if pos < 0 and px > min(inf[d, m], P.vw[d, m]):
                        nueva = 0.0
                elif p["salida"] == "banda":
                    if pos > 0 and px < sup[d, m]:
                        nueva = 0.0
                    if pos < 0 and px > inf[d, m]:
                        nueva = 0.0
                comida = p["comida"] and 150 <= m < 240
                if not comida:
                    if px > sup[d, m]:
                        nueva = 1.0
                    elif px < inf[d, m]:
                        nueva = -1.0
                    if p["tend"] == "a_favor" and nueva * t < 0:
                        nueva = 0.0
                    if p["tend"] == "peso" and nueva != 0:
                        nueva = np.sign(nueva) * (1.0 if nueva * t > 0 else 0.5)
            r -= abs(nueva - pos) * coste
            pos, prev = nueva, px
        out[d] = r * lev[d]
    return pd.Series(out, index=P.dias)


def met(r):
    r = r.dropna()
    if len(r) < 60 or r.std() == 0:
        return {}
    eq = (1 + r).cumprod()
    años = len(r) / 252
    return {"cagr": round(float(eq.iloc[-1] ** (1 / años) - 1), 3), "maxdd": round(float((eq / eq.cummax() - 1).min()), 3),
            "sharpe": round(float(r.mean() / r.std() * np.sqrt(252)), 2), "dias": round(float((r != 0).mean()), 2),
            "por_año": {str(y): round(float((1 + x).prod() - 1), 3) for y, x in r.groupby(r.index.year)}}


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    grid = [dict(zip(["freq", "mult", "look", "salida", "tend", "comida"], v)) for v in
            itertools.product([15, 30, 60], [1.0, 1.25, 1.5], [10, 14, 20], ["vwap", "banda", "cierre"], ["no", "a_favor", "peso"], [False, True])]
    base = {"freq": 30, "mult": 1.0, "look": 14, "salida": "vwap", "tend": "no", "comida": False}
    res, bloques, mejores = {}, [], {}
    for k, sym in enumerate(("QQQ", "SPY")):
        df = ID.falsos(k) if test else ID.alpaca(sym)
        X, dias = ID.matrices(df)
        P = Prep(X, dias)
        bh = pd.Series(X["c"][:, -1], index=dias).pct_change().fillna(0)
        filas = []
        for i, p in enumerate(grid):
            r = ruido(P, p)
            filas.append({"p": p, "e": met(r[r.index < CORTE]), "t": met(r[r.index >= CORTE]), "_r": r})
        log(f"{sym}: {len(grid)} combinaciones ({time.time() - t0:.0f}s)")
        fb = next(f for f in filas if f["p"] == base)
        log(f"\n══════ {sym} — ORIGINAL: entreno {fb['e'].get('sharpe')} prueba {fb['t'].get('sharpe')} cagr prueba {fb['t'].get('cagr')} dd {fb['t'].get('maxdd')}")
        filas.sort(key=lambda f: -(f["e"].get("sharpe") or -9))
        for f in filas[:15]:
            log(f"{str(f['p']):95s} ENTRENO sharpe {f['e'].get('sharpe')} cagr {f['e'].get('cagr')} | PRUEBA sharpe {f['t'].get('sharpe')} cagr {f['t'].get('cagr')} dd {f['t'].get('maxdd')}")
        # efecto medio de cada opción en PRUEBA y ENTRENO
        efecto = {}
        for clave in base:
            efecto[clave] = {}
            for val in sorted({str(f["p"][clave]) for f in filas}):
                sel = [f for f in filas if str(f["p"][clave]) == val]
                efecto[clave][val] = (round(float(np.mean([f["e"].get("sharpe", 0) for f in sel])), 2),
                                      round(float(np.mean([f["t"].get("sharpe", 0) for f in sel])), 2))
            log(f"efecto {clave}: (entreno, prueba) {efecto[clave]}")
        elegida = filas[0]
        top10_prueba = round(float(np.mean([f["t"].get("sharpe", 0) for f in filas[:10]])), 2)
        log(f"→ las 10 mejores de entreno dan de media en prueba sharpe {top10_prueba} (original {fb['t'].get('sharpe')})")
        mejores[sym] = (elegida, fb)
        res[sym] = {"original": {k_: v for k_, v in fb.items() if k_ != "_r"}, "top": [{k_: v for k_, v in f.items() if k_ != "_r"} for f in filas[:30]],
                    "efecto": efecto, "top10_prueba": top10_prueba, "comprar_mantener": met(bh)}
        series = [("Comprar y mantener", bh), ("Original", fb["_r"]), ("Mejorada (elegida con 2016-21)", elegida["_r"])]
        bloques.append({"titulo": sym, "series": [{"n": n, "curva": IB.curva(r)} for n, r in series],
                        "filas": [{"n": n, "m": met(r), "e": met(r[r.index < CORTE]).get("sharpe"), "p": met(r[r.index >= CORTE]).get("sharpe")} for n, r in series]})
    # cartera QQQ + SPY con la versión elegida de cada uno
    if len(mejores) == 2:
        R = pd.concat([mejores[s][0]["_r"] for s in mejores], axis=1).fillna(0)
        rc = R.mean(axis=1) * 1.4
        res["QQQ+SPY"] = met(rc)
        log(f"\nCARTERA QQQ + SPY (mejoradas, ×1,4): entreno {met(rc[rc.index < CORTE]).get('sharpe')} prueba {met(rc[rc.index >= CORTE]).get('sharpe')} | {res['QQQ+SPY']}")
        bloques.insert(0, {"titulo": "Cartera QQQ + SPY (versión mejorada)", "series": [{"n": "QQQ + SPY", "curva": IB.curva(rc)}],
                           "filas": [{"n": "QQQ + SPY", "m": res["QQQ+SPY"], "e": met(rc[rc.index < CORTE]).get("sharpe"), "p": met(rc[rc.index >= CORTE]).get("sharpe")}]})
    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Zona de ruido intradía: original frente a mejorada").replace("<title>Índice y Bitcoin", "<title>Zona de ruido")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()

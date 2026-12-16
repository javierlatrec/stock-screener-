"""
stops_lab.py — Zona de ruido en Nasdaq con STOP LOSS y TAKE PROFIT en ATR y riesgo fijo por operación
=====================================================================================================
Entradas: las de la zona de ruido (cada 30 min, banda ×1, 14 días, tendencia "con peso").
Se prueba:
  stop loss: 1 / 1,5 / 2 / 3 ATR       take profit: 1 / 2 / 3 / 4 ATR / sin TP
  TP total o TP de la mitad (y el resto sigue con la salida normal, stop a la entrada)
  tras saltar el stop: volver a entrar si la señal sigue / no volver ese día
  ATR = rango medio de las velas de 30 min de los 14 días anteriores
  Tamaño: se arriesga el 1 % de la cuenta hasta el stop (máximo 4x de apalancamiento)
Los stops se miran minuto a minuto (si en el mismo minuto tocan stop y TP, cuenta el stop).
Comparación justa: Sharpe (no depende del tamaño) y todas escaladas al mismo riesgo que la original.
Entreno 2016-2021, prueba 2022→.  Informe: docs/lab/stops.html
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

COSTE = 0.00003
CORTE = pd.Timestamp("2022-01-01")
HTML = os.path.join("docs", "lab", "stops.html")
OUT = os.path.join("data", "stops_lab.json")
N = ID.NMIN
P0 = {"freq": 30, "mult": 1.0, "look": 14, "salida": "vwap", "tend": "peso", "comida": False}


def log(*a):
    print(*a, flush=True)


def atr30(X):
    h, l, c = X["h"], X["l"], X["c"]
    ca = np.r_[np.nan, c[:-1, -1]]
    trs = []
    for b in range(13):
        a, z = 30 * b, min(30 * b + 30, N)
        hi, lo = h[:, a:z].max(1), l[:, a:z].min(1)
        pc = ca if b == 0 else c[:, a - 1]
        trs.append(np.fmax(hi - lo, np.fmax(np.abs(hi - pc), np.abs(lo - pc))))
    tr = np.nanmean(np.column_stack(trs), axis=1)
    return pd.Series(tr).rolling(14).mean().shift(1).values


def sim(P, A, cfg, riesgo=0.01, maxlev=4.0):
    """cfg: sl (ATR o None), tp (ATR o None), tp_modo 'total'/'mitad', reentra bool."""
    X = P.X
    c, h, l = X["c"], X["h"], X["l"]
    sg = P.sigma(14)
    sup = np.maximum(P.ap, P.ca)[:, None] * (1 + sg)
    inf = np.minimum(P.ap, P.ca)[:, None] * (1 - sg)
    lev_vol = np.clip(0.02 / P.vol_d, 0, 4)
    checks = list(range(30, N, 30))
    out = np.zeros(len(P.dias))
    nops = 0
    o = X["o"]
    for d in range(len(P.dias)):
        if not (np.isfinite(sg[d, 30]) and np.isfinite(P.ca[d]) and np.isfinite(lev_vol[d]) and np.isfinite(A[d])):
            continue
        t = P.tend[d]
        pos, tam, ent, stop, tp, vp, r, bloqueo, prev = 0.0, 0.0, 0.0, None, None, 0.0, 0.0, 0.0, 0
        for m in checks + [N - 1]:
            a = prev + 1
            # 1) stops y take profit minuto a minuto desde la comprobación anterior
            while pos and a <= m:
                seg_h, seg_l = h[d, a:m + 1], l[d, a:m + 1]
                if pos > 0:
                    hs = np.flatnonzero(seg_l <= stop) if stop is not None else []
                    ht = np.flatnonzero(seg_h >= tp) if tp is not None else []
                else:
                    hs = np.flatnonzero(seg_h >= stop) if stop is not None else []
                    ht = np.flatnonzero(seg_l <= tp) if tp is not None else []
                i_s = hs[0] if len(hs) else 10 ** 6
                i_t = ht[0] if len(ht) else 10 ** 6
                if i_s == 10 ** 6 and i_t == 10 ** 6:
                    break
                if i_s <= i_t:
                    om = o[d, a + i_s]
                    px = min(stop, om) if pos > 0 else max(stop, om)
                    r += tam * pos * (px / vp - 1) - COSTE * tam
                    if not cfg["reentra"]:
                        bloqueo = pos
                    pos, tam, stop, tp = 0.0, 0.0, None, None
                    break
                om = o[d, a + i_t]
                px = max(tp, om) if pos > 0 else min(tp, om)
                r += tam * pos * (px / vp - 1)
                vp = px
                if cfg["tp_modo"] == "total":
                    r -= COSTE * tam
                    pos, tam, stop, tp = 0.0, 0.0, None, None
                    break
                r -= COSTE * tam / 2
                tam /= 2
                stop, tp = ent, None
                a = a + i_t + 1
            if pos:
                r += tam * pos * (c[d, m] / vp - 1)
                vp = c[d, m]
            px = c[d, m]
            # 2) reglas de la zona de ruido
            nueva = pos
            if m == N - 1:
                nueva = 0.0
            else:
                if pos > 0 and px < max(sup[d, m], P.vw[d, m]):
                    nueva = 0.0
                if pos < 0 and px > min(inf[d, m], P.vw[d, m]):
                    nueva = 0.0
                if px > sup[d, m]:
                    nueva = 1.0
                elif px < inf[d, m]:
                    nueva = -1.0
                if nueva != 0 and nueva == bloqueo and pos == 0:
                    nueva = 0.0
            if nueva != pos:
                if pos:
                    r -= COSTE * tam
                    pos, tam, stop, tp = 0.0, 0.0, None, None
                if nueva:
                    peso = 1.0 if nueva * t >= 0 else 0.5
                    if cfg["sl"] is not None:
                        dist = cfg["sl"] * A[d] / px
                        tam = min(riesgo / dist, maxlev) * peso
                        stop = px * (1 - nueva * dist)
                    else:
                        tam = lev_vol[d] * peso
                        stop = None
                    tp = px * (1 + nueva * cfg["tp"] * A[d] / px) if cfg["tp"] is not None else None
                    pos, ent, vp = nueva, px, px
                    r -= COSTE * tam
                    nops += 1
            prev = m
        out[d] = r
    return pd.Series(out, index=P.dias), nops


def sh(r):
    r = r.dropna()
    return round(float(r.mean() / r.std() * np.sqrt(252)), 2) if len(r) > 50 and r.std() > 0 else 0.0


def met(r):
    m = IB.metricas(r, 252)
    m.update({"entreno": sh(r[r.index < CORTE]), "prueba": sh(r[r.index >= CORTE])})
    return m


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    df = ID.falsos(0) if test else ID.alpaca("QQQ")
    X, dias = ID.matrices(df)
    P = RL.Prep(X, dias)
    A = atr30(X)
    log(f"ATR de 30 min medio: {np.nanmean(A / X['c'][:, -1]) * 100:.2f} % del precio")
    orig = RL.ruido(P, P0, COSTE)
    mo = met(orig)
    log(f"ORIGINAL (sin stop, tamaño por volatilidad): entreno {mo['entreno']} prueba {mo['prueba']} | {mo}")
    cfgs = [{"sl": None, "tp": None, "tp_modo": "total", "reentra": True}]
    for sl, tp, modo, re_ in itertools.product([1.0, 1.5, 2.0, 3.0], [1.0, 2.0, 3.0, 4.0, None], ["total", "mitad"], [True, False]):
        if tp is None and modo == "mitad":
            continue
        cfgs.append({"sl": sl, "tp": tp, "tp_modo": modo, "reentra": re_})
    filas = []
    for cfg in cfgs:
        r, n = sim(P, A, cfg)
        m = met(r)
        filas.append({"cfg": cfg, "m": m, "ops": n, "_r": r})
        log(f"  SL {str(cfg['sl']):4s} TP {str(cfg['tp']):4s} {cfg['tp_modo']:5s} reentra {'sí' if cfg['reentra'] else 'no'} | "
            f"entreno {m['entreno']:5.2f} prueba {m['prueba']:5.2f} | cagr {m.get('cagr')} dd {m.get('maxdd')} ops {n}")
    log(f"({time.time() - t0:.0f}s)")
    # efecto medio de cada opción
    efecto = {}
    for k in ("sl", "tp", "tp_modo", "reentra"):
        efecto[k] = {}
        for v in sorted({str(f["cfg"][k]) for f in filas[1:]}):
            sel = [f for f in filas[1:] if str(f["cfg"][k]) == v]
            efecto[k][v] = (round(float(np.mean([f["m"]["entreno"] for f in sel])), 2), round(float(np.mean([f["m"]["prueba"] for f in sel])), 2))
        log(f"efecto {k}: (entreno, prueba) {efecto[k]}")
    filas_ord = sorted(filas[1:], key=lambda f: -f["m"]["entreno"])
    log("\nMEJORES EN ENTRENO:")
    for f in filas_ord[:10]:
        log(f"  {f['cfg']} entreno {f['m']['entreno']} prueba {f['m']['prueba']} cagr {f['m'].get('cagr')} dd {f['m'].get('maxdd')}")
    elegida = filas_ord[0]
    top10 = round(float(np.mean([f["m"]["prueba"] for f in filas_ord[:10]])), 2)
    log(f"→ las 10 mejores de entreno dan de media en prueba {top10} (original {mo['prueba']})")
    # misma volatilidad que la original para comparar rentabilidad y caída
    obj = orig[orig.index < CORTE].std()
    def igualar(r):
        return r * obj / r[r.index < CORTE].std()
    sl1 = next(f for f in filas if f["cfg"] == {"sl": 2.0, "tp": 2.0, "tp_modo": "total", "reentra": True})
    series = [("Original (sin stop)", orig), ("Tu idea: SL 2 ATR, TP 2 ATR, 1 % riesgo", sl1["_r"]),
              (f"Mejor de entreno: SL {elegida['cfg']['sl']} TP {elegida['cfg']['tp']} {elegida['cfg']['tp_modo']}", elegida["_r"])]
    log("\nCON EL MISMO RIESGO QUE LA ORIGINAL:")
    filas_inf = []
    for n, r in series:
        ri = igualar(r)
        m = met(ri)
        log(f"  {n:55s} cagr {m.get('cagr')} dd {m.get('maxdd')} sharpe {m.get('sharpe')} (entreno {m['entreno']} prueba {m['prueba']})")
        filas_inf.append({"n": n, "m": m, "e": m["entreno"], "p": m["prueba"]})
    log(f"\nTu idea TAL CUAL (1 % de riesgo por operación): {met(sl1['_r'])}")
    bloques = [{"titulo": "Zona de ruido en Nasdaq: sin stop frente a stop y take profit en ATR (mismo riesgo)",
                "series": [{"n": n, "curva": IB.curva(igualar(r))} for n, r in series], "filas": filas_inf}]
    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Zona de ruido con stop loss y take profit en ATR").replace("<title>Índice y Bitcoin", "<title>Stops")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "original": mo, "efecto": efecto, "top10_prueba": top10,
                   "filas": [{"cfg": f["cfg"], "m": f["m"], "ops": f["ops"]} for f in filas]}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()

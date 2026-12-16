"""
vwap_lab.py — Estrategias intradía con VWAP en el Nasdaq (QQQ → MNQ)
===================================================================
1) TENDENCIA VWAP (estilo Zarattini-Aziz 2023): largo si el precio está por encima del VWAP, corto si está por
   debajo, se gira al cruzar; se mira cada 1 / 5 / 15 / 30 min; empieza a operar a los 5 o 30 min; banda muerta
   0 / 0,1 % para no girarse por ruido; cierre al final del día.
2) REBOTE EN EL VWAP: en día de tendencia (el precio ha estado ≥70-85 % del tiempo por encima/debajo del VWAP),
   entrar cuando el precio vuelve a tocar el VWAP y cierra a favor; salir si lo cruza en contra (banda) o al cierre.
3) VUELTA AL VWAP: cuando el precio se aleja 2 / 2,5 / 3 desviaciones (bandas VWAP), apostar a que vuelve;
   salir al tocar el VWAP, al cierre o si se aleja una desviación más (stop).
Costes: futuro MNQ 0,3 pb por lado (+ prueba con 1 pb). Entreno 2016-2021, prueba 2022→.
Tamaño por volatilidad (2 % diario, máx 4x). Se compara y combina con la zona de ruido.
Informe: docs/lab/vwap.html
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
HTML = os.path.join("docs", "lab", "vwap.html")
OUT = os.path.join("data", "vwap_lab.json")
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


def tendencia(P, f, ini, banda, coste):
    c, vw = P.X["c"], P.vw
    idx = list(range(ini, N - 1, f))
    C = c[:, idx]
    V = vw[:, idx]
    s = np.where(C > V * (1 + banda), 1.0, np.where(C < V * (1 - banda), -1.0, np.nan))
    s = pd.DataFrame(s).ffill(axis=1).fillna(0).values
    sig = np.c_[C[:, 1:], c[:, -1:]]
    ret = (sig / C - 1) * s
    cambios = np.abs(np.diff(np.c_[np.zeros(len(s)), s, np.zeros(len(s))], axis=1)).sum(1)
    lev = np.clip(0.02 / P.vol_d, 0, 4)
    r = (ret.sum(1) - cambios * coste) * lev
    return pd.Series(np.nan_to_num(r), index=P.dias), float(np.nanmean(cambios) / 2)


def rebote(P, frac, tol, salida, coste):
    c, l, h, vw = P.X["c"], P.X["l"], P.X["h"], P.vw
    lev = np.clip(0.02 / P.vol_d, 0, 4)
    arriba = np.cumsum(c > vw, axis=1) / np.arange(1, N + 1)
    out = np.zeros(len(P.dias))
    nops = 0
    for d in range(len(P.dias)):
        if not np.isfinite(lev[d]):
            continue
        pos, ent, r = 0, 0.0, 0.0
        for m in range(30, N - 1):
            px, v = c[d, m], vw[d, m]
            if pos:
                if (pos > 0 and px < v * (1 - salida)) or (pos < 0 and px > v * (1 + salida)):
                    r += pos * (px / ent - 1) - coste
                    pos = 0
                continue
            if m > N - 30:
                continue
            if arriba[d, m] >= frac and l[d, m] <= v * (1 + tol) and px > v:
                pos, ent = 1, px
                r -= coste
                nops += 1
            elif 1 - arriba[d, m] >= frac and h[d, m] >= v * (1 - tol) and px < v:
                pos, ent = -1, px
                r -= coste
                nops += 1
        if pos:
            r += pos * (c[d, -1] / ent - 1) - coste
        out[d] = r * lev[d]
    return pd.Series(out, index=P.dias), nops / len(P.dias)


def vuelta(P, Z, coste):
    c, v, vw = P.X["c"], P.X["v"], P.vw
    var = np.cumsum(v * (c - vw) ** 2, axis=1) / np.maximum(np.cumsum(v, axis=1), 1)
    sd = np.sqrt(var)
    lev = np.clip(0.02 / P.vol_d, 0, 4)
    out = np.zeros(len(P.dias))
    nops = 0
    for d in range(len(P.dias)):
        if not np.isfinite(lev[d]):
            continue
        pos, ent, r = 0, 0.0, 0.0
        for m in range(30, N - 1):
            px, w, s_ = c[d, m], vw[d, m], sd[d, m]
            if s_ <= 0:
                continue
            z = (px - w) / s_
            if pos:
                if (pos > 0 and (px >= w or z < -(Z + 1))) or (pos < 0 and (px <= w or z > Z + 1)):
                    r += pos * (px / ent - 1) - coste
                    pos = 0
                continue
            if m > N - 30:
                continue
            if z > Z:
                pos, ent = -1, px
                r -= coste
                nops += 1
            elif z < -Z:
                pos, ent = 1, px
                r -= coste
                nops += 1
        if pos:
            r += pos * (c[d, -1] / ent - 1) - coste
        out[d] = r * lev[d]
    return pd.Series(out, index=P.dias), nops / len(P.dias)


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    df = ID.falsos(0) if test else ID.alpaca("QQQ")
    X, dias = ID.matrices(df)
    P = RL.Prep(X, dias)
    filas = []
    for f, ini, b in itertools.product([1, 5, 15, 30], [5, 30], [0.0, 0.001]):
        r, n = tendencia(P, f, ini, b, COSTE)
        r1, _ = tendencia(P, f, ini, b, 0.0001)
        filas.append({"tipo": "Tendencia VWAP", "p": f"cada {f} min, desde min {ini}, banda {b:.1%}", "m": met(r), "m_1pb": met(r1), "ops_dia": round(n, 1), "_r": r})
    log(f"tendencia hecha ({time.time() - t0:.0f}s)")
    for fr, tol, sal in itertools.product([0.7, 0.85], [0.0005, 0.001], [0.001, 0.0025]):
        r, n = rebote(P, fr, tol, sal, COSTE)
        filas.append({"tipo": "Rebote en VWAP", "p": f"día ≥{fr:.0%} a un lado, toque ±{tol:.2%}, sale si cruza {sal:.2%}", "m": met(r), "m_1pb": {}, "ops_dia": round(n, 2), "_r": r})
    log(f"rebote hecho ({time.time() - t0:.0f}s)")
    for Z in (2.0, 2.5, 3.0):
        r, n = vuelta(P, Z, COSTE)
        filas.append({"tipo": "Vuelta al VWAP", "p": f"a {Z} desviaciones", "m": met(r), "m_1pb": {}, "ops_dia": round(n, 2), "_r": r})
    log(f"vuelta hecha ({time.time() - t0:.0f}s)\n")
    for f in filas:
        e1 = f"| con 1 pb: {f['m_1pb'].get('entreno')} / {f['m_1pb'].get('prueba')}" if f["m_1pb"] else ""
        log(f"{f['tipo']:15s} {f['p']:52s} entreno {f['m']['entreno']:5.2f} prueba {f['m']['prueba']:5.2f} cagr {f['m'].get('cagr')} dd {f['m'].get('maxdd')} ops/día {f['ops_dia']} {e1}")
    # mejor de cada tipo elegida con ENTRENO
    ruido = RL.ruido(P, {"freq": 30, "mult": 1.0, "look": 14, "salida": "vwap", "tend": "peso", "comida": False}, COSTE)
    mr = met(ruido)
    log(f"\nZona de ruido (referencia): entreno {mr['entreno']} prueba {mr['prueba']} cagr {mr.get('cagr')} dd {mr.get('maxdd')}")
    series = [("Zona de ruido", ruido)]
    res = {"filas": [{k: v for k, v in f.items() if k != "_r"} for f in filas], "ruido": mr, "combos": {}}
    for tipo in ("Tendencia VWAP", "Rebote en VWAP", "Vuelta al VWAP"):
        best = max([f for f in filas if f["tipo"] == tipo], key=lambda f: f["m"]["entreno"])
        rr = best["_r"]
        co = round(float(np.corrcoef(rr.values, ruido.values)[0, 1]), 2)
        ent = (rr.index < CORTE)
        k = ruido[ent].std() / max(rr[ent].std(), 1e-12)
        combo = (ruido + rr * k) / 2
        combo = combo * ruido[ent].std() / combo[ent].std()
        mc = met(combo)
        res["combos"][tipo] = {"elegida": best["p"], "m": best["m"], "corr_ruido": co, "combo": mc}
        log(f"{tipo}: elegida con entreno → {best['p']} | entreno {best['m']['entreno']} prueba {best['m']['prueba']} | correlación con zona de ruido {co}")
        log(f"   zona de ruido + {tipo} (mismo riesgo): entreno {mc['entreno']} prueba {mc['prueba']} cagr {mc.get('cagr')} dd {mc.get('maxdd')}")
        series.append((f"{tipo} ({best['p']})", rr * k))
        series.append((f"Zona de ruido + {tipo}", combo))
    bh = pd.Series(X["c"][:, -1], index=dias).pct_change().fillna(0)
    series.append(("Comprar y mantener QQQ", bh))
    bloques = [{"titulo": "Estrategias VWAP frente a la zona de ruido (mismo riesgo)",
                "series": [{"n": n, "curva": IB.curva(r)} for n, r in series],
                "filas": [{"n": n, "m": met(r), "e": met(r)["entreno"], "p": met(r)["prueba"]} for n, r in series]}]
    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Estrategias VWAP en el Nasdaq").replace("<title>Índice y Bitcoin", "<title>VWAP")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), **res}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()

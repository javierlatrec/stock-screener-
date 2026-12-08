"""
div_lab.py — ¿Las divergencias del ASH / Money Flow son buenas entradas (y salidas)?
====================================================================================
Mismo cálculo que el panel MF+ASH de TradingView:
  (se prueba confirmando 4 velas después del valle, DIV*, y en la vela siguiente, DIV1*)
  ALCISTA: dos valles del ASH (o del MF) en zona negativa, el segundo MÁS ALTO, mientras el precio hace un mínimo
           MÁS BAJO. Se confirma k velas después del valle (como en Pine, sin mirar el futuro).
  BAJISTA: lo mismo al revés con los picos.
DIVP (la buena, como el panel nuevo): solo en máximos/mínimos de 1 año (semanal) o de 12 meses, comparando la
  fuerza de toros (máximos) u osos (mínimos) del ASH, que tiene que haber bajado ≥15%.
DIV_OBV / DIV_CMF: lo mismo pero con VOLUMEN (OBV y Chaikin Money Flow): precio en mínimo anual más bajo y el
  volumen comprador más alto = entra dinero real. DIVP_Y_VOL = las dos a la vez.
Prueba en semanal (k=4) y mensual (k=2), toda la muestra de acciones de EE. UU.:
  · rentabilidad a 13/26/52 semanas (6/12/24 meses) después de cada señal vs cualquier vela (referencia)
  · cartera de operaciones: compra en divergencia alcista, vende en divergencia bajista o en VENTA del panel
    (ASH rojo fuerte + MF bajando), contra comprar en COMPRA del panel.
Guarda data/div_lab.json. Uso: QUICK=1 (muestra de ~400) · TEST=1 (datos falsos)
"""
import json
import os
import time

import numpy as np
import pandas as pd

import indicator_lab as IL
import mfash_lab as MF
import strategies_lab as L

L.START = "2009-01-01"
MF.P["per"] = 65                 # como el panel de TradingView
OUT = os.path.join("data", "div_lab.json")
CFG = {"W": dict(k=4, gap=60, amin=15, fw=(13, 26, 52), pk=6, pr=2, top=52, pgap=80, pct=15, cool=26),
       "M": dict(k=2, gap=30, amin=15, fw=(6, 12, 24), pk=3, pr=1, top=12, pgap=24, pct=15, cool=6)}


def fuerza(g):
    """Fuerza de toros y osos del ASH (las líneas del ASH v2), en % del precio."""
    c = g["c"]
    d = c.diff()
    b0, s0 = 0.5 * (d.abs() + d), 0.5 * (d.abs() - d)
    e = lambda x, n: x.ewm(span=n, adjust=False).mean()
    b, s = e(e(b0, MF.P["ash_len"]), MF.P["ash_s"]), e(e(s0, MF.P["ash_len"]), MF.P["ash_s"])
    return (b / c * 100).values, (s / c * 100).values


def volumen(g):
    """OBV (volumen de días que sube menos el de días que baja) y CMF de 20 velas (dinero que entra/sale)."""
    c, h, l, v = g["c"], g["h"], g["l"], g["v"].astype(float)
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum()
    mfm = ((c - l) - (h - c)) / (h - l).replace(0, np.nan)
    cmf = (mfm.fillna(0) * v).rolling(20).sum() / v.rolling(20).sum().replace(0, np.nan)
    return obv.values, cmf.fillna(0).values


def div_precio(g, bull, osc=None):
    """Como el panel: máximo/mínimo de N velas, precio más alto/bajo que el anterior y fuerza ≥ pct% menor.
    Con osc (OBV/CMF): el oscilador en el segundo extremo mejor que en el primero (más alto en mínimos, más bajo en máximos)."""
    k, r, top, gap, pct, cool = TF["pk"], TF["pr"], TF["top"], TF["pgap"], TF["pct"], TF["cool"]
    if osc is None:
        toro, oso = fuerza(g)
        fz = oso if bull else toro
    x = g["l"].values if bull else g["h"].values
    n = len(x)
    sig = np.zeros(n, bool)
    prev, last = None, -10 ** 9
    w = 2 * k + r + 1
    for i in range(k, n - r):
        win = x[i - k:i + r + 1]
        if bull and not (x[i] == win.min() and (win == x[i]).sum() == 1):
            continue
        if not bull and not (x[i] == win.max() and (win == x[i]).sum() == 1):
            continue
        j = i + r
        ext = x[max(0, j - top + 1):j + 1]
        if x[i] != (ext.min() if bull else ext.max()):
            continue
        f = np.nanmax(fz[max(0, j - w + 1):j + 1]) if osc is None else osc[i]
        if prev is not None and i - prev[0] <= gap and j - last >= cool:
            ok = f <= prev[2] * (1 - pct / 100) if osc is None else (f > prev[2] if bull else f < prev[2])
            if (x[i] < prev[1] if bull else x[i] > prev[1]) and ok:
                sig[j] = True
                last = j
        prev = (i, x[i], f)
    return sig


def log(*a):
    print(*a, flush=True)


def pivots(x, k, low, kr):
    v = x.values
    n = len(v)
    out = np.zeros(n, bool)
    for i in range(k, n - kr):
        w = v[i - k:i + kr + 1]
        if low and v[i] == w.min() and (w == v[i]).sum() == 1:
            out[i] = True
        if not low and v[i] == w.max() and (w == v[i]).sum() == 1:
            out[i] = True
    return out


def divergencias(osc, g, k, gap, umbral, bull, kr=None):
    """Barra de CONFIRMACIÓN (pivote + kr) de cada divergencia; kr=1 = la vela siguiente al giro."""
    kr = kr or k
    piv = pivots(osc, k, bull, kr)
    lo, hi, o = g["l"].values, g["h"].values, osc.values
    sig = np.zeros(len(o), bool)
    prev = None
    for i in np.where(piv)[0]:
        if bull and o[i] > -umbral or (not bull and o[i] < umbral):
            continue
        px = lo[max(0, i - k):i + kr + 1].min() if bull else hi[max(0, i - k):i + kr + 1].max()
        if prev is not None and i - prev[0] <= gap:
            pi, po, pp = prev
            if (bull and o[i] > po and px < pp) or (not bull and o[i] < po and px > pp):
                if i + kr < len(o):
                    sig[i + kr] = True
        prev = (i, o[i], px)
    return sig


def senales(g):
    I = MF.indicator(g)
    a, mf = I["ash"], I["mf"]
    k, gap, amin = TF["k"], TF["gap"], TF["amin"]
    S = {
        "DIV_ASH": divergencias(a, g, k, gap, amin, True),
        "DIV_MF": divergencias(mf, g, k, gap, 0.0, True),
    }
    S["DIV"] = S["DIV_ASH"] | S["DIV_MF"]
    S["DIVP"] = div_precio(g, True)          # la nueva, como el panel
    obv, cmf = volumen(g)
    S["DIV_OBV"] = div_precio(g, True, obv)  # con volumen: entra dinero aunque el precio caiga
    S["DIV_CMF"] = div_precio(g, True, cmf)
    S["DIV_VOL"] = S["DIV_OBV"] | S["DIV_CMF"]
    S["DIVP_Y_VOL"] = S["DIVP"] & pd.Series(S["DIV_VOL"]).rolling(3, min_periods=1).max().astype(bool).values
    # confirmando en la VELA SIGUIENTE al giro (como el panel por defecto)
    S["DIV1_ASH"] = divergencias(a, g, k, gap, amin, True, 1)
    S["DIV1"] = S["DIV1_ASH"] | divergencias(mf, g, k, gap, 0.0, True, 1)
    S["DIV_AMBAS"] = pd.Series(S["DIV_ASH"]).rolling(2 * k + 1, min_periods=1).max().astype(bool).values & S["DIV_MF"] | \
        pd.Series(S["DIV_MF"]).rolling(2 * k + 1, min_periods=1).max().astype(bool).values & S["DIV_ASH"]
    av, mv = a.values, mf.values
    compra = np.zeros(len(av), bool)
    venta = np.zeros(len(av), bool)
    for i in range(4, len(av)):
        compra[i] = av[i] >= 30 and av[i - 1] < 30 and mv[i] > mv[i - 3]
        venta[i] = av[i] <= -30 and av[i - 1] > -30 and mv[i] < mv[i - 3]
    S["COMPRA"] = compra
    # divergencia y luego COMPRA en las 8 velas siguientes = divergencia confirmada
    S["DIV_Y_COMPRA"] = compra & pd.Series(S["DIV"]).rolling(8, min_periods=1).max().astype(bool).values
    S["DIVP_Y_COMPRA"] = compra & pd.Series(S["DIVP"]).rolling(8, min_periods=1).max().astype(bool).values
    S["DIVVOL_Y_COMPRA"] = compra & pd.Series(S["DIV_VOL"]).rolling(8, min_periods=1).max().astype(bool).values
    bear = divergencias(a, g, k, gap, amin, False) | divergencias(mf, g, k, gap, 0.0, False)
    S["_bearP"] = div_precio(g, False)
    S["_bearV"] = div_precio(g, False, obv) | div_precio(g, False, cmf)
    S["_bear1"] = divergencias(a, g, k, gap, amin, False, 1) | divergencias(mf, g, k, gap, 0.0, False, 1)
    return S, bear, venta


def trades(c, ent, salida, max_h):
    out = []
    i, n = 0, len(c)
    while i < n:
        if ent[i]:
            j = i + 1
            while j < n and not salida[j] and j - i < max_h:
                j += 1
            j = min(j, n - 1)
            if j > i:
                out.append((c[j] / c[i] - 1, j - i, j == n - 1))
            i = j + 1
        else:
            i += 1
    return out


def run():
    global TF
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        if os.environ.get("QUICK") == "1":
            rng = np.random.default_rng(1)
            tick = sorted(rng.choice(tick, size=min(400, len(tick)), replace=False).tolist())
        tick = sorted(set(tick) | set(MF.WATCH))
        log(f"Acciones: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    fwd = {tf: {} for tf in CFG}
    ops = {tf: {} for tf in CFG}
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = IL.fake_prices() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                if (df["Close"] * df["Volume"]).rolling(20).mean().iloc[-500:].median() < 1e6:
                    continue
                for tf, rule in (("W", "W-FRI"), ("M", "ME")):
                    TF = CFG[tf]
                    g = L.bars(df, rule)
                    if len(g) < (156 if tf == "W" else 60):
                        continue
                    S, bear, venta = senales(g)
                    c = g["c"].values
                    bear1 = S.pop("_bear1")
                    bearP = S.pop("_bearP")
                    bearV = S.pop("_bearV")
                    S["BAJISTA_P"] = bearP
                    S["BAJISTA_VOL"] = bearV
                    S["BAJISTA"] = bear
                    S["BAJISTA1"] = bear1
                    S["TODAS"] = np.ones(len(c), bool)
                    S["TODAS"][:30] = False
                    for name, s in S.items():
                        for h in TF["fw"]:
                            idx = np.where(s[:len(c) - h])[0]
                            if len(idx):
                                fwd[tf].setdefault(name, {}).setdefault(h, []).extend((c[idx + h] / c[idx] - 1).tolist())
                    mh = 104 if tf == "W" else 24
                    for ent in ("DIVP", "DIVP_Y_COMPRA", "DIV_OBV", "DIV_CMF", "DIV_VOL", "DIVP_Y_VOL", "DIVVOL_Y_COMPRA",
                                "DIV", "DIV_Y_COMPRA", "COMPRA", "DIV1"):
                        bx = (bearV if "VOL" in ent or "OBV" in ent or "CMF" in ent else bearP if ent.startswith("DIVP") or ent == "COMPRA"
                              else bear1 if ent.startswith("DIV1") else bear)
                        for xn, xs in (("div_bajista", bx), ("venta", venta), ("bajista_o_venta", bx | venta)):
                            ops[tf].setdefault(f"{ent}→{xn}", []).extend(trades(c, S[ent], xs, mh))
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:120]}")
        log(f"   lote {bi + 1}/{len(batches)} · {time.time() - t0:.0f}s")
    res = {}
    for tf in CFG:
        res[tf] = {"adelante": {}, "operaciones": {}}
        log(f"\n══════ {tf} — rentabilidad después de la señal ══════")
        for name, d in fwd[tf].items():
            res[tf]["adelante"][name] = {}
            row = []
            for h, v in sorted(d.items()):
                v = np.array(v)
                v = v[np.isfinite(v)]
                if not len(v):
                    continue
                st = {"n": int(len(v)), "media": float(np.mean(np.clip(v, -1, 10))), "mediana": float(np.median(v)), "acierto": float((v > 0).mean())}
                res[tf]["adelante"][name][str(h)] = st
                row.append(f"{h}: med {st['mediana']*100:+5.1f}% acierto {st['acierto']*100:3.0f}% (n={st['n']})")
            log(f"{name:13s} " + " · ".join(row))
        log(f"\n══════ {tf} — operaciones (entrada → salida) ══════")
        for k_, v in sorted(ops[tf].items()):
            if not v:
                continue
            r = np.array([x[0] for x in v])
            vel = np.array([x[1] for x in v])
            st = {"n": int(len(r)), "media": float(np.mean(np.clip(r, -1, 10))), "mediana": float(np.median(r)),
                  "acierto": float((r > 0).mean()), "velas": float(np.median(vel)),
                  "por_vela": float(np.mean(np.clip(r, -1, 10)) / max(np.mean(vel), 1))}
            res[tf]["operaciones"][k_] = st
            log(f"{k_:34s} n={st['n']:6d} media {st['media']*100:+6.1f}% mediana {st['mediana']*100:+6.1f}% acierto {st['acierto']*100:3.0f}% velas {st['velas']:4.0f}")
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "cfg": CFG, "res": res}, f, ensure_ascii=False, indent=1)
    log(f"\nGuardado {OUT}")


if __name__ == "__main__":
    run()

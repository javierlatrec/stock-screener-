"""
smc_lab.py — Estructura de mercado (Smart Money Concepts): BOS, CHoCH y order blocks, en DIARIO y SEMANAL
=========================================================================================================
Estructura con pivotes (máximos/mínimos con k velas a cada lado, k = 3 y 5):
  · tendencia alcista = máximos y mínimos crecientes; bajista = al revés
  · BOS alcista  = en tendencia alcista, cierre por encima del último máximo de pivote (continuación)
  · CHoCH alcista = en tendencia bajista, cierre por encima del último máximo de pivote (cambio de carácter)
  · Order block (OB) alcista = la última vela bajista antes del impulso que hizo el CHoCH/BOS
Entradas (largos):
  E1 CHoCH alcista (al cierre)                 E2 BOS alcista (al cierre)
  E3 CHoCH y luego retroceso al OB (entra cuando el precio toca la zona del OB y cierra por encima) — la entrada "SMC"
  E4 CHoCH alcista con el precio sobre la MA200
Stop: bajo el último mínimo de pivote (el que originó el giro). Salidas probadas:
  X1 CHoCH bajista (la estructura gira)  X2 objetivo 2R  X3 objetivo 3R  X4 stop siguiendo el último mínimo más alto
Mide cada operación en R y en %, acierto, años; filtros: tendencia (MA200), caída previa, pánico de mercado.
Guarda data/smc_bt.json y artefacto con todas las operaciones.
Uso: QUICK=0 python smc_lab.py · TEST=1
"""
import json
import os
import time
import zlib

import numpy as np
import pandas as pd

import indicator_lab as IL
import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "smc_bt.json")


def log(*a):
    print(*a, flush=True)


def structure(h, l, c, k):
    """Devuelve arrays: último máximo/mínimo de pivote confirmados, tendencia (+1/−1), eventos BOS/CHoCH, y OB."""
    n = len(c)
    ph = np.full(n, np.nan)
    pl = np.full(n, np.nan)
    prev_ph = np.full(n, np.nan)
    prev_pl = np.full(n, np.nan)
    trend = np.zeros(n, dtype=int)
    choch_up = np.zeros(n, dtype=bool)
    bos_up = np.zeros(n, dtype=bool)
    choch_dn = np.zeros(n, dtype=bool)
    ob_lo = np.full(n, np.nan)
    ob_hi = np.full(n, np.nan)
    cur_h = cur_l = np.nan
    last_h = last_l = np.nan
    t = 0
    broken_h = False
    for i in range(2 * k, n):
        j = i - k
        if h[j] == h[j - k:i + 1].max():
            last_h, cur_h = cur_h, h[j]
            broken_h = False
        if l[j] == l[j - k:i + 1].min():
            last_l, cur_l = cur_l, l[j]
        if not np.isnan(cur_h) and not broken_h and c[i] > cur_h:
            broken_h = True
            if t <= 0:
                choch_up[i] = True
            else:
                bos_up[i] = True
            t = 1
            # OB: última vela bajista en las 15 velas previas
            for m in range(i - 1, max(i - 15, 0), -1):
                if c[m] < c[m - 1] if m > 0 else False:
                    ob_lo[i], ob_hi[i] = l[m], max(h[m], c[m - 1])
                    break
        if not np.isnan(cur_l) and c[i] < cur_l and t >= 0:
            if t == 1:
                choch_dn[i] = True
            t = -1
            cur_l = np.nan
        ph[i], pl[i], prev_ph[i], prev_pl[i] = cur_h, cur_l, last_h, last_l
        trend[i] = t
    return ph, pl, trend, choch_up, bos_up, choch_dn, ob_lo, ob_hi


def simulate(g, k, tf, ma200, dd, rows, t):
    h, l, c = g["h"].values, g["l"].values, g["c"].values
    n = len(c)
    ph, pl, trend, cu, bu, cd, obl, obh = structure(h, l, c, k)
    # último mínimo de pivote conocido (para el stop), incluso si se rompió
    swing_low = pd.Series(l).rolling(4 * k, min_periods=k).min().values
    entries = {"E1_choch": np.where(cu)[0], "E2_bos": np.where(bu)[0],
               "E4_choch_ma200": np.where(cu & (c > ma200))[0]}
    # E3: tras un CHoCH, entrar si en ≤ 20 velas el precio vuelve al OB y cierra por encima de su máximo
    e3 = []
    for i in np.where(cu)[0]:
        if np.isnan(obl[i]):
            continue
        for j in range(i + 1, min(i + 21, n)):
            if l[j] <= obh[i] and c[j] > obh[i] and l[j] >= obl[i] * 0.98:
                e3.append(j)
                break
            if c[j] < obl[i]:
                break
    entries["E3_choch_OB"] = np.array(e3, dtype=int)
    # E0: entrada al azar (mismo nº que CHoCH) con las mismas salidas → referencia para saber si la estructura aporta
    rng = np.random.default_rng(zlib.crc32((t + tf + str(k)).encode()))
    nr = max(len(entries["E1_choch"]), 1)
    entries["E0_azar"] = np.sort(rng.choice(np.arange(4 * k, n - 2), size=min(nr, n - 4 * k - 2), replace=False))
    horizon = 252 if tf == "D" else 104
    for en, idx in entries.items():
        last_exit = {x: -1 for x in ("X1", "X2", "X3", "X4")}
        for i in idx:
            if i + 2 >= n:
                continue
            e = c[i]
            st = swing_low[i]
            if np.isnan(st) or st >= e:
                st = e * 0.9
            risk = e - st
            if risk / e > 0.35 or risk <= 0:
                continue
            for xn in ("X1", "X2", "X3", "X4"):
                if i <= last_exit[xn]:
                    continue
                stop = st
                ex, j = None, i + 1
                while j < n and j - i <= horizon:
                    if l[j] <= stop:
                        ex = stop if c[j] >= stop else min(stop, h[j])
                        break
                    if xn == "X1" and cd[j]:
                        ex = c[j]
                        break
                    if xn == "X2" and h[j] >= e + 2 * risk:
                        ex = e + 2 * risk
                        break
                    if xn == "X3" and h[j] >= e + 3 * risk:
                        ex = e + 3 * risk
                        break
                    if xn == "X4" and not np.isnan(pl[j]) and pl[j] > stop:
                        stop = pl[j]
                    j += 1
                if ex is None:
                    j = min(j, n - 1)
                    ex = c[j]
                rows.append((t, tf, k, en, xn, g.index[i], (ex - e) / risk, ex / e - 1, j - i,
                             bool(c[i] > ma200[i]) if not np.isnan(ma200[i]) else False, dd[i]))
                last_exit[xn] = j


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    rows = []
    mon = []
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = IL.fake_prices() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                dvol = (df["Close"] * df["Volume"]).rolling(20).mean()
                if df["Close"].iloc[-1] < 3 or dvol.iloc[-260:].median() < 2e6:
                    continue
                m = L.bars(df, "ME")["c"]
                mon.append(pd.DataFrame({"t": t, "c": m, "a": m > m.rolling(10).mean()}))
                for tf, rule in (("D", None), ("W", "W-FRI")):
                    g = (pd.DataFrame({"o": df["Open"], "h": df["High"], "l": df["Low"], "c": df["Close"], "v": df["Volume"]})
                         if rule is None else L.bars(df, rule))
                    nma = 200 if tf == "D" else 40
                    ma200 = g["c"].rolling(nma).mean().values
                    dd = (g["c"] / g["h"].rolling(nma * 3, min_periods=nma).max() - 1).values
                    for k in ((3, 5) if tf == "D" else (2, 3)):
                        simulate(g, k, tf, ma200, dd, rows, t)
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:100]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(rows)} operaciones · {time.time() - t0:.0f}s")
    T = pd.DataFrame(rows, columns=["ticker", "tf", "k", "entrada", "salida", "date", "R", "pct", "velas", "sobre_ma200", "dd"])
    T["date"] = pd.to_datetime(T["date"]).astype("datetime64[ns]")
    T["y"] = T["date"].dt.year
    M = pd.concat(mon).rename_axis("date").reset_index()
    br = M.groupby(M["date"].dt.to_period("M"))["a"].mean()
    T["breadth"] = T["date"].dt.to_period("M").map(br)
    os.makedirs("artefacto", exist_ok=True)
    T.to_csv("artefacto/smc_trades.csv.gz", index=False, compression="gzip", float_format="%.4g")
    res = {}
    log(f"\n{'variante':52} {'n':>7} {'acierto':>7} {'R medio':>8} {'% medio':>8} {'% mediana':>9} {'velas':>6}  años+")
    filt = {"todas": T["R"].notna(), "sobre MA200": T["sobre_ma200"], "caída ≥40%": T["dd"] <= -0.4,
            "pánico": T["breadth"] < 0.35}
    for (tf, k, en, xn), z0 in T.groupby(["tf", "k", "entrada", "salida"]):
        for fn, fm in filt.items():
            z = z0[fm.loc[z0.index].fillna(False)]
            if len(z) < 100:
                continue
            yr = z.groupby("y")["R"].mean()
            name = f"{tf} k{k} {en} {xn} · {fn}"
            d = {"n": len(z), "acierto": float((z.R > 0).mean()), "R": float(z.R.mean()), "pct": float(z.pct.mean()),
                 "pct_med": float(z.pct.median()), "velas": float(z.velas.mean()), "anos": f"{int((yr > 0).sum())}/{len(yr)}"}
            res[name] = d
    for name, d in sorted(res.items(), key=lambda x: -x[1]["R"])[:60]:
        log(f"{name:52} {d['n']:7} {d['acierto']:7.0%} {d['R']:+8.2f} {d['pct']:+8.1%} {d['pct_med']:+9.1%} {d['velas']:6.0f}  {d['anos']}")
    log("\n— peores (para comparar) —")
    for name, d in sorted(res.items(), key=lambda x: x[1]["R"])[:10]:
        log(f"{name:52} {d['n']:7} {d['acierto']:7.0%} {d['R']:+8.2f} {d['pct']:+8.1%} {d['pct_med']:+9.1%} {d['velas']:6.0f}  {d['anos']}")
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, f, ensure_ascii=False)


if __name__ == "__main__":
    run()

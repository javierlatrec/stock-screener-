"""
cipher_lab.py — Market Cipher B (onda de Money Flow + WaveTrend) y ASH (histograma) a fondo
=========================================================================================
MONEY FLOW del Cipher B (VuManChu): mf = SMA(((cierre − apertura)/(máximo − mínimo))·150, 60) − 2,5
  verde (>0) = entra dinero; roja (<0) = sale. Variantes de periodo 60 (estándar) y 30.
WAVETREND: puntos verdes de sobreventa (wt2 ≤ −53 / −40) y divergencias.
ASH (Absolute Strength Histogram): toros vs osos con 3 métodos (RSI, Estocástico, ADX), longitudes 9/14/20,
  suavizado 3/6, media SMA o EMA. Histograma verde = toros > osos; "verde fuerte" = toros > 1,15·osos y subiendo.
Pruebas (diario, semanal, mensual):
  · cada señal sola y en combinación (onda MF cruza a verde + ASH verde, punto Cipher + MF cruza, etc.)
  · como SISTEMA: entrar con la señal y salir con ASH rojo / MF rojo / divergencia / ambos / mantener 24 meses
Uso: QUICK=0 python cipher_lab.py · TEST=1
"""
import json
import os
import time
import zlib

import numpy as np
import pandas as pd

import blai5_lab as B5
import indicator_lab as IL
import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "cipher2_bt.json")


def log(*a):
    print(*a, flush=True)


def ma(x, n, kind):
    return x.ewm(span=n, adjust=False).mean() if kind == "ema" else x.rolling(n, min_periods=n).mean()


def ash(g, method="rsi", n=9, s=6, kind="sma"):
    c, h, l = g["c"], g["h"], g["l"]
    if method == "rsi":
        d = c.diff()
        bulls, bears = 0.5 * (d.abs() + d), 0.5 * (d.abs() - d)
    elif method == "stoch":
        bulls, bears = c - l.rolling(n).min(), h.rolling(n).max() - c
    else:  # adx
        dh, dl = h.diff(), l.shift() - l
        bulls, bears = 0.5 * (dh.abs() + dh), 0.5 * (dl.abs() + dl)
    sb, sr = ma(ma(bulls, n, kind), s, kind), ma(ma(bears, n, kind), s, kind)
    return sb, sr


def money_flow(g, period=60):
    rng = (g["h"] - g["l"]).replace(0, np.nan)
    return (((g["c"] - g["o"]) / rng) * 150).fillna(0).rolling(period, min_periods=period // 2).mean() - 2.5


def signals(g, tf):
    c, h = g["c"], g["h"]
    cu, cd, rec = IL.cross_up, IL.cross_dn, IL.recent
    z = pd.Series(0.0, index=g.index)
    N = {"M": 3, "W": 6, "D": 10}[tf]
    S, X = {}, {}
    # ── ASH: todas las configuraciones
    for meth in ("rsi", "stoch", "adx"):
        for n, s in ((9, 3), (9, 6), (14, 6), (20, 6)):
            for kind in ("sma", "ema"):
                sb, sr = ash(g, meth, n, s, kind)
                hist = sb - sr
                tag = f"{meth}_{n}_{s}_{kind}"
                S[f"b_ash_{tag}"] = cu(hist, z)
                if (meth, n, s, kind) == ("rsi", 9, 6, "sma"):
                    strong = (sb > 1.15 * sr) & (hist > hist.shift())
                    S["b_ash_fuerte"] = strong & ~strong.shift(1, fill_value=False)
                    X["ash_rojo"] = cd(hist, z)
                    ash_green = hist > 0
                    ash_up = cu(hist, z)
    # ── Money Flow del Cipher
    mf = money_flow(g, 60)
    mf30 = money_flow(g, 30)
    low_mf = rec(mf < mf.rolling(100 if tf != "M" else 36, min_periods=12).quantile(0.15), 2 * N)
    S["b_mf_cruza0"] = cu(mf, z)
    S["b_mf30_cruza0"] = cu(mf30, z)
    S["b_mf_cruza0_suelo"] = cu(mf, z) & low_mf
    S["b_mf_gira"] = (mf < 0) & (mf > mf.shift()) & (mf.shift() <= mf.shift(2)) & low_mf
    X["mf_rojo"] = cd(mf, z)
    # ── WaveTrend
    wt1, wt2 = L.wavetrend(g)
    dot = cu(wt1, wt2)
    dot53, dot40 = dot & (wt2 <= -53), dot & (wt2 <= -40)
    S["b_wt_53"], S["b_wt_40"] = dot53, dot40
    X["wt_div"] = pd.Series(L.bear_div(wt1, h), index=g.index)
    # ── combinaciones
    S["cb_mf0+ash"] = rec(cu(mf, z), N) & ash_up                       # dinero entra y luego ASH se pone verde
    S["cb_ash+mf0"] = rec(ash_up, N) & cu(mf, z)
    S["cb_mfverde+ash"] = (mf > 0) & ash_up
    S["cb_dot+mf0"] = rec(dot40, 2 * N) & cu(mf, z)
    S["cb_dot+ash"] = rec(dot40, N) & ash_up
    S["cb_dot+mfgira+ash"] = rec(dot40, 2 * N) & rec(S["b_mf_gira"], N) & ash_up
    S["cb_mfsuelo+ash_fuerte"] = low_mf & S["b_ash_fuerte"]
    S["cb_dot+ash_fuerte"] = rec(dot40, 2 * N) & S["b_ash_fuerte"]
    S["cb_mf0+ash_fuerte"] = rec(cu(mf, z), N) & S["b_ash_fuerte"]
    X["ash_y_mf_rojo"] = (~ash_green) & (mf < 0) & ~((~ash_green.shift(1, fill_value=True)) & (mf.shift() < 0))
    D = pd.DataFrame(S, index=g.index).fillna(False).astype(bool)
    Xd = pd.DataFrame(X, index=g.index).fillna(False).astype(bool)
    return D, Xd


SYS_ENTRIES = ["b_ash_fuerte", "b_mf_cruza0", "cb_mf0+ash", "cb_dot+mf0", "cb_dot+ash", "cb_mf0+ash_fuerte",
               "b_ash_rsi_9_6_sma", "b_wt_40"]


def systems(g, D, Xd, tf, t, rows):
    c = g["c"].values
    n = len(c)
    H = {"M": 24, "W": 104, "D": 504}[tf]
    nx = {}
    for xn in Xd.columns:
        f = Xd[xn].values
        arr = np.full(n + 1, n, dtype=int)
        for i in range(n - 1, -1, -1):
            arr[i] = i if f[i] else arr[i + 1]
        nx[xn] = arr
    rng = np.random.default_rng(zlib.crc32((t + tf).encode()))
    ent = {e: np.where(D[e].values)[0] for e in SYS_ENTRIES}
    nr = max(len(ent["cb_mf0+ash"]), 3)
    ent["azar"] = np.sort(rng.choice(np.arange(30, max(n - 2, 31)), size=min(nr, max(n - 32, 1)), replace=False))
    for en, idx in ent.items():
        last = {x: -1 for x in list(Xd.columns) + ["mantener"]}
        for i in idx:
            if i + 3 >= n:
                continue
            for xn in list(Xd.columns) + ["mantener"]:
                if i <= last[xn]:
                    continue
                j = min(i + H, n - 1) if xn == "mantener" else min(nx[xn][i + 1], i + H, n - 1)
                r = c[j] / c[i] - 1
                bh = c[min(i + H, n - 1)] / c[i] - 1
                rows.append((t, tf, en, xn, g.index[i], r, j - i, bh))
                last[xn] = j


def per_ticker(t, df, rows):
    out = {}
    for tf, rule in (("M", "ME"), ("W", "W-FRI"), ("D", None)):
        g = (pd.DataFrame({"o": df["Open"], "h": df["High"], "l": df["Low"], "c": df["Close"], "v": df["Volume"]})
             if rule is None else L.bars(df, rule))
        if len(g) < {"M": 40, "W": 150, "D": 600}[tf]:
            continue
        D, Xd = signals(g, tf)
        O = IL.outcomes(g, tf)[["c", "r12", "r24", "max24", "min24", "dd3y", "dvol"]]
        if tf == "D":
            O["dvol"] = O["dvol"].rolling(20).mean()
        ok = (O["c"] >= 1) & (O["dvol"] >= 5e5)
        if ok.iloc[-260:].mean() > 0.5:
            systems(g, D, Xd, tf, t, rows)
        Xx = pd.concat([O, D], axis=1)
        Xx["ticker"] = t
        Xx = Xx[ok & D.any(axis=1)]
        if tf == "D":
            Xx = Xx[Xx["dd3y"] <= -0.3]
        for col in D.columns:
            Xx[col] = Xx[col].astype("int8")
        out[tf] = Xx
    return out


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    P = {"M": [], "W": [], "D": []}
    rows, mon = [], []
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = IL.fake_prices() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                m = L.bars(df, "ME")["c"]
                mon.append(pd.DataFrame({"t": t, "a": m > m.rolling(10).mean()}))
                for k, v in per_ticker(t, df, rows).items():
                    P[k].append(v)
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:100]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(rows)} operaciones · {time.time() - t0:.0f}s")
    M = pd.concat(mon).rename_axis("date").reset_index()
    br = M.groupby(pd.to_datetime(M["date"]).dt.to_period("M"))["a"].mean()
    ff = None
    try:
        import rockets_research as RR
        ff = RR.fund_features()
    except Exception as e:
        log(f"⚠️ sin negocio: {e}")
    os.makedirs("artefacto", exist_ok=True)
    res = {"senales": {}, "sistemas": {}}
    for tf in ("M", "W", "D"):
        if P[tf]:
            E = pd.concat(P[tf]).rename_axis("date").reset_index()
            E.to_csv(f"artefacto/cipher_eventos_{tf}.csv.gz", index=False, compression="gzip", float_format="%.4g")
            res["senales"][tf] = B5.summary(E, tf, br, ff)
            del E
    T = pd.DataFrame(rows, columns=["ticker", "tf", "entrada", "salida", "date", "r", "velas", "bh"])
    T.to_csv("artefacto/cipher_sistemas.csv.gz", index=False, compression="gzip", float_format="%.4g")
    T["y"] = pd.to_datetime(T["date"]).dt.year
    per_year = {"M": 12, "W": 52, "D": 252}
    log("\n══ SISTEMAS: entrar con la señal, salir con… (r = rentabilidad por operación; anual ≈ r por año invertido) ══")
    for (tf, en, xn), z in T.groupby(["tf", "entrada", "salida"]):
        if len(z) < 100:
            continue
        yrs = z["velas"].sum() / per_year[tf]
        ann = float(np.exp(np.log1p(z["r"].clip(-0.99, 20)).sum() / yrs) - 1) if yrs > 0 else np.nan
        yr = z.groupby("y")["r"].mean()
        d = {"n": len(z), "acierto": float((z.r > 0).mean()), "media": float(z.r.mean()), "mediana": float(z.r.median()),
             "velas": float(z.velas.mean()), "anual_invertido": ann, "anos": f"{int((yr > 0).sum())}/{len(yr)}",
             "mantener_media": float(z.bh.mean())}
        res["sistemas"][f"{tf} · {en} → {xn}"] = d
    for tf in ("M", "W", "D"):
        ks = [k for k in res["sistemas"] if k.startswith(tf + " ")]
        ks = sorted(ks, key=lambda k: -res["sistemas"][k]["anual_invertido"])
        log(f"\n── {tf} ──")
        for k in ks[:25] + [k for k in ks if "azar" in k]:
            d = res["sistemas"][k]
            log(f"   {k:44} n {d['n']:6} acierto {d['acierto']:4.0%} media {d['media']:+6.1%} mediana {d['mediana']:+6.1%} "
                f"velas {d['velas']:5.1f} · anual invertido {d['anual_invertido']:+6.1%} · años {d['anos']}")
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, f, ensure_ascii=False, default=float)


if __name__ == "__main__":
    run()

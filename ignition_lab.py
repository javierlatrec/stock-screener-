"""
ignition_lab.py — Sistema IGNICIÓN: entrar cuando una acción "explota" tras su base y aguantar hasta que se gira
==============================================================================================================
Patrón visto en ASTS, RKLB, PLTR, APP, HOOD, SMCI, CELH, MSTR:
  BASE (meses plana tras caer) → IGNICIÓN (pico de volumen Koncorde, Money Flow a verde, WaveTrend cruza 0,
  marrón del Koncorde sobre su media, WAE explota) → SUBIDA (todo se mantiene) → TECHO (marrón cruza bajo su media,
  WAE pasa a rojo).
Piezas por vela (diario D, semanal W, mensual M):
  kk_spike  pico de volumen del Koncorde (verde o azul en su máximo de 2 años y > 50)
  mf_up     onda Money Flow del Cipher cruza a verde
  wt_up     WaveTrend cruza por encima de 0
  mar_up    marrón del Koncorde por encima de su media (y cruce)
  wae_up    WAE (Waddah Attar, LazyBear 20/40/150, BB 20·2, zona muerta 100·3,7): barra verde > línea de explosión
            > zona muerta, y creciendo
ENTRADAS (cada temporalidad): cada pieza sola, IGN3 (≥3 piezas en las últimas N velas, contando la de hoy) e IGN4,
  con y sin BASE previa (caída ≥ 50% desde máximos de 3 años en los últimos 2 años).
SALIDAS: marrón cruza bajo su media (misma temporalidad o MENSUAL), primera barra roja del WAE, Money Flow a rojo,
  cierre bajo la media (10 meses / 40 semanas / 200 días), y mantener 24 meses. Referencia: entrada al azar.
Guarda en el repo: data/ignicion_bt.json y data/ignicion_ops.csv.gz (todas las operaciones).
Uso: QUICK=0 python ignition_lab.py · TEST=1
"""
import json
import os
import time
import zlib

import numpy as np
import pandas as pd

import cipher_lab as CL
import indicator_lab as IL
import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "ignicion_bt.json")
OPS = os.path.join("data", "ignicion_ops.csv.gz")
H = {"M": 24, "W": 104, "D": 504}           # horizonte máximo (24 meses)
NREC = {"M": 3, "W": 8, "D": 30}            # ventana de "piezas recientes"
MA = {"M": 10, "W": 40, "D": 200}


def log(*a):
    print(*a, flush=True)


def wae(g, fast=20, slow=40, sens=150, ch=20, mult=2.0):
    c = g["c"]
    m = c.ewm(span=fast, adjust=False).mean() - c.ewm(span=slow, adjust=False).mean()
    t1 = (m - m.shift()) * sens
    ma, sd = c.rolling(ch).mean(), c.rolling(ch).std(ddof=0)
    e1 = (ma + mult * sd) - (ma - mult * sd)
    up, dn = t1.clip(lower=0), (-t1).clip(lower=0)
    dead = IL.rma(IL.true_range(g), 100) * 3.7
    boom = (up > e1) & (e1 > dead) & (up > up.shift())
    red = (dn > 0) & (up.shift() > 0)                       # primera barra roja tras verdes
    return boom.fillna(False), red.fillna(False)


def pieces(g, tf):
    c = g["c"]
    z = pd.Series(0.0, index=g.index)
    mar, med, ver, az = IL.konkorde(g)
    lb = {"M": 24, "W": 104, "D": 504}[tf]
    spike_v = (ver - mar) >= (ver - mar).rolling(lb, min_periods=lb // 4).max().shift().fillna(np.inf)
    spike_a = az >= az.rolling(lb, min_periods=lb // 4).max().shift().fillna(np.inf)
    kk_spike = ((spike_v & ((ver - mar) > 50)) | (spike_a & (az > 50))).fillna(False)
    mf = CL.money_flow(g, 60 if tf != "M" else 30)
    wt1, wt2 = L.wavetrend(g)
    boom, wred = wae(g)
    P = pd.DataFrame({
        "kk_spike": kk_spike,
        "mf_up": IL.cross_up(mf, z),
        "wt_up": IL.cross_up(wt1, z),
        "mar_up": IL.cross_up(mar, med),
        "wae_up": boom & ~boom.shift(1, fill_value=False),
    }, index=g.index).fillna(False)
    X = pd.DataFrame({
        "x_mar": IL.cross_dn(mar, med),
        "x_wae": wred,
        "x_mf": IL.cross_dn(mf, z),
        "x_ma": IL.cross_dn(c, c.rolling(MA[tf]).mean()),
    }, index=g.index).fillna(False)
    state = pd.DataFrame({"mar_above": (mar > med).fillna(False)}, index=g.index)
    return P, X, state


def entries(g, tf, P, state):
    n = NREC[tf]
    R = {k: IL.recent(v, n) for k, v in P.items()}
    cnt = sum(r.astype(int) for r in R.values())
    above_ma = g["c"] > g["c"].rolling(MA[tf]).mean()
    trig = P.any(axis=1)
    k = {"M": 1, "W": 4.35, "D": 21}[tf]
    hi3 = g["h"].rolling(int(36 * k), min_periods=int(12 * k)).max()
    dd = g["c"] / hi3 - 1
    base = IL.recent(dd <= -0.5, int(24 * k))                # cayó ≥50% en algún momento de los últimos 2 años
    E = {}
    for name, s in P.items():
        E[f"{name}"] = s & above_ma
    ign3 = (cnt >= 3) & trig & above_ma & state["mar_above"]
    ign4 = (cnt >= 4) & trig & above_ma & state["mar_above"]
    E["IGN3"], E["IGN4"] = ign3, ign4
    E["IGN3_base"], E["IGN4_base"] = ign3 & base, ign4 & base
    E["IGN3_spike"] = ign3 & R["kk_spike"]
    E["IGN3_spike_base"] = ign3 & R["kk_spike"] & base
    for k_, v in E.items():                                  # solo la primera señal en 6 meses
        v = v.fillna(False)
        prev = v.astype(float).shift().rolling({"M": 6, "W": 26, "D": 126}[tf], min_periods=1).max().fillna(0) > 0
        E[k_] = v & ~prev
    return pd.DataFrame(E, index=g.index), dd


def simulate(t, tf, g, E, X, xm_map, dd, rows):
    c = g["c"].values
    n = len(c)
    exits = {k: X[k].values for k in X.columns}
    if xm_map is not None:
        exits["x_mar_M"] = xm_map
    nxt = {}
    for k, f in exits.items():
        arr = np.full(n + 1, n, dtype=int)
        for i in range(n - 1, -1, -1):
            arr[i] = i if f[i] else arr[i + 1]
        nxt[k] = arr
    rng = np.random.default_rng(zlib.crc32((t + tf).encode()))
    ents = {k: np.where(E[k].values)[0] for k in E.columns}
    nr = max(len(ents.get("IGN3", [])), 2)
    ents["AZAR"] = np.sort(rng.choice(np.arange(60, max(n - 2, 61)), size=min(nr, max(n - 62, 1)), replace=False))
    for en, idx in ents.items():
        for i in idx:
            if i + 2 >= n or c[i] < 1:
                continue
            mx = np.nanmax(c[i:min(i + H[tf], n - 1) + 1]) / c[i] - 1
            for xn in list(exits) + ["hold24"]:
                if xn == "hold24":
                    j = min(i + H[tf], n - 1)
                else:
                    j = min(nxt[xn][i + 1], i + H[tf] * 2, n - 1)     # máximo 4 años
                rows.append((t, tf, en, xn, g.index[i], round(c[j] / c[i] - 1, 4), j - i, round(mx, 3),
                             round(float(dd.iloc[i]), 3) if not np.isnan(dd.iloc[i]) else np.nan,
                             int(j == n - 1)))


def per_ticker(t, df, rows, starts):
    dfd = pd.DataFrame({"o": df["Open"], "h": df["High"], "l": df["Low"], "c": df["Close"], "v": df["Volume"]})
    dvol = (dfd["c"] * dfd["v"]).rolling(20).mean()
    if dvol.iloc[-500:].median() < 1e6:
        return
    gm = L.bars(df, "ME")
    if len(gm) < 36:
        return
    Pm, Xm, Sm = pieces(gm, "M")
    xm = Xm["x_mar"]
    xm_known = xm.copy()
    xm_known.index = xm_known.index + pd.Timedelta(days=1)    # se conoce al cerrar el mes
    for tf in ("M", "W", "D"):
        g = gm if tf == "M" else (dfd if tf == "D" else L.bars(df, "W-FRI"))
        if len(g) < {"M": 36, "W": 156, "D": 750}[tf]:
            continue
        P, X, S = (Pm, Xm, Sm) if tf == "M" else pieces(g, tf)
        E, dd = entries(g, tf, P, S)
        xmap = None
        if tf != "M":
            # salida mensual vista desde W/D: la vela en la que ya se conoce un cruce bajista mensual
            idx = pd.DatetimeIndex(g.index)
            flags = pd.Series(False, index=idx)
            for d in xm_known[xm_known].index:
                pos = idx.searchsorted(d)
                if pos < len(idx):
                    flags.iloc[pos] = True
            xmap = flags.values
        simulate(t, tf, g, E, X, xmap, dd, rows)
        if t in IL.WATCH and tf in ("W", "M"):
            for k in ("IGN3", "IGN3_spike", "IGN4"):
                for d in E.index[E[k].values]:
                    starts.append((t, tf, k, str(pd.Timestamp(d).date())))


def summarize(T):
    T["y"] = pd.to_datetime(T["date"]).dt.year
    per = {"M": 12, "W": 52, "D": 252}
    res = {}
    for (tf, en, xn), z in T.groupby(["tf", "entrada", "salida"]):
        if len(z) < 50:
            continue
        yrs = z["velas"].sum() / per[tf]
        ann = float(np.exp(np.log1p(z["r"].clip(-0.99, 50)).sum() / yrs) - 1) if yrs > 0 else np.nan
        yr = z.groupby("y")["r"].median()
        res[f"{tf}|{en}|{xn}"] = {"n": len(z), "acierto": float((z.r > 0).mean()), "media": float(z.r.clip(-1, 20).mean()),
                                  "mediana": float(z.r.median()), "x3": float((z.r >= 2).mean()),
                                  "pierde40": float((z.r <= -0.4).mean()), "meses": float(z.velas.mean() * 12 / per[tf]),
                                  "anual_invertido": ann, "anos": f"{int((yr > 0).sum())}/{len(yr)}",
                                  "captura_max": float((z.r / z.maxr.replace(0, np.nan)).clip(-2, 1).median())}
    for tf in ("M", "W", "D"):
        log(f"\n════ {tf} — mejores combinaciones entrada → salida (ordenadas por rentabilidad anual mientras invertido) ════")
        ks = sorted([k for k in res if k.startswith(tf + "|")], key=lambda k: -res[k]["anual_invertido"])
        for k in ks[:30]:
            d = res[k]
            log(f"   {k[2:]:34} n {d['n']:6} acierto {d['acierto']:4.0%} mediana {d['mediana']:+6.0%} media {d['media']:+6.0%} "
                f"×3 {d['x3']:4.0%} pierde40 {d['pierde40']:4.0%} meses {d['meses']:4.1f} · anual {d['anual_invertido']:+6.1%} · años {d['anos']}")
        log("   — referencia AZAR —")
        for k in [k for k in ks if "|AZAR|" in k]:
            d = res[k]
            log(f"   {k[2:]:34} n {d['n']:6} acierto {d['acierto']:4.0%} mediana {d['mediana']:+6.0%} media {d['media']:+6.0%} "
                f"meses {d['meses']:4.1f} · anual {d['anual_invertido']:+6.1%} · años {d['anos']}")
    return res


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(set(t for t, m in mk.items() if m == "Acciones") | set(IL.WATCH))
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    rows, starts = [], []
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = IL.fake_prices() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                per_ticker(t, df, rows, starts)
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:100]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(rows)} operaciones · {time.time() - t0:.0f}s")
    T = pd.DataFrame(rows, columns=["ticker", "tf", "entrada", "salida", "date", "r", "velas", "maxr", "dd", "abierta"])
    os.makedirs("data", exist_ok=True)
    T.to_csv(OPS, index=False, compression="gzip")
    log(f"✅ {OPS}: {len(T)} filas · {os.path.getsize(OPS) / 1e6:.1f} MB")
    res = summarize(T)
    log("\n════ Señales IGNICIÓN en las acciones vigiladas ════")
    S = pd.DataFrame(starts, columns=["t", "tf", "k", "d"])
    for t in IL.WATCH:
        z = S[S.t == t]
        if len(z):
            log(f"  {t:5} " + " · ".join(f"{tf}/{k}: {', '.join(g.d.tolist()[-5:])}" for (tf, k), g in z.groupby(['tf', 'k'])))
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res,
                   "vigiladas": S.to_dict("records")}, f, ensure_ascii=False, default=float)


if __name__ == "__main__":
    run()

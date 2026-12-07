"""
catalyst_lab.py — ¿Qué hace arrancar a una acción hundida? (catalizadores)
==========================================================================
En acciones hundidas (−60% o más desde su máximo de 3 años) busca días de CATALIZADOR:
  · salto de precio (≥ +10% / +15% / +25% en el día) con volumen ≥ 2× / 3× / 5× su media de 50 días
    (casi siempre son resultados o noticias)
  · si el salto AGUANTA: 5 y 20 días después sigue por encima del mínimo del día del salto
  · si es el PRIMER salto grande en 12 meses
Compara con un día cualquiera de esas mismas acciones hundidas.
Resultado de cada evento: máximo, cierre y mínimo a 12 y 24 meses.
Guarda data/catalyst_events.csv.gz (todos los eventos, para analizar en local) y data/catalyst_bt.json.
Uso: QUICK=0 python catalyst_lab.py · TEST=1 (datos falsos)
"""
import json
import os
import time
import zlib

import numpy as np
import pandas as pd

import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "catalyst_bt.json")
EV = os.path.join("data", "catalyst_events.csv.gz")


def log(*a):
    print(*a, flush=True)


def events(t, df):
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    n = len(c)
    if n < 300:
        return None
    ret = c / c.shift() - 1
    vavg = v.rolling(50, min_periods=30).mean().shift()
    vr = v / vavg.replace(0, np.nan)
    hi3 = h.rolling(756, min_periods=120).max()
    dd = c / hi3 - 1
    lo1 = l.rolling(252, min_periods=60).min()
    from_low = c / lo1 - 1
    dvol = (c * v).rolling(20).mean()
    ma200 = c.rolling(200, min_periods=150).mean()
    # resultados futuros (desde el cierre del día)
    def fmax(k):
        return h[::-1].rolling(k, min_periods=1).max()[::-1].shift(-1) / c - 1

    def fmin(k):
        return l[::-1].rolling(k, min_periods=1).min()[::-1].shift(-1) / c - 1
    gap_low = l
    hold5 = (l[::-1].rolling(5, min_periods=1).min()[::-1].shift(-1) >= gap_low * 0.98)
    hold20 = (c.shift(-20) >= gap_low)
    # entrada CONFIRMADA: 20 días después, si aguantó
    c20 = c.shift(-20)
    big = (ret >= 0.10) & (vr >= 2)
    prev_big = big.astype(float).shift().rolling(252, min_periods=1).max().fillna(0).astype(bool)
    crashed = dd <= -0.6
    rng = np.random.default_rng(zlib.crc32(t.encode()))
    rand = pd.Series(rng.random(n) < 0.02, index=c.index)     # 2% de días al azar (para comparar)
    keep = crashed & (big | rand) & (dvol >= 5e5) & (c >= 1)
    if not keep.any():
        return None
    E = pd.DataFrame({
        "ticker": t, "c": c, "ret": ret, "vr": vr, "dd3y": dd, "from_low": from_low, "dvol": dvol,
        "above200": c > ma200, "big": big, "rand": rand, "first12": big & ~prev_big,
        "hold5": hold5, "hold20": hold20,
        "max12": fmax(252), "max24": fmax(504), "min24": fmin(504),
        "r12": c.shift(-252) / c - 1, "r24": c.shift(-504) / c - 1,
        "r24_conf": c.shift(-524) / c20 - 1, "max24_conf": (h[::-1].rolling(504, min_periods=1).max()[::-1]
                                                         .shift(-21) / c20 - 1),
        "min24_conf": (l[::-1].rolling(504, min_periods=1).min()[::-1].shift(-21) / c20 - 1),
        "first_date": df.index[0],
    })[keep]
    E.index.name = "date"
    return E.reset_index()


def fake():
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2009-01-01", "2026-11-30")
    out = {}
    for k in range(30):
        r = rng.normal(-0.0005, 0.045, len(idx))
        r[rng.random(len(idx)) < 0.004] += 0.2
        c = 50 * np.exp(np.cumsum(r))
        out[f"F{k}"] = pd.DataFrame({"Open": c, "High": c * 1.03, "Low": c * 0.97, "Close": c,
                                     "Volume": rng.integers(1e5, 1e7, len(idx)) * (1 + 4 * (r > 0.1))}, index=idx)
    return out


def summary(E):
    E = E[E["r24"].notna()].copy()
    E["y"] = pd.to_datetime(E["date"]).dt.year
    res = {}

    def st(m, name, conf=False):
        z = E[m]
        if conf:
            z = z[z["r24_conf"].notna()]
            r, mx, mn = z["r24_conf"], z["max24_conf"], z["min24_conf"]
        else:
            r, mx, mn = z["r24"], z["max24"], z["min24"]
        if len(z) < 30:
            return
        yr = r.groupby(z["y"]).median()
        d = {"n": len(z), "x2": float((mx >= 1).mean()), "x3": float((mx >= 2).mean()), "med24": float(r.median()),
             "media24": float(r.clip(-1, 10).mean()), "hunde40": float((mn <= -0.4).mean()),
             "anos": f"{int((yr > 0).sum())}/{len(yr)}"}
        res[name] = d
        log(f"{name:58} n {d['n']:6} ×2 {d['x2']:4.0%} ×3 {d['x3']:4.0%} med24 {d['med24']:+5.0%} "
            f"media {d['media24']:+5.0%} hunde40 {d['hunde40']:4.0%} años {d['anos']}")
    log("\n══ Acciones hundidas −60%: ¿qué pasa tras un catalizador? ══")
    st(E["rand"], "Día cualquiera (referencia)")
    for rmin, vmin in ((0.10, 2), (0.15, 3), (0.25, 3), (0.25, 5)):
        m = E["big"] & (E["ret"] >= rmin) & (E["vr"] >= vmin)
        st(m, f"Salto ≥{rmin:.0%} con volumen ≥{vmin}×")
        st(m & E["first12"], f"   … primer salto en 12 meses")
        st(m & E["hold20"], f"   … y aguanta 20 días (entrada día 0)")
        st(m & E["hold20"], f"   … y aguanta 20 días (entrada día 20)", conf=True)
        st(m & E["first12"] & E["hold20"], f"   … primero + aguanta (entrada día 20)", conf=True)
        st(m & E["above200"], f"   … y ya sobre la media de 200")
        st(m & (E["from_low"] <= 1), f"   … a menos de ×2 del mínimo")
    return res


def run():
    if os.environ.get("TEST") == "1":
        batches, src = [None], "test"
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    parts = []
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = fake() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                e = events(t, df)
                if e is not None:
                    parts.append(e)
            except Exception as ex:
                log(f"   ⚠️ {t}: {str(ex)[:80]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {time.time() - t0:.0f}s")
    E = pd.concat(parts, ignore_index=True)
    E["date"] = pd.to_datetime(E["date"]).astype("datetime64[ns]")
    os.makedirs("data", exist_ok=True)
    E.to_csv(EV, index=False, compression="gzip", float_format="%.4g")
    log(f"✅ {EV}: {len(E)} eventos · {os.path.getsize(EV) / 1e6:.1f} MB")
    res = summary(E)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, f, ensure_ascii=False)


if __name__ == "__main__":
    run()

"""
scalp_lab.py — Pullback a favor de tendencia: Supertrend del marco mayor + WaveTrend (puntos del Market Liberator)
=======================================================================================================
Corto: Supertrend del marco mayor bajista + el precio ha rebotado hasta la EMA 20 en las últimas 8 velas
       + el WaveTrend cruza a la baja estando por encima de un umbral (0 ó 40). Largo al revés.
Stop a 1,5 ATR = 1 R (el 1 % de la cuenta). Prueba: umbral del WaveTrend (0/20/40), filtro ADX del marco mayor,
entrar directa o al romper la vela de la señal, y salida con objetivo fijo o cobrando el 50 % en 1/1,5/2 R y dejando
correr el resto (break-even + Supertrend del marco mayor hasta que la tendencia se gira).
Si stop y objetivo caen en la misma vela, cuenta el stop (conservador).
Comisión + deslizamiento: 0,07 % por lado (0,14 % ida y vuelta, como futuros con orden a mercado).

Datos: velas de 15 min de Binance (data.binance.vision, ficheros mensuales públicos) 2021→ hoy;
1h y 4h se construyen a partir de ellas. Tendencia: 15m→1h, 1h→4h, 4h→1d.
Separa ENTRENO (2021-2024) y PRUEBA (2025→): solo vale lo que funcione en las dos.
Guarda data/scalp_lab.json. TEST=1 usa datos inventados.
"""
import io
import itertools
import json
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]
DESDE = "2021-01"
CORTE = pd.Timestamp("2025-01-01")
COSTE = 0.0007          # por lado
OUT = os.path.join("data", "scalp_lab.json")
TFS = {"15m": ("15min", "1h"), "1h": ("1h", "4h"), "4h": ("4h", "1D")}


def log(*a):
    print(*a, flush=True)


# ─── datos ───────────────────────────────────────────────────────────
def bajar(sym, iv="15m", desde=None):
    import requests
    meses = pd.period_range(desde or DESDE, pd.Timestamp.now("UTC").tz_localize(None).to_period("M") - 1, freq="M")

    def uno(m):
        url = f"https://data.binance.vision/data/spot/monthly/klines/{sym}/{iv}/{sym}-{iv}-{m}.zip"
        for _ in range(3):
            try:
                r = requests.get(url, timeout=60)
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                z = zipfile.ZipFile(io.BytesIO(r.content))
                df = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=range(6))
                return df
            except Exception:
                time.sleep(2)
        return None
    with ThreadPoolExecutor(8) as ex:
        parts = [p for p in ex.map(uno, [str(m) for m in meses]) if p is not None]
    if not parts:
        return None
    df = pd.concat(parts)
    df = df[pd.to_numeric(df[0], errors="coerce").notna()]
    ts = df[0].astype("int64")
    ts = np.where(ts > 1e14, ts // 1000, ts)            # desde 2025 Binance da microsegundos
    out = pd.DataFrame({"o": df[1].astype(float).values, "h": df[2].astype(float).values, "l": df[3].astype(float).values,
                        "c": df[4].astype(float).values, "v": df[5].astype(float).values},
                       index=pd.to_datetime(ts, unit="ms"))
    return out[~out.index.duplicated()].sort_index()


def falsos():
    rng = np.random.default_rng(3)
    idx = pd.date_range("2021-01-01", "2026-06-01", freq="15min")
    out = {}
    for s in SYMS[:3]:
        r = rng.standard_t(4, len(idx)) * 0.003 + np.sin(np.arange(len(idx)) / 3000) * float(os.environ.get("DERIVA", "0.0004"))
        c = 100 * np.exp(np.cumsum(r))
        o = np.r_[c[0], c[:-1]]
        sp = np.abs(rng.normal(0, 0.002, len(idx))) * c
        out[s] = pd.DataFrame({"o": o, "h": np.maximum(o, c) + sp, "l": np.minimum(o, c) - sp, "c": c, "v": 1.0}, index=idx)
    return out


def velas(df, rule):
    if rule == "15min":
        return df
    g = df.resample(rule, label="left", closed="left").agg({"o": "first", "h": "max", "l": "min", "c": "last", "v": "sum"})
    return g.dropna()


# ─── indicadores ─────────────────────────────────────────────────────
def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values


def atr(g, n):
    h, l, c = g["h"].values, g["l"].values, g["c"].values
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    return pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().values      # RMA como TradingView


def supertrend(g, n=10, f=3.0):
    h, l, c = g["h"].values, g["l"].values, g["c"].values
    a = atr(g, n)
    hl2 = (h + l) / 2
    up, dn = hl2 - f * a, hl2 + f * a
    fu, fd = up.copy(), dn.copy()
    d = np.ones(len(c))          # 1 alcista, -1 bajista
    for i in range(1, len(c)):
        fu[i] = up[i] if (up[i] > fu[i - 1] or c[i - 1] < fu[i - 1]) else fu[i - 1]
        fd[i] = dn[i] if (dn[i] < fd[i - 1] or c[i - 1] > fd[i - 1]) else fd[i - 1]
        if d[i - 1] == -1 and c[i] > fd[i - 1]:
            d[i] = 1
        elif d[i - 1] == 1 and c[i] < fu[i - 1]:
            d[i] = -1
        else:
            d[i] = d[i - 1]
    return d, np.where(d == 1, fu, fd)


def adx(g, n=14):
    h, l = g["h"].values, g["l"].values
    up, dn = np.r_[0, np.diff(h)], np.r_[0, -np.diff(l)]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    a = atr(g, n)
    rma = lambda x: pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().values
    pdi, ndi = 100 * rma(pdm) / a, 100 * rma(ndm) / a
    dx = 100 * np.abs(pdi - ndi) / np.where(pdi + ndi == 0, np.nan, pdi + ndi)
    return rma(np.nan_to_num(dx))


def wavetrend(g, n1=10, n2=21):
    ap = (g["h"].values + g["l"].values + g["c"].values) / 3
    esa = ema(ap, n1)
    d = ema(np.abs(ap - esa), n1)
    ci = (ap - esa) / (0.015 * np.where(d == 0, np.nan, d))
    w1 = ema(np.nan_to_num(ci), n2)
    w2 = pd.Series(w1).rolling(4).mean().values
    return w1, w2


def preparar(df, tf):
    return preparar_reglas(df, *TFS[tf])


def preparar_reglas(df, base, alto):
    g = velas(df, base)
    G = velas(df, alto)
    dS, lS = supertrend(G)
    # tendencia de la vela mayor YA CERRADA: se aplica desde el cierre de esa vela
    H = pd.DataFrame({"d": dS, "l": lS, "adx": adx(G)}, index=G.index + pd.tseries.frequencies.to_offset(alto))
    H = H.reindex(g.index, method="ffill")
    tend, stl, adxH = H["d"].values, H["l"].values, H["adx"].values
    w1, w2 = wavetrend(g)
    e20 = ema(g["c"].values, 20)
    hh = pd.Series(g["h"].values).rolling(8).max().values
    ll = pd.Series(g["l"].values).rolling(8).min().values
    cmax = pd.Series(g["c"].values).rolling(8).max().values
    cmin = pd.Series(g["c"].values).rolling(8).min().values
    return {"g": g, "stl": stl, "adx": adxH, "cmax": cmax, "cmin": cmin, "t": tend, "w1": w1, "w2": w2, "e20": e20, "hh": hh, "ll": ll, "atr": atr(g, 14)}


# ─── simulación ──────────────────────────────────────────────────────
def simular(P, cfg):
    """cfg: thr (umbral WT), pb (retroceso), lado A/L/C, adx (0 = sin filtro), rupt (entrar al romper la vela de señal),
    sal: ("fijo", tpATR) o ("parcial", tp1R): cobra el 50 % en tp1R, el resto a break-even y sigue al Supertrend mayor.
    Stop siempre a 1,5 ATR (= 1 R = el 1 % de la cuenta)."""
    g = P["g"]
    o, h, l, c = (g[k].values for k in "ohlc")
    w1, w2, t, A, stl = P["w1"], P["w2"], P["t"], P["atr"], P["stl"]
    n = len(c)
    cx_dn = np.r_[False, (w1[1:] < w2[1:]) & (w1[:-1] >= w2[:-1])]
    cx_up = np.r_[False, (w1[1:] > w2[1:]) & (w1[:-1] <= w2[:-1])]
    thr = cfg["thr"]
    sc = (t == -1) & cx_dn & (w1 > thr)
    sl_ = (t == 1) & cx_up & (w1 < -thr)
    if cfg["pb"]:
        sc &= P["cmax"] >= P["e20"]
        sl_ &= P["cmin"] <= P["e20"]
    if cfg["adx"]:
        sc &= P["adx"] >= cfg["adx"]
        sl_ &= P["adx"] >= cfg["adx"]
    if cfg["lado"] == "L":
        sc[:] = False
    if cfg["lado"] == "C":
        sl_[:] = False
    res, libre, times = [], 30, g.index
    modo, x = cfg["sal"]
    for i in np.where(sc | sl_)[0]:
        if i < libre or i >= n - 5 or not np.isfinite(A[i]):
            continue
        lado = -1 if sc[i] else 1
        dist = 1.5 * A[i]
        if cfg["rupt"]:                       # orden stop en el mínimo/máximo de la vela de señal, 3 velas
            trig = l[i] if lado == -1 else h[i]
            k = next((k for k in range(i + 1, min(n, i + 4)) if (l[k] <= trig if lado == -1 else h[k] >= trig)), None)
            if k is None:
                continue
            e = min(o[k], trig) if lado == -1 else max(o[k], trig)
            j0 = k
        else:
            e, j0 = o[i + 1], i + 1
        stop = e - lado * dist
        tp1 = e + lado * (x * dist if modo == "parcial" else x * A[i])
        fin = min(n - 1, j0 + (48 if modo == "fijo" else 2000))
        r_tot, parte, j, cobrado = 0.0, 1.0, j0, False
        while j <= fin:
            golpe_stop = (l[j] <= stop) if lado == 1 else (h[j] >= stop)
            golpe_tp = (h[j] >= tp1) if lado == 1 else (l[j] <= tp1)
            if golpe_stop:
                r_tot += parte * lado * (stop - e) / dist
                parte = 0
                break
            if golpe_tp and not cobrado:
                if modo == "fijo":
                    r_tot += lado * (tp1 - e) / dist
                    parte = 0
                    break
                r_tot += 0.5 * lado * (tp1 - e) / dist
                parte, cobrado, stop = 0.5, True, e
            if modo == "parcial" and cobrado:
                if t[j] == -lado:                  # la tendencia mayor se ha girado: fuera al cierre
                    r_tot += parte * lado * (c[j] - e) / dist
                    parte = 0
                    break
                if np.isfinite(stl[j]):
                    stop = max(stop, stl[j]) if lado == 1 else min(stop, stl[j])
            j += 1
        if parte > 0:
            j = min(j, n - 1)
            r_tot += parte * lado * (c[j] - e) / dist
        r_net = r_tot - 2 * COSTE * e / dist          # comisiones en R
        res.append((times[i], lado, r_net * dist / e, r_net))
        libre = j + 1
    return res


def resumen(tr, desde=None, hasta=None):
    tr = [x for x in tr if (desde is None or x[0] >= desde) and (hasta is None or x[0] < hasta)]
    if len(tr) < 5:
        return {"n": len(tr)}
    R = np.array([x[3] for x in tr])
    pct = np.array([x[2] for x in tr])
    eq = np.cumprod(1 + 0.01 * np.clip(R, -3, 20))        # arriesgando el 1 % por operación
    dd = float((eq / np.maximum.accumulate(eq) - 1).min())
    gan, per = R[R > 0].sum(), -R[R < 0].sum()
    años = max((tr[-1][0] - tr[0][0]).days / 365.25, 0.25)
    # suavidad de la curva: meses positivos, Sharpe mensual y R² de la curva (1 = línea recta hacia arriba)
    m = pd.Series(R, index=pd.DatetimeIndex([x[0] for x in tr])).resample("ME").sum() * 0.01
    sh = float(m.mean() / m.std() * np.sqrt(12)) if m.std() > 0 else 0.0
    le = np.log(eq)
    r2 = float(np.corrcoef(np.arange(len(le)), le)[0, 1] ** 2) if len(le) > 2 and le.std() > 0 else 0.0
    r2 = r2 if le[-1] > 0 else -r2
    extra = {"meses_pos": round(float((m > 0).mean()), 3), "sharpe": round(sh, 2), "r2": round(r2, 3)}
    return {**extra, "n": len(tr), "por_año": round(len(tr) / años, 1), "acierto": round(float((R > 0).mean()), 3),
            "R_medio": round(float(R.mean()), 3), "pf": round(float(gan / per), 2) if per > 0 else None,
            "pct_medio": round(float(pct.mean()) * 100, 3),
            "cagr_1pct": round(float(eq[-1] ** (1 / años) - 1), 3), "maxdd_1pct": round(dd, 3)}


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        datos = falsos()
    else:
        datos = {}
        for s in SYMS:
            t0 = time.time()
            d = bajar(s)
            if d is not None:
                datos[s] = d
                log(f"{s}: {len(d)} velas de 15m {d.index[0]:%Y-%m} → {d.index[-1]:%Y-%m} ({time.time() - t0:.0f}s)")
            else:
                log(f"{s}: sin datos")
    grid = []
    for thr, adx_, rupt, lado in itertools.product([0, 20, 40], [0, 20], [False, True], ["A", "L", "C"]):
        for sal in [("fijo", 2.0), ("fijo", 3.0), ("parcial", 1.0), ("parcial", 1.5), ("parcial", 2.0)]:
            grid.append({"thr": thr, "pb": True, "adx": adx_, "rupt": rupt, "lado": lado, "sal": sal})
    res = {}
    for tf in TFS:
        P = {s: preparar(df, tf) for s, df in datos.items()}
        log(f"\n══════ {tf} (tendencia {TFS[tf][1]}) — {len(grid)} combinaciones ══════")
        filas = []
        for cfg in grid:
            tr = sorted(itertools.chain.from_iterable(simular(P[s], cfg) for s in P), key=lambda x: x[0])
            ent, prue = resumen(tr, hasta=CORTE), resumen(tr, desde=CORTE)
            por = {s: resumen(simular(P[s], cfg)) for s in P} if cfg["lado"] == "A" else None
            sal = f"cobra 50% a {cfg['sal'][1]}R y deja correr" if cfg["sal"][0] == "parcial" else f"objetivo {cfg['sal'][1]} ATR"
            nombre = f"wt>{cfg['thr']} adx{cfg['adx']} {'ruptura' if cfg['rupt'] else 'directa'} {({'A': 'ambos', 'L': 'largos', 'C': 'cortos'})[cfg['lado']]} · {sal}"
            filas.append({"nombre": nombre, "cfg": cfg, "entreno": ent, "prueba": prue, "por_moneda": por})
        # ordenadas por lo SUAVE que es la curva en entreno (Sharpe mensual), no por lo que gana
        filas.sort(key=lambda f: -(f["entreno"].get("sharpe") or -9))
        for f in filas[:12]:
            e, p = f["entreno"], f["prueba"]
            log(f"{f['nombre']:62s} ENTRENO n={e.get('n'):5d} R {e.get('R_medio', 0):+.3f} sharpe {e.get('sharpe')} meses+ {e.get('meses_pos', 0)*100:3.0f}% dd {e.get('maxdd_1pct')} "
                f"| PRUEBA n={p.get('n'):5d} R {p.get('R_medio', 0):+.3f} sharpe {p.get('sharpe')} meses+ {p.get('meses_pos', 0)*100:3.0f}% dd {p.get('maxdd_1pct')} cagr {p.get('cagr_1pct')}")
        # curva semanal de las 5 más suaves (para dibujarlas)
        for f in filas[:5]:
            tr = sorted(itertools.chain.from_iterable(simular(P[s], f["cfg"]) for s in P), key=lambda x: x[0])
            eq = pd.Series(np.cumprod(1 + 0.01 * np.clip([x[3] for x in tr], -3, 20)), index=pd.DatetimeIndex([x[0] for x in tr]))
            f["curva"] = [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in eq.resample("W").last().ffill().items()]
        buenas = [f for f in filas if (f["entreno"].get("R_medio") or -1) > 0.05 and (f["prueba"].get("R_medio") or -1) > 0.05]
        log(f"→ combinaciones que ganan en ENTRENO y en PRUEBA (R medio > 0,05 neto): {len(buenas)} de {len(filas)}")
        res[tf] = filas
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "coste_por_lado": COSTE, "monedas": list(datos), "res": res},
                  f, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT}")


if __name__ == "__main__":
    run()

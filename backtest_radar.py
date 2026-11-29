"""
backtest_radar.py — ¿Funcionan las notas del radar?
===================================================
Recalcula la nota TÉCNICA del radar (sin fundamentales: no hay histórico gratis) en fechas
pasadas, cada STEP sesiones durante ~4 años, y mide qué hizo cada activo después
(1 y 3 meses) frente al S&P 500.

Responde:
  - ¿Las notas altas de LARGO suben más que el mercado? ¿Las de CORTO bajan más?
  - ¿Qué setup funciona mejor (giro tipo CVNA, ruptura, squeeze…)?
  - ¿Qué factor aporta y cuál resta?

Salida: data/radar_backtest.json  (lo pinta dashboard.py en Ideas y en cada ficha)
Uso:    python3 backtest_radar.py     (tarda ~10-20 min; workflow semanal)
"""

import json
import os
import re
import zlib
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import radar

OUT = os.path.join(radar.DATA_DIR, "radar_backtest.json")
OBS_CSV = os.path.join(radar.DATA_DIR, "radar_bt_obs.csv.gz")   # cada caso con sus indicadores (para calibrar)
CLIP = (-0.95, 3.0)   # recorta rentabilidades imposibles (contrasplits, datos erróneos)
FEATS = ["mom12", "mom6", "mom3", "dist200", "slope200", "dd", "from_low52", "from_high52", "atr_pct", "rsi",
         "udr", "cmf", "rs6", "above200", "above50", "reclaim200", "lost200", "obv_high", "obv_low",
         "compressed", "breakout50", "breakdown50"]
PERIOD = "5y"
STEP = 20            # cada cuántas sesiones se toma una "foto"
WARMUP = 300         # sesiones necesarias antes de la primera foto
H1, H3 = 21, 63      # horizontes: 1 y 3 meses
BUCKETS = [(0, 40), (40, 50), (50, 60), (60, 70), (70, 101)]


def _bucket(s):
    for lo, hi in BUCKETS:
        if lo <= s < hi:
            return f"{lo}-{hi - 1 if hi <= 100 else 100}"
    return "?"


def _factor_keys(reasons):
    """Convierte cada motivo en una clave estable (sin números)."""
    out = []
    for t in reasons:
        k = re.sub(r"[-+]?\d+[.,]?\d*\s*%?x?", "#", t)
        out.append(k.strip())
    return out


def stats(rows, key):
    if not rows:
        return None
    r = np.array([x[key] for x in rows])
    ex = np.array([x[key + "_ex"] for x in rows])
    return {"n": int(len(r)), "avg": round(float(r.mean()), 4), "med": round(float(np.median(r)), 4),
            "hit": round(float((r > 0).mean()), 3), "excess": round(float(ex.mean()), 4),
            "beat": round(float((ex > 0).mean()), 3)}


MAX_ASSETS = 2500   # con ~6.500 activos el backtest tardaría horas: muestra fija y reproducible


def run(prices=None):
    assets = radar.load_universe()
    if len(assets) > MAX_ASSETS:
        core = [a for a in assets if not a.get("small")]
        rest = sorted([a for a in assets if a.get("small")], key=lambda a: zlib.crc32(str(a["ticker"]).encode()))
        assets = core + rest[:max(0, MAX_ASSETS - len(core))]
    by_t = {a["ticker"]: a for a in assets}
    if prices is None:
        radar.PERIOD = PERIOD
        prices = radar.download_prices(["SPY", "BTC-USD"] + [a["ticker"] for a in assets])
    spy = prices["SPY"]["Close"]
    btc = prices["BTC-USD"]["Close"] if "BTC-USD" in prices else None

    dates = spy.index[WARMUP:-H1:STEP]
    print(f"🧪 Backtest del radar · {len(prices)} activos · {len(dates)} fechas")
    obs = []
    for k, d in enumerate(dates):
        snap = []
        for t, df in prices.items():
            a = by_t.get(t)
            if a is None:
                continue
            hist = df[df.index <= d]
            if len(hist) < WARMUP or hist.index[-1] < d - pd.Timedelta(days=5):
                continue
            bench = btc if a["market"] == "Cripto" and t != "BTC-USD" else (spy if a["market"] == "Acciones" else None)
            try:
                m = radar.compute_metrics(hist, None if bench is None else bench[bench.index <= d])
            except Exception:
                continue
            snap.append((t, a, m, df))
        moms = {}
        for t, a, m, _ in snap:
            if m["mom12"] is not None:
                moms.setdefault(a["market"], []).append(m["mom12"])
        s0 = float(spy[spy.index <= d].iloc[-1])
        for t, a, m, df in snap:
            xs = moms.get(a["market"]) or []
            rk = float(np.mean([y <= m["mom12"] for y in xs])) if m["mom12"] is not None and len(xs) >= 5 else None
            tech = {"market": a["market"], "sector": a.get("sector", "")}   # sin fundamentales
            try:
                ls, lr, _, lset = radar.score_long(m, tech, rk)
                ss, sr, _, sset = radar.score_short(m, tech, rk)
            except Exception:
                continue
            fut = df[df.index > d]["Close"]
            sf = spy[spy.index > d]
            if len(fut) < H1 or len(sf) < H1:
                continue
            p0 = m["price"]
            r1 = float(np.clip(fut.iloc[H1 - 1] / p0 - 1, *CLIP))
            r3 = float(np.clip(fut.iloc[min(H3, len(fut)) - 1] / p0 - 1, *CLIP))
            b1 = float(sf.iloc[H1 - 1] / s0 - 1)
            b3 = float(sf.iloc[min(H3, len(sf)) - 1] / s0 - 1)
            obs.append({"t": t, "d": d.strftime("%Y-%m-%d"), "market": a["market"],
                        "ls": ls, "ss": ss, "lset": lset, "sset": sset,
                        "lf": _factor_keys(lr), "sf": _factor_keys(sr),
                        "r1": r1, "r3": r3, "b1": b1, "b3": b3, "rank": rk,
                        "small": bool(a.get("small")), **{f"f_{k}": m.get(k) for k in FEATS}})
        if k % 5 == 0:
            print(f"  {d:%Y-%m-%d}: {len(snap)} activos · {len(obs)} observaciones")

    if not obs:
        raise SystemExit("Sin observaciones")

    # Perspectiva de cada lado: en cortos, ganar = que baje
    def side_rows(side):
        out = []
        for o in obs:
            sc = o["ls"] if side == "LARGO" else o["ss"]
            sgn = 1 if side == "LARGO" else -1
            out.append({**o, "score": sc, "setup": o["lset"] if side == "LARGO" else o["sset"],
                        "factors": o["lf"] if side == "LARGO" else o["sf"],
                        "r1s": sgn * o["r1"], "r3s": sgn * o["r3"],
                        "r1s_ex": sgn * (o["r1"] - o["b1"]), "r3s_ex": sgn * (o["r3"] - o["b3"])})
        return out

    result = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"), "n_obs": len(obs),
              "n_dates": len(dates), "from": str(dates[0].date()), "to": str(dates[-1].date()),
              "note": "Nota técnica recalculada en el pasado (sin fundamentales ni short interest).", "sides": {}}
    for side in ("LARGO", "CORTO"):
        rows = side_rows(side)
        base = {"1m": stats(rows, "r1s"), "3m": stats(rows, "r3s")}
        buckets = []
        for lo, hi in BUCKETS:
            sub = [x for x in rows if lo <= x["score"] < hi]
            buckets.append({"bucket": _bucket(lo), "lo": lo, "1m": stats(sub, "r1s"), "3m": stats(sub, "r3s")})
        top = [x for x in rows if x["score"] >= 50]
        setups = {}
        for x in top:
            if x["setup"]:
                setups.setdefault(x["setup"], []).append(x)
        setups = [{"setup": s, "1m": stats(v, "r1s"), "3m": stats(v, "r3s")} for s, v in setups.items() if len(v) >= 20]
        setups.sort(key=lambda z: -(z["3m"]["excess"] if z["3m"] else -9))
        facs = {}
        for x in rows:
            for f in x["factors"]:
                facs.setdefault(f, []).append(x)
        allx = stats(rows, "r3s")["excess"]
        factors = [{"factor": f, "n": len(v), "excess3m": stats(v, "r3s")["excess"],
                    "lift": round(stats(v, "r3s")["excess"] - allx, 4)} for f, v in facs.items() if len(v) >= 50]
        factors.sort(key=lambda z: -z["lift"])
        by_market = {}
        for mk in ("Acciones", "Cripto", "Materias primas"):
            sub = [x for x in top if x["market"] == mk]
            if len(sub) >= 20:
                by_market[mk] = {"1m": stats(sub, "r1s"), "3m": stats(sub, "r3s")}
        result["sides"][side] = {"all": base, "buckets": buckets, "setups": setups, "factors": factors, "by_market": by_market}

    with open(OUT, "w") as f:
        json.dump(result, f)
    pd.DataFrame([{k: v for k, v in o.items() if k not in ("lf", "sf")} for o in obs]).to_csv(OBS_CSV, index=False, compression="gzip")
    print(f"✅ {OUT} · {len(obs)} observaciones")
    for side in ("LARGO", "CORTO"):
        for b in result["sides"][side]["buckets"]:
            s3 = b["3m"]
            if s3:
                print(f"   {side} nota {b['bucket']:>6}: n={s3['n']:>6} · 3m media {s3['avg']:+.2%} · vs S&P {s3['excess']:+.2%} · acierto {s3['hit']:.0%}")
    return result


if __name__ == "__main__":
    run()

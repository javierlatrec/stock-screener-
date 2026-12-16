"""
cartera3_lab.py — Cartera de 3 sistemas que no se parecen entre sí
=================================================================
  CRIPTO    Bitcoin diario, tu NNFX solo largos (Supertrend 10/2 + ASH fuerte, stop 1,5 ATR, sale al girar)
  ACCIONES  Nasdaq (QQQ) diario, tendencia + caídas, solo largos (sobre la media 200; debajo solo RSI2 < 5)
  INTRADÍA  Nasdaq (QQQ ≈ futuro MNQ), zona de ruido largo/corto, cierra cada día
Cada sistema se ajusta a la misma volatilidad (15 % anual) con su volatilidad de los últimos 60 días (no mira el
futuro) y la cartera reparte a partes iguales. Se compara con comprar y mantener Nasdaq, Bitcoin y 50/50.
Coste intradía: futuro MNQ ≈ 0,3 pb por lado (también se muestra con 1 pb). Informe: docs/lab/cartera3.html
"""
import json
import os
import time

import numpy as np
import pandas as pd

import indice_btc_lab as IB
import intradia_lab as ID
import scalp_lab as SL

HTML = os.path.join("docs", "lab", "cartera3.html")
OUT = os.path.join("data", "cartera3_lab.json")
VOL = 0.15


def log(*a):
    print(*a, flush=True)


def a_dias(r):
    """Rentabilidades a días naturales (fin de semana = 0) para poder juntar cripto y bolsa."""
    r = r.copy()
    r.index = pd.DatetimeIndex(r.index).normalize()
    r = r.groupby(level=0).apply(lambda x: (1 + x).prod() - 1)
    return r.reindex(pd.date_range(r.index[0], r.index[-1], freq="D")).fillna(0)


def objetivo(r, vol=VOL, maxlev=3.0):
    """Escala con la volatilidad de los 60 días anteriores (de los días que opera)."""
    act = r.where(r != 0)
    v = act.rolling(60, min_periods=20).std().shift(1) * np.sqrt(252)
    k = (vol / v).clip(0, maxlev).ffill().fillna(1.0)
    return r * k


def metricas(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    años = (r.index[-1] - r.index[0]).days / 365.25
    m = (1 + r).resample("ME").prod() - 1
    rd = r[r.index.weekday < 5]
    return {"cagr": round(float(eq.iloc[-1] ** (1 / años) - 1), 3), "maxdd": round(float((eq / eq.cummax() - 1).min()), 3),
            "sharpe": round(float(r.mean() / r.std() * np.sqrt(365)), 2), "vol": round(float(r.std() * np.sqrt(365)), 3),
            "meses_pos": round(float((m > 0).mean()), 2), "total": round(float(eq.iloc[-1] - 1), 2),
            "por_año": {str(y): round(float((1 + x).prod() - 1), 3) for y, x in r.groupby(r.index.year)}}


def curva(r):
    eq = (1 + r).cumprod().resample("W").last().dropna()
    return [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in eq.items()]


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    if test:
        f = SL.falsos()
        btc = SL.velas(f["BTCUSDT"], "1D")
        qqq = SL.velas(f["ETHUSDT"], "1D")
        q1 = ID.falsos(1)
    else:
        btc = SL.velas(SL.bajar("BTCUSDT", "1h", "2017-08"), "1D")
        qqq = IB.yf_bars("QQQ", None, "1d", start="1999-03-10")
        q1 = ID.alpaca("QQQ")
    log(f"Datos listos ({time.time() - t0:.0f}s)")

    r_cripto = IB.rets(btc, IB.p_nnfx(btc, False), IB.COSTE["BTC"])
    r_acc = IB.rets(qqq, IB.p_tend_rsi2(qqq, False), IB.COSTE["QQQ"])
    X, dias = ID.matrices(q1)
    res_intra = {}
    for c in (0.00003, 0.0001):
        ID.COSTE = c
        res_intra[c] = pd.Series(np.nan_to_num(ID.e_ruido(X, dias)), index=dias)
    r_intra = res_intra[0.00003]

    S = {"CRIPTO: BTC con tu NNFX": r_cripto, "ACCIONES: Nasdaq tendencia + caídas": r_acc, "INTRADÍA: zona de ruido Nasdaq": r_intra}
    D = {k: a_dias(v) for k, v in S.items()}
    ini = max(v.index[0] for v in D.values())
    fin = min(v.index[-1] for v in D.values())
    D = {k: objetivo(v[(v.index >= ini) & (v.index <= fin)]) for k, v in D.items()}
    M = pd.DataFrame(D)
    log(f"Periodo común: {ini:%Y-%m-%d} → {fin:%Y-%m-%d}")
    log(f"Correlaciones:\n{M.corr().round(2)}")
    cart = M.mean(axis=1)
    # misma cartera apalancada a la volatilidad del Nasdaq (≈ 22 %), escala fija calculada con los 2 primeros años
    k = 0.22 / (cart[: cart.index[0] + pd.Timedelta(days=730)].std() * np.sqrt(365))
    cart_x = cart * k

    bh_q = a_dias(qqq["c"].pct_change().fillna(0))
    bh_b = a_dias(btc["c"].pct_change().fillna(0))
    bh_q, bh_b = bh_q[(bh_q.index >= ini) & (bh_q.index <= fin)], bh_b[(bh_b.index >= ini) & (bh_b.index <= fin)]
    bh_mix = 0.5 * bh_q + 0.5 * bh_b

    filas = {"Cartera 3 sistemas": cart, f"Cartera 3 sistemas ×{k:.1f} (misma volatilidad que el Nasdaq)": cart_x,
             **{k_: M[k_] for k_ in M.columns}, "Nasdaq comprar y mantener": bh_q, "Bitcoin comprar y mantener": bh_b,
             "50 % Nasdaq + 50 % Bitcoin comprar y mantener": bh_mix}
    res = {}
    for n, r in filas.items():
        res[n] = metricas(r)
        log(f"\n{n}: {res[n]}")
    intra1 = a_dias(res_intra[0.0001])
    res["(intradía con coste ETF 1 pb)"] = metricas(intra1[(intra1.index >= ini) & (intra1.index <= fin)])
    log(f"\nIntradía con 1 pb de coste: {res['(intradía con coste ETF 1 pb)']}")
    # días malos del Nasdaq
    malos = bh_q < -0.02
    log(f"\nEn los {int(malos.sum())} días que el Nasdaq cae más de un 2 %: cartera media {cart[malos].mean():+.4f}, "
        f"intradía {M.iloc[:, 2][malos].mean():+.4f}, Nasdaq {bh_q[malos].mean():+.4f}")

    os.makedirs(os.path.dirname(HTML), exist_ok=True)
    bloques = [{"titulo": "Cartera de 3 sistemas frente a comprar y mantener",
                "series": [{"n": n, "curva": curva(r)} for n, r in [(f"Cartera ×{k:.1f}", cart_x), ("Cartera", cart), ("Nasdaq", bh_q), ("Bitcoin", bh_b), ("50/50", bh_mix)]],
                "filas": [{"n": n, "m": m, "e": None, "p": None} for n, m in res.items()]},
               {"titulo": "Cada sistema por separado (a 15 % de volatilidad)",
                "series": [{"n": n, "curva": curva(M[n])} for n in M.columns], "filas": []}]
    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Cartera de 3 sistemas: cripto, acciones e intradía").replace("<title>Índice y Bitcoin", "<title>Cartera 3 sistemas")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "periodo": [str(ini.date()), str(fin.date())],
                   "correlaciones": M.corr().round(2).to_dict(), "escala": round(float(k), 2), "res": res}, fh, ensure_ascii=False)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()

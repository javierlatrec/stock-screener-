"""
radar_cartera.py — Datos de la web "Radar · Bola de nieve" (docs/cartera.html)
==============================================================================
Cada semana:
  1. Negocio (SEC, data/rk_fund.csv.gz): calidad = beneficios > 0, ventas +10% o más, dilución < 5%.
     (El día 2 de cada mes se refresca la SEC: FUND=1.)
  2. Precios (Yahoo) de las acciones de calidad + las de la cartera.
  3. Bola de nieve: ranking por subida de 12 meses (sin el último mes) entre las de calidad con > 5 M$/día.
     Cartera de 8; revisión trimestral (ene/abr/jul/oct): se mantiene si sigue en el top 24 y sobre su media
     de 10 meses; los huecos se rellenan con las primeras del ranking. Estado en docs/data/cartera_estado.json.
  4. Indicador MF+ASH semanal (mfash_lab) de cada acción: fase de la onda, ASH, última ENTRADA/ENTRADA+,
     y si está sobre su media de 40 semanas.
  5. Mercado: % de acciones sobre su media de 40 semanas (pánico < 35%) y el S&P 500 (SPY).
Escribe docs/data/cartera.json. Uso: python radar_cartera.py · FUND=1 · TEST=1 (precios falsos)
"""
import json
import os
import time
from datetime import date

import numpy as np
import pandas as pd

import indicator_lab as IL
import mfash_lab as MF
import strategies_lab as L

OUT = os.path.join("docs", "data", "cartera.json")
STATE = os.path.join("docs", "data", "cartera_estado.json")
N, BUF = 8, 24
REVIEW_MONTHS = (1, 4, 7, 10)


def log(*a):
    print(*a, flush=True)


def names():
    nm = {}
    for f in ("data/universe_ext.csv", "data/universe.csv"):
        if os.path.exists(f):
            u = pd.read_csv(f)
            for t, n in zip(u["ticker"].fillna("").astype(str), u["name"].fillna("").astype(str)):
                if t:
                    nm.setdefault(str(t).replace(".", "-"), n)
    sec = {}
    if os.path.exists("data/universe.csv"):
        u = pd.read_csv("data/universe.csv")
        sec = dict(zip(u["ticker"].fillna("").astype(str).str.replace(".", "-", regex=False), u["sector"].fillna("").astype(str)))
    return nm, sec


def quality():
    import rockets_research as RR
    ff = RR.fund_features()
    ff["filed"] = pd.to_datetime(ff["filed"])
    ff = ff[ff["filed"] <= pd.Timestamp.today()].sort_values("filed").groupby("ticker").tail(1)
    ff = ff[ff["filed"] >= pd.Timestamp.today() - pd.Timedelta(days=200)]
    q = ff[(ff.nm > 0) & (ff.rev_yoy > 0.10) & (ff.dil.fillna(0) < 0.05)]
    keep = ["ticker", "rev_yoy", "nm", "gm", "dil", "runway_y", "filed"]
    return ff[keep].set_index("ticker"), set(q["ticker"])


def r2(x, k=2):
    try:
        return None if x is None or not np.isfinite(x) else round(float(x), k)
    except Exception:
        return None


def ticker_info(t, df):
    """Estado mensual (bola de nieve) y semanal (MF+ASH) de una acción."""
    m = df["Close"].resample("ME").last().dropna()
    if len(m) and m.index[-1] > df.index[-1]:
        m = m.iloc[:-1]                                   # mes en curso fuera para el ranking
    gw = L.bars(df, "W-FRI")
    if len(m) < 13 or len(gw) < 100:
        return None
    dvol = float((df["Close"] * df["Volume"]).iloc[-20:].mean())
    r12 = m.iloc[-2] / m.iloc[-13] - 1
    ma10 = m.iloc[-10:].mean()
    I = MF.indicator(gw)
    mf = float(I["mf"].iloc[-1])
    fase = "VERDE" if mf >= 0 else ("RECUPERA" if bool(I["rec"].iloc[-1]) else "ROJO")
    a = float(I["ash"].iloc[-1])
    ash = "verde fuerte" if a >= MF.P["fmin"] and a > float(I["ash"].iloc[-2]) else ("verde" if a > 0 else
                                                                                   ("rojo fuerte" if a <= -MF.P["fmin"] else "rojo"))
    ma40 = gw["c"].rolling(40).mean()

    def last(flag):
        idx = np.where(I[flag].values)[0]
        if not len(idx):
            return None
        i = idx[-1]
        return {"d": str(gw.index[i].date()), "p": r2(gw["c"].iloc[i]), "sem": int(len(gw) - 1 - i)}

    px = float(df["Close"].iloc[-1])
    return {
        "precio": r2(px), "r12": r2(r12, 3), "dvol": dvol, "sobre_ma10m": bool(m.iloc[-1] >= ma10),
        "sobre_ma40s": bool(gw["c"].iloc[-1] >= ma40.iloc[-1]), "ma40s": r2(ma40.iloc[-1]),
        "dist_ma40s": r2(px / ma40.iloc[-1] - 1, 3),
        "fase": fase, "mf": r2(mf, 1), "ash": ash, "ent": last("ent"), "ent_plus": last("plus"),
        "var_sem": r2(gw["c"].iloc[-1] / gw["c"].iloc[-2] - 1, 3), "var_1a": r2(px / df["Close"].iloc[-252] - 1, 3) if len(df) > 252 else None,
        "spark": [r2(x) for x in gw["c"].iloc[-52:].tolist()],
    }


def run():
    test = os.environ.get("TEST") == "1"
    if os.environ.get("FUND") == "1" and not test:
        import rockets_research as RR
        RR.build_fund()
    F, qual = quality()
    nm, sec = names()
    state = {"hold": [], "revision": None, "historial": []}
    if os.path.exists(STATE):
        with open(STATE) as f:
            state = json.load(f)
    hold_t = [h["t"] for h in state["hold"]]
    L.START = str(date.today().replace(year=date.today().year - 3))
    tick = sorted(qual | set(hold_t) | {"SPY"})
    log(f"Calidad: {len(qual)} · cartera: {hold_t} · a descargar: {len(tick)}")
    if test:
        fk = IL.fake_prices()
        px = {t: fk[k] for t, k in zip(sorted(qual)[:len(fk)], fk)}
        px["SPY"] = list(fk.values())[0]
    else:
        px = L.load_prices(tick)
    info = {}
    for t, df in px.items():
        try:
            x = ticker_info(t, df)
            if x:
                info[t] = x
        except Exception as e:
            log(f"   ⚠️ {t}: {str(e)[:100]}")
    log(f"Con datos: {len(info)}")
    # ranking bola de nieve
    ok = {t: x for t, x in info.items() if t in qual and x["dvol"] >= 5e6 and x["precio"] and x["precio"] >= 3 and x["r12"] is not None}
    rank = sorted(ok, key=lambda t: -ok[t]["r12"])
    pos = {t: i + 1 for i, t in enumerate(rank)}
    today = date.today()
    ym = f"{today.year}-{today.month:02d}"
    review = (not state["hold"]) or (today.month in REVIEW_MONTHS and state.get("revision") != ym)
    salen, entran = [], []
    if review:
        keep = [h for h in state["hold"] if pos.get(h["t"], 999) <= BUF and info.get(h["t"], {}).get("sobre_ma10m", False)]
        salen = [h["t"] for h in state["hold"] if h not in keep]
        kt = {h["t"] for h in keep}
        new = [t for t in rank if t not in kt][:N - len(keep)]
        entran = new
        state["hold"] = keep + [{"t": t, "desde": str(today), "precio_entrada": info[t]["precio"]} for t in new]
        state["revision"] = ym
        state["historial"] = (state.get("historial", []) + [{"fecha": str(today), "entran": entran, "salen": salen}])[-24:]
        log(f"🔄 Revisión {ym}: entran {entran} · salen {salen}")
    nxt = next(date(today.year + (m < today.month or (m == today.month and state['revision'] == ym)), m, 1)
               for m in sorted(REVIEW_MONTHS, key=lambda m: (m < today.month or (m == today.month and state['revision'] == ym), m)))

    def card(t, extra=None):
        x = dict(info.get(t, {}))
        f = F.loc[t] if t in F.index else None
        x.update({"t": t, "nombre": nm.get(t, t), "sector": sec.get(t, ""), "rank": pos.get(t),
                  "ventas": r2(f["rev_yoy"], 3) if f is not None else None, "margen": r2(f["nm"], 3) if f is not None else None,
                  "margen_bruto": r2(f["gm"], 3) if f is not None else None, "dil": r2(f["dil"], 3) if f is not None else None,
                  "calidad": t in qual})
        x.pop("dvol", None)
        if extra:
            x.update(extra)
        return x

    cartera = []
    for h in state["hold"]:
        c = card(h["t"], {"desde": h.get("desde"), "precio_entrada": h.get("precio_entrada")})
        pe, p = h.get("precio_entrada"), c.get("precio")
        c["rent"] = r2(p / pe - 1, 3) if pe and p else None
        if not c.get("sobre_ma40s", True):
            c["accion"] = "VIGILAR: bajo la media de 40 semanas"
        elif c.get("rank") and c["rank"] > BUF:
            c["accion"] = "Fuera del top 24: sale en la próxima revisión si sigue así"
        else:
            c["accion"] = "MANTENER"
        cartera.append(c)
    ranking = [card(t) for t in rank[:BUF]]
    senales = [card(t) for t, x in info.items() if t in qual and t != "SPY" and x.get("ent") and x["ent"]["sem"] <= 2
               and x["dvol"] >= 2e6]
    senales.sort(key=lambda c: (c["ent"]["sem"], -(c.get("r12") or 0)))
    mkt_n = [x for t, x in info.items() if t != "SPY"]
    breadth = float(np.mean([x["sobre_ma40s"] for x in mkt_n])) if mkt_n else None
    spy = info.get("SPY", {})
    out = {
        "generado": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "mercado": {"breadth": r2(breadth, 3), "panico": bool(breadth is not None and breadth < 0.35),
                    "spy": {k: spy.get(k) for k in ("precio", "var_sem", "var_1a", "sobre_ma40s", "fase", "spark")}},
        "revision": {"ultima": state["revision"], "proxima": f"{nxt.year}-{nxt.month:02d}", "entran": entran, "salen": salen,
                     "historial": state.get("historial", [])[-8:]},
        "cartera": cartera, "ranking": ranking, "senales": senales[:40],
        "universo": len(ok), "calidad": len(qual),
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, ensure_ascii=False, default=float)
    with open(STATE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    log(f"✅ {OUT}: cartera {[c['t'] for c in cartera]} · ranking {len(ranking)} · señales {len(senales)} · amplitud {breadth}")


if __name__ == "__main__":
    run()

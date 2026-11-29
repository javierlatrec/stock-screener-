"""
insider_backtest.py — ¿Funcionan las compras de insiders?
=========================================================
1. Descarga el histórico de compras de directivos (SEC Form 4, vía OpenInsider) desde 2022-10.
   Se guarda en data/insider_trades.csv.gz y cada semana solo se baja lo nuevo.
2. Detecta eventos: compra grande, compra en grupo (2+ / 3+ directivos en 14 días), con CEO/CFO,
   con momentum previo o tras una caída fuerte.
3. Mide qué hizo la acción después (1, 3 y 6 meses) frente al S&P 500, entrando al cierre del
   día SIGUIENTE a la publicación (lo que podrías hacer tú en la realidad).

Salida: data/insider_backtest.json   ·   Uso: python3 insider_backtest.py
"""

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from io import StringIO

import numpy as np
import pandas as pd
import requests

DATA_DIR = "data"
RAW = os.path.join(DATA_DIR, "insider_trades.csv.gz")
OUT = os.path.join(DATA_DIR, "insider_backtest.json")
START = datetime(2022, 10, 1)
WINDOW_DAYS = 10
MIN_VALUE_K = 25            # compras de al menos 25.000 $
CLUSTER_DAYS = 14           # ventana para contar directivos distintos
DEDUP_DAYS = 30             # una señal por empresa cada 30 días
HORIZONS = {"1m": 21, "3m": 63, "6m": 126}
CLIP = (-0.95, 3.0)
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


# ═══════════════════════════════════════════════════════════════════
# 1. DESCARGA
# ═══════════════════════════════════════════════════════════════════
def _url(a, b, page):
    return ("http://openinsider.com/screener?s=&o=&pl=&ph=&ll=&lh=&fd=-1&fdr="
            f"{a:%m/%d/%Y}+-+{b:%m/%d/%Y}&td=0&tdr=&fdlyl=&fdlyh=&daysago=&xp=1&vl={MIN_VALUE_K}&vh=&ocl=&och="
            "&sic1=-1&sicl=100&sich=9999&grp=0&nfl=&nfh=&nil=&nih=&nol=&noh=&v2l=&v2h=&oc2l=&oc2h="
            f"&sortcol=0&cnt=1000&page={page}")


def _money(x):
    s = re.sub(r"[^\d\-.]", "", str(x))
    try:
        return float(s)
    except ValueError:
        return None


def _parse(html):
    tables = pd.read_html(StringIO(html), attrs={"class": "tinytable"})
    if not tables:
        return pd.DataFrame()
    df = tables[0]
    df.columns = [re.sub(r"\s+", " ", str(c).replace("\xa0", " ")).strip() for c in df.columns]
    out = pd.DataFrame({
        "filed": pd.to_datetime(df["Filing Date"], errors="coerce"),
        "traded": pd.to_datetime(df["Trade Date"], errors="coerce"),
        "ticker": df["Ticker"].astype(str).str.strip().str.upper(),
        "insider": df["Insider Name"].astype(str).str.strip(),
        "title": df["Title"].astype(str).str.strip(),
        "price": df["Price"].map(_money),
        "value": df["Value"].map(_money),
        "own_change": df["ΔOwn"].astype(str) if "ΔOwn" in df.columns else "",
    })
    return out.dropna(subset=["filed", "ticker"])


def fetch_window(a, b):
    rows = []
    for page in range(1, 6):
        for k in range(3):
            try:
                r = requests.get(_url(a, b, page), headers={"User-Agent": UA}, timeout=60)
                r.raise_for_status()
                df = _parse(r.text)
                break
            except Exception as e:
                if k == 2:
                    print(f"  ! {a:%Y-%m-%d}: {e}")
                    df = pd.DataFrame()
                time.sleep(3 * (k + 1))
        rows.append(df)
        if len(df) < 1000:
            break
        time.sleep(1)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def update_raw():
    old = pd.read_csv(RAW, parse_dates=["filed", "traded"], keep_default_na=False, na_values=[""]) if os.path.exists(RAW) else pd.DataFrame()
    start = START if old.empty else (old["filed"].max() - timedelta(days=5)).to_pydatetime()
    end = datetime.now()
    parts, a = [old], start
    print(f"📥 OpenInsider desde {start:%Y-%m-%d}")
    while a < end:
        b = min(a + timedelta(days=WINDOW_DAYS - 1), end)
        df = fetch_window(a, b)
        print(f"  {a:%Y-%m-%d} → {b:%Y-%m-%d}: {len(df)} compras")
        parts.append(df)
        a = b + timedelta(days=1)
        time.sleep(1)
    raw = pd.concat(parts, ignore_index=True)
    raw = raw.drop_duplicates(subset=["filed", "ticker", "insider", "value", "price"])
    raw = raw[raw["ticker"].str.fullmatch(r"[A-Z.]{1,6}")]
    raw.to_csv(RAW, index=False, compression="gzip")
    print(f"✅ {len(raw)} compras guardadas en {RAW}")
    return raw


# ═══════════════════════════════════════════════════════════════════
# 2. EVENTOS
# ═══════════════════════════════════════════════════════════════════
def is_csuite(t):
    t = str(t).upper()
    return any(k in t for k in ("CEO", "CFO", "PRES", "COO", "COB", "CHAIRMAN"))


def build_events(raw):
    raw = raw.sort_values("filed").copy()
    raw["day"] = raw["filed"].dt.normalize()
    events = []
    for t, g in raw.groupby("ticker"):
        g = g.sort_values("filed")
        last_event = None
        for i, r in g.iterrows():
            if last_event is not None and (r["day"] - last_event).days < DEDUP_DAYS:
                continue
            win = g[(g["day"] <= r["day"]) & (g["day"] > r["day"] - pd.Timedelta(days=CLUSTER_DAYS))]
            n_ins = win["insider"].nunique()
            total = float(win["value"].sum() or 0)
            if n_ins >= 2 or total >= 1e5:
                events.append({"ticker": t, "date": r["day"], "n_insiders": int(n_ins), "value": total,
                               "csuite": bool(win["title"].map(is_csuite).any()), "price_ins": r["price"]})
                last_event = r["day"]
    return pd.DataFrame(events)


# ═══════════════════════════════════════════════════════════════════
# 3. RENTABILIDAD POSTERIOR
# ═══════════════════════════════════════════════════════════════════
def _dl(batch, tries=4):
    import yfinance as yf
    for k in range(tries):
        try:
            data = yf.download([x.replace(".", "-") for x in batch], start=START - timedelta(days=120), interval="1d",
                               group_by="ticker", auto_adjust=True, progress=False, threads=False)
            if data is not None and not data.empty:
                return data
        except Exception as e:
            print(f"    reintento {k + 1}: {str(e)[:80]}")
        time.sleep(20 * (k + 1))       # Yahoo limita: esperar cada vez más
    return None


def download_closes(tickers):
    closes = {}
    tickers = list(dict.fromkeys(["SPY", "IWM"] + list(tickers)))
    for i in range(0, len(tickers), 80):
        batch = tickers[i:i + 80]
        print(f"  ⬇️  precios {i + 1}-{i + len(batch)} de {len(tickers)}")
        data = _dl(batch)
        if data is None:
            continue
        for t in batch:
            try:
                s = (data[t.replace(".", "-")] if isinstance(data.columns, pd.MultiIndex) else data)["Close"].dropna()
                if len(s) > 30:
                    closes[t] = s
            except Exception:
                pass
        time.sleep(3)
    print(f"  ✅ precios de {len(closes)} de {len(tickers)} empresas")
    if "SPY" not in closes:
        raise SystemExit("Sin precios del S&P: Yahoo no responde, se reintentará la próxima semana")
    return closes


def add_returns(ev, closes):
    spy = closes["SPY"]
    iwm = closes.get("IWM")
    rows = []
    for _, e in ev.iterrows():
        s = closes.get(e["ticker"])
        if s is None:
            continue
        after = s[s.index > e["date"]]
        before = s[s.index <= e["date"]]
        if len(after) < 2 or len(before) < 60:
            continue
        entry_d, p0 = after.index[0], float(after.iloc[0])      # cierre del día siguiente a la publicación
        if p0 <= 0:
            continue
        sb = spy[spy.index >= entry_d]
        ib = iwm[iwm.index >= entry_d] if iwm is not None else None
        rec = {**e.to_dict(), "entry": entry_d, "p0": p0,
               "pre_1m": float(before.iloc[-1] / before.iloc[-22] - 1),
               "pre_3m": float(before.iloc[-1] / before.iloc[-64] - 1) if len(before) > 64 else None,
               "above50": bool(before.iloc[-1] > before.iloc[-50:].mean())}
        ok = False
        for h, n in HORIZONS.items():
            if len(after) > n and len(sb) > n:
                r = float(np.clip(after.iloc[n] / p0 - 1, *CLIP))
                b = float(sb.iloc[n] / sb.iloc[0] - 1)
                rec[f"r_{h}"], rec[f"ex_{h}"] = r, r - b
                if ib is not None and len(ib) > n:
                    rec[f"exr_{h}"] = r - float(ib.iloc[n] / ib.iloc[0] - 1)
                ok = True
        if ok:
            rows.append(rec)
    return pd.DataFrame(rows)


VARIANTS = [
    ("Compra ≥ 100.000 $", lambda d: d["value"] >= 1e5),
    ("Compra ≥ 1 M$", lambda d: d["value"] >= 1e6),
    ("Compra en grupo (2+ directivos)", lambda d: d["n_insiders"] >= 2),
    ("Grupo de 3+ directivos", lambda d: d["n_insiders"] >= 3),
    ("Grupo con CEO/CFO", lambda d: (d["n_insiders"] >= 2) & d["csuite"]),
    ("Grupo + momentum (sobre su media de 50)", lambda d: (d["n_insiders"] >= 2) & d["above50"]),
    ("Grupo + subida previa >10% en 1 mes", lambda d: (d["n_insiders"] >= 2) & (d["pre_1m"] > 0.10)),
    ("Grupo tras caída >20% en 3 meses", lambda d: (d["n_insiders"] >= 2) & (d["pre_3m"] < -0.20)),
    ("Grupo, acción ≥ 5 $", lambda d: (d["n_insiders"] >= 2) & (d["p0"] >= 5)),
    ("Grupo ≥ 500.000 $ y acción ≥ 5 $", lambda d: (d["n_insiders"] >= 2) & (d["value"] >= 5e5) & (d["p0"] >= 5)),
]


def stats(d, h):
    x = d[f"ex_{h}"].dropna()
    r = d[f"r_{h}"].dropna()
    if len(x) < 15:
        return None
    out = {"n": int(len(x)), "avg": round(float(r.mean()), 4), "excess": round(float(x.mean()), 4),
           "median_ex": round(float(x.median()), 4), "beat": round(float((x > 0).mean()), 3),
           "hit": round(float((r > 0).mean()), 3)}
    if f"exr_{h}" in d.columns:   # frente al Russell 2000 (empresas pequeñas): la comparación justa
        y = d[f"exr_{h}"].dropna()
        if len(y) >= 15:
            out.update({"excess_r2k": round(float(y.mean()), 4), "median_r2k": round(float(y.median()), 4),
                        "beat_r2k": round(float((y > 0).mean()), 3)})
    return out


SIZES = [("Micro (< 300 M$)", 0, 3e8), ("Pequeña (300 M$ - 2.000 M$)", 3e8, 2e9), ("Mediana/grande (> 2.000 M$)", 2e9, 1e15)]


def add_size(d):
    try:
        prof = pd.read_csv(os.path.join(DATA_DIR, "profiles.csv"), usecols=["ticker", "market_cap"], keep_default_na=False, na_values=[""])
        mc = dict(zip(prof["ticker"], prof["market_cap"]))
    except Exception:
        mc = {}
    d["mcap"] = d["ticker"].map(lambda t: mc.get(t, mc.get(str(t).replace(".", "-"))))
    return d


def run():
    os.makedirs(DATA_DIR, exist_ok=True)
    raw = update_raw()
    ev = build_events(raw)
    print(f"🧪 {len(ev)} eventos · {ev['ticker'].nunique()} empresas")
    closes = download_closes(ev["ticker"].unique().tolist() + ["SPY"])
    d = add_size(add_returns(ev, closes))
    print(f"   {len(d)} eventos con precios")
    out = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"), "n_trades": int(len(raw)),
           "n_events": int(len(d)), "from": str(d["entry"].min().date()), "to": str(d["entry"].max().date()),
           "note": "Entrada al cierre del día siguiente a la publicación del Form 4. Rentabilidades recortadas a [-95%, +300%]. Tamaño según la capitalización actual.",
           "variants": []}
    for name, fn in VARIANTS:
        sub = d[fn(d).fillna(False)]
        v = {"name": name, **{h: stats(sub, h) for h in HORIZONS}}
        years = {}
        for y, g in sub.groupby(sub["entry"].dt.year):
            st = stats(g, "3m")
            if st:
                years[str(y)] = {"n": st["n"], "excess": st.get("excess_r2k", st["excess"]), "excess_spy": st["excess"],
                                 "beat": st.get("beat_r2k", st["beat"])}
        v["by_year"] = years
        sizes = {}
        for label, lo, hi in SIZES:
            st = stats(sub[(sub["mcap"] >= lo) & (sub["mcap"] < hi)], "3m")
            if st:
                sizes[label] = st
        v["by_size"] = sizes
        out["variants"].append(v)
        s3 = v["3m"]
        if s3:
            print(f"   {name:<45} n={s3['n']:>5} · 3m vs S&P med {s3['median_ex']:+.1%} bate {s3['beat']:.0%} · vs R2000 med {s3.get('median_r2k', 0):+.1%} bate {s3.get('beat_r2k', 0):.0%}")
    # La mejor variante "robusta": mediana > 0, bate > 52% y positiva en la mayoría de años
    best = None
    for v in out["variants"]:
        s3 = v["3m"]
        if not s3 or s3["n"] < 50:
            continue
        yrs = v["by_year"].values()
        med, beat = s3.get("median_r2k", s3["median_ex"]), s3.get("beat_r2k", s3["beat"])
        robust = med > 0 and beat > 0.52 and sum(y["excess"] > 0 for y in yrs) >= max(1, len(yrs) - 1)
        if robust and (best is None or med > best["3m"].get("median_r2k", best["3m"]["median_ex"])):
            best = v
    out["best"] = best["name"] if best else None
    print(f"🏆 Mejor variante robusta: {out['best']}")
    with open(OUT, "w") as f:
        json.dump(out, f)
    print(f"✅ {OUT}")


if __name__ == "__main__":
    run()

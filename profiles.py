"""
profiles.py — Ficha de empresa tipo Finviz (datos gratis de Yahoo vía yfinance)
==============================================================================
Para cada acción del radar (S&P + small caps): float, short interest y su cambio,
días para cubrir, propiedad institucional e insiders, analistas (recomendación,
nº de analistas, precio objetivo), crecimiento, márgenes, deuda, próximos resultados.

El short interest lo publican las bolsas dos veces al mes, así que basta con
ejecutarlo una vez por semana (workflow "Radar Backtest", domingos).

Salida: data/profiles.csv   ·   Uso: python3 profiles.py
"""

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import pandas as pd

import radar

OUT = os.path.join(radar.DATA_DIR, "profiles.csv")
WORKERS = 6
RETRIES = 3

FIELDS = {
    "floatShares": "float_shares", "sharesOutstanding": "shares_out", "sharesShort": "shares_short",
    "sharesShortPriorMonth": "shares_short_prior", "shortRatio": "days_to_cover",
    "shortPercentOfFloat": "short_pct_float", "heldPercentInstitutions": "inst_pct",
    "heldPercentInsiders": "insider_pct", "recommendationMean": "rec_mean", "recommendationKey": "rec_key",
    "numberOfAnalystOpinions": "n_analysts", "targetMeanPrice": "target_mean", "targetHighPrice": "target_high",
    "targetLowPrice": "target_low", "revenueGrowth": "rev_growth", "earningsGrowth": "eps_growth",
    "grossMargins": "gross_margin", "operatingMargins": "op_margin", "profitMargins": "profit_margin",
    "debtToEquity": "debt_eq", "totalCash": "cash", "freeCashflow": "fcf", "marketCap": "market_cap",
    "trailingPE": "pe", "forwardPE": "pe_fwd", "priceToSalesTrailing12Months": "ps", "beta": "beta",
    "sector": "sector", "industry": "industry", "country": "country", "averageVolume": "avg_volume",
    "dateShortInterest": "short_date", "longBusinessSummary": "summary", "website": "website",
}
PCT = {"short_pct_float", "inst_pct", "insider_pct", "rev_growth", "eps_growth", "gross_margin", "op_margin", "profit_margin"}


def fetch(ticker):
    import yfinance as yf
    for k in range(RETRIES):
        try:
            info = yf.Ticker(ticker).info or {}
            if len(info) < 5:
                raise ValueError("info vacío")
            row = {"ticker": ticker}
            for src, dst in FIELDS.items():
                v = info.get(src)
                if dst in PCT and isinstance(v, (int, float)):
                    v = round(v * 100, 2)
                row[dst] = v
            ts = info.get("earningsTimestamp") or info.get("earningsTimestampStart")
            if ts:
                row["next_earnings"] = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
            if isinstance(row.get("summary"), str):
                row["summary"] = row["summary"][:700]
            if row.get("short_date"):
                row["short_date"] = datetime.fromtimestamp(row["short_date"], timezone.utc).strftime("%Y-%m-%d")
            ss, sp = row.get("shares_short"), row.get("shares_short_prior")
            row["short_change"] = round(ss / sp - 1, 4) if ss and sp else None
            return row
        except Exception:
            time.sleep(1.5 * (k + 1))
    return None


def run():
    tickers = [a["ticker"] for a in radar.load_universe() if a["market"] == "Acciones"]
    print(f"🗂️  Fichas de empresa · {len(tickers)} acciones")
    rows, done = [], 0
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(fetch, t): t for t in tickers}
        for f in as_completed(futs):
            r = f.result()
            done += 1
            if r:
                rows.append(r)
            if done % 100 == 0:
                print(f"  {done}/{len(tickers)} · {len(rows)} ok")
    if not rows:
        raise SystemExit("Sin datos")
    df = pd.DataFrame(rows)
    df["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    df.to_csv(OUT, index=False)
    print(f"✅ {OUT}: {len(df)} fichas ({len(df) / len(tickers):.0%})")


if __name__ == "__main__":
    run()

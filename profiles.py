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
WORKERS = 4
RETRIES = 3
TIME_BUDGET_MIN = 320          # GitHub corta a las 6 h: guarda lo hecho y sigue la semana siguiente
MARKETS = ("Acciones", "España", "Europa")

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
    "longName": "long_name", "currency": "currency",
    "totalDebt": "total_debt", "currentRatio": "current_ratio", "returnOnEquity": "roe",
    "enterpriseToEbitda": "ev_ebitda", "totalRevenue": "revenue",
    "dividendRate": "div_rate", "payoutRatio": "payout", "fiveYearAvgDividendYield": "div_yield5",
    "fiftyTwoWeekHigh": "high52", "fiftyTwoWeekLow": "low52",
}
PCT = {"roe", "short_pct_float", "inst_pct", "insider_pct", "rev_growth", "eps_growth", "gross_margin", "op_margin", "profit_margin"}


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
            now = time.time() - 86400
            fut = [t for t in (info.get("earningsTimestamp"), info.get("earningsTimestampStart"),
                               info.get("earningsTimestampEnd")) if isinstance(t, (int, float)) and t > now]
            if fut:
                row["next_earnings"] = datetime.fromtimestamp(min(fut), timezone.utc).strftime("%Y-%m-%d")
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
    t0 = time.time()
    tickers = [a["ticker"] for a in radar.load_universe() if a["market"] in MARKETS]
    old = pd.read_csv(OUT, keep_default_na=False, na_values=[""]) if os.path.exists(OUT) else pd.DataFrame(columns=["ticker", "updated"])
    # Primero las que no tienen ficha, luego las más antiguas
    age = dict(zip(old["ticker"], old["updated"].astype(str)))
    tickers.sort(key=lambda t: age.get(t, "0000"))
    print(f"🗂️  Fichas de empresa · {len(tickers)} acciones ({sum(t not in age for t in tickers)} sin ficha)")
    rows, done = [], 0
    with ThreadPoolExecutor(WORKERS) as ex:
        futs = {}
        it = iter(tickers)
        for t in it:
            futs[ex.submit(fetch, t)] = t
            if len(futs) >= WORKERS * 4:
                break
        while futs:
            for f in as_completed(list(futs)):
                futs.pop(f)
                r = f.result()
                done += 1
                if r:
                    r["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                    rows.append(r)
                if done % 200 == 0:
                    print(f"  {done}/{len(tickers)} · {len(rows)} ok · {(time.time() - t0) / 60:.0f} min")
                    save(old, rows)
                if (time.time() - t0) / 60 < TIME_BUDGET_MIN:
                    nxt = next(it, None)
                    if nxt:
                        futs[ex.submit(fetch, nxt)] = nxt
                break
    save(old, rows)
    print(f"✅ {OUT}: {len(rows)} fichas actualizadas en {(time.time() - t0) / 60:.0f} min")


def save(old, rows):
    if not rows:
        return
    new = pd.DataFrame(rows)
    df = pd.concat([old[~old["ticker"].isin(new["ticker"])], new], ignore_index=True)
    df.to_csv(OUT, index=False)


if __name__ == "__main__":
    run()

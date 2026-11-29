"""
intel.py — Inteligencia de mercado para la web
==============================================
Recopila cada noche, cada bloque por separado (si una fuente falla, las demás siguen):

  regime     Pulso del mercado + semáforo de régimen (S&P vs MA200, VIX, amplitud)
  rotation   Rotación de sectores: fuerza relativa de ETFs vs S&P (líder/mejorando/…)
  insiders   Compras de insiders: compras en grupo y las más grandes (OpenInsider ← SEC Form 4)
  filings13d Fondos/activistas que pasan del 5% (SEC Schedule 13D, feed oficial EDGAR)
  news       Titulares con sentimiento por sector (noticias de Yahoo vía yfinance)
  catalysts  Resultados en los próximos 14 días del universo
  squeeze    Radar de short squeeze (short interest + precio y volumen girando)
  congress   Compras de congresistas de EE.UU. (datos públicos de House/Senate Stock Watcher)
  crypto     Funding y open interest de perpetuos (OKX, con Binance de respaldo)

Salida: data/intel.json   ·   Uso: python3 intel.py   (después de radar.py)
"""

import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

DATA_DIR = "data"
OUT_JSON = os.path.join(DATA_DIR, "intel.json")
RADAR_JSON = os.path.join("docs", "data", "radar.json")
PROFILES_CSV = os.path.join(DATA_DIR, "profiles.csv")
UNIVERSE_FULL = os.path.join(DATA_DIR, "universe_full.csv")

UA_BROWSER = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
# La SEC pide un User-Agent con contacto. Puedes poner el tuyo en el secret SEC_USER_AGENT.
UA_SEC = (os.environ.get("SEC_USER_AGENT") or "CB Scanner personal research cbscanner@proton.me")

NOW = datetime.now(timezone.utc)


def _get(url, ua=UA_BROWSER, timeout=25, **kw):
    r = requests.get(url, headers={"User-Agent": ua, "Accept": "*/*"}, timeout=timeout, **kw)
    r.raise_for_status()
    return r


def _f(v):
    try:
        x = float(v)
        return None if np.isnan(x) or np.isinf(x) else x
    except (TypeError, ValueError):
        return None


def _r(v, n=4):
    v = _f(v)
    return None if v is None else round(v, n)


def section(name, fn):
    print(f"▶ {name}…")
    try:
        data = fn()
        n = len(data) if isinstance(data, (list, dict)) else "?"
        print(f"  ✅ {name}: {n}")
        return {"ok": True, "error": None, "data": data}
    except Exception as e:
        print(f"  ❌ {name}: {e}")
        return {"ok": False, "error": str(e)[:200], "data": None}


def load_radar():
    try:
        with open(RADAR_JSON) as f:
            return json.load(f)
    except Exception:
        return {"results": []}


def download(tickers, period="2y"):
    import yfinance as yf
    data = yf.download(tickers, period=period, interval="1d", group_by="ticker",
                       auto_adjust=True, progress=False, threads=True)
    out = {}
    for t in tickers:
        try:
            sub = data[t] if isinstance(data.columns, pd.MultiIndex) else data
            sub = sub.dropna(subset=["Close"])
            if len(sub) > 30:
                out[t] = sub
        except Exception:
            pass
    return out


# ═══════════════════════════════════════════════════════════════════
# 1. RÉGIMEN + PULSO
# ═══════════════════════════════════════════════════════════════════
PULSE = [("^GSPC", "S&P 500"), ("^NDX", "Nasdaq 100"), ("^RUT", "Russell 2000"), ("^IBEX", "Ibex 35"),
         ("^STOXX50E", "Euro Stoxx 50"),
         ("BTC-USD", "Bitcoin"), ("GC=F", "Oro ($/onza)"), ("CL=F", "Petróleo WTI"), ("^VIX", "VIX (miedo)"),
         ("^TNX", "Bono EE.UU. 10 años (%)")]


def regime(prices, radar):
    pulse = []
    for t, name in PULSE:
        df = prices.get(t)
        if df is None:
            continue
        c = df["Close"]
        ma200 = c.rolling(200).mean().iloc[-1] if len(c) >= 200 else None
        pulse.append({"ticker": t, "name": name, "value": _r(c.iloc[-1], 4),
                      "chg1d": _r(c.iloc[-1] / c.iloc[-2] - 1), "chg1m": _r(c.iloc[-1] / c.iloc[-22] - 1),
                      "above200": None if ma200 is None else bool(c.iloc[-1] > ma200)})

    spy = prices["SPY"]["Close"]
    ma200 = spy.rolling(200).mean()
    vix = prices["^VIX"]["Close"].iloc[-1] if "^VIX" in prices else None
    stocks = [r for r in radar.get("results", []) if r.get("market") == "Acciones" and r.get("dist200") is not None]
    breadth = float(np.mean([r["dist200"] > 0 for r in stocks])) if stocks else None

    checks = [
        ("S&P sobre su media de 200", bool(spy.iloc[-1] > ma200.iloc[-1])),
        ("Media de 200 del S&P subiendo", bool(ma200.iloc[-1] > ma200.iloc[-21])),
        ("VIX por debajo de 20", bool(vix is not None and vix < 20)),
        ("Más de la mitad de acciones en tendencia", bool(breadth is not None and breadth > 0.5)),
    ]
    pts = int(sum(bool(ok) for _, ok in checks))
    levels = {4: ("ALCISTA", "Riesgo normal: opera largos con tu tamaño completo", 1.0),
              3: ("ALCISTA CON DUDAS", "Largos sí, pero más selectivo", 0.75),
              2: ("MIXTO", "Reduce el tamaño a la mitad; largos y cortos", 0.5),
              1: ("BAJISTA", "Prioriza cortos y liquidez; largos muy pequeños", 0.25),
              0: ("BAJISTA", "Prioriza cortos y liquidez; largos muy pequeños", 0.25)}
    label, advice, mult = levels[pts]
    return {"pulse": pulse, "label": label, "advice": advice, "risk_mult": mult, "points": pts,
            "checks": [{"text": t, "ok": bool(ok)} for t, ok in checks],
            "vix": _r(vix, 2), "breadth": _r(breadth)}


# ═══════════════════════════════════════════════════════════════════
# 2. ROTACIÓN DE SECTORES
# ═══════════════════════════════════════════════════════════════════
def sector_etfs():
    try:
        from sectors import ETFS
        return [e for e in ETFS if e["ticker"] not in ("SPY",)]
    except Exception:
        return [{"ticker": t, "name": n, "group": "Sectorial"} for t, n in
                [("XLK", "Tecnología"), ("XLF", "Financiero"), ("XLE", "Energía"), ("XLV", "Salud"),
                 ("XLI", "Industrial"), ("XLY", "Consumo discrecional"), ("XLP", "Consumo básico"),
                 ("XLU", "Utilities"), ("XLB", "Materiales"), ("XLRE", "Inmobiliario"), ("XLC", "Comunicaciones")]]


def rotation(prices):
    spy = prices["SPY"]["Close"]
    out = []
    for e in sector_etfs():
        df = prices.get(e["ticker"])
        if df is None or len(df) < 130:
            continue
        c = df["Close"]
        b = spy.reindex(c.index).ffill()
        r1, r3, r6 = (c.iloc[-1] / c.iloc[-n] - 1 for n in (22, 64, 127))
        s1, s3 = (b.iloc[-1] / b.iloc[-n] - 1 for n in (22, 64))
        rs1, rs3 = r1 - s1, r3 - s3
        if rs3 >= 0 and rs1 >= 0:
            quad = "Líder"
        elif rs3 < 0 and rs1 >= 0:
            quad = "Mejorando"
        elif rs3 >= 0:
            quad = "Debilitándose"
        else:
            quad = "Rezagado"
        ma200 = c.rolling(200).mean().iloc[-1] if len(c) >= 200 else None
        out.append({"ticker": e["ticker"], "name": e["name"], "group": e.get("group", ""),
                    "ret1m": _r(r1), "ret3m": _r(r3), "ret6m": _r(r6), "rs1m": _r(rs1), "rs3m": _r(rs3),
                    "quadrant": quad, "above200": None if ma200 is None else bool(c.iloc[-1] > ma200)})
    out.sort(key=lambda x: -(x["rs1m"] + x["rs3m"]))
    return out


# ═══════════════════════════════════════════════════════════════════
# 3. INSIDERS (OpenInsider, que agrega los Form 4 de la SEC)
# ═══════════════════════════════════════════════════════════════════
def _money(s):
    s = re.sub(r"[^\d\-.]", "", str(s))
    try:
        return float(s)
    except ValueError:
        return None


def _openinsider(url, kind):
    from io import StringIO
    html = _get(url).text
    tables = pd.read_html(StringIO(html), attrs={"class": "tinytable"})
    if not tables:
        return []
    df = tables[0]
    df.columns = [re.sub(r"\s+", " ", str(c).replace("\xa0", " ")).strip() for c in df.columns]
    out = []
    for _, r in df.iterrows():
        val = _money(r.get("Value"))
        out.append({
            "kind": kind, "ticker": str(r.get("Ticker", "")).strip(),
            "company": str(r.get("Company Name", r.get("Insider Name", ""))).strip(),
            "industry": str(r.get("Industry", "") or "").strip() if "Industry" in df.columns else "",
            "insiders": str(r.get("Ins", r.get("Title", ""))).strip(),
            "filed": str(r.get("Filing Date", "")).strip()[:10], "traded": str(r.get("Trade Date", "")).strip()[:10],
            "price": _money(r.get("Price")), "value": val, "own_change": str(r.get("ΔOwn", "")).strip(),
        })
    return out


def insiders():
    rows = []
    errors = []
    for url, kind in (("http://openinsider.com/latest-cluster-buys", "Compra en grupo"),
                      ("http://openinsider.com/top-insider-purchases-of-the-week", "Compra grande")):
        try:
            rows += _openinsider(url, kind)
        except Exception as e:
            errors.append(str(e))
    if not rows and errors:
        raise RuntimeError("; ".join(errors))
    cutoff = (NOW - timedelta(days=45)).strftime("%Y-%m-%d")
    rows = [r for r in rows if r["traded"] >= cutoff and (r["value"] or 0) < 5e9]   # fuera filas viejas o erróneas
    seen, out = set(), []
    for r in sorted(rows, key=lambda x: -(x["value"] or 0)):
        k = (r["ticker"], r["kind"])
        if r["ticker"] and k not in seen:
            seen.add(k)
            out.append(r)
    return out[:60]


# ═══════════════════════════════════════════════════════════════════
# 4. SCHEDULE 13D (SEC, feed oficial)
# ═══════════════════════════════════════════════════════════════════
def filings13d():
    ns = {"a": "http://www.w3.org/2005/Atom"}
    found = {}
    for form in ("SCHEDULE 13D", "SC 13D"):
        url = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type="
               + requests.utils.quote(form) + "&company=&dateb=&owner=include&start=0&count=100&output=atom")
        try:
            root = ET.fromstring(_get(url, ua=UA_SEC).content)
        except Exception:
            continue
        for e in root.findall("a:entry", ns):
            title = (e.findtext("a:title", default="", namespaces=ns) or "").strip()
            link = e.find("a:link", ns)
            href = link.get("href") if link is not None else ""
            updated = (e.findtext("a:updated", default="", namespaces=ns) or "")[:10]
            m = re.match(r"(.+?) - (.+?) \((\d+)\) \((Subject|Filed by)\)", title)
            if not m:
                continue
            ftype, name, _cik, role = m.groups()
            acc = re.search(r"(\d{10}-\d{2}-\d{6})", href or "")
            key = acc.group(1) if acc else href
            d = found.setdefault(key, {"form": ftype, "date": updated, "url": href, "subject": None, "filer": None})
            d["subject" if role == "Subject" else "filer"] = name.title()
    if not found:
        raise RuntimeError("sin datos del feed de la SEC")
    out = [v for v in found.values() if v["subject"]]
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:40]


# ═══════════════════════════════════════════════════════════════════
# 5. NOTICIAS CON SENTIMIENTO
# ═══════════════════════════════════════════════════════════════════
POS = ["beat", "beats", "surge", "soar", "jump", "rall", "record", "upgrade", "raise", "raised", "approval",
       "approved", "wins", "award", "contract", "growth", "strong", "buyback", "partnership", "breakthrough",
       "outperform", "boost", "expands", "higher", "gain", "bullish", "deal", "accelerat"]
NEG = ["miss", "plunge", "fall", "drop", "downgrade", "cut", "lawsuit", "probe", "investigation", "recall",
       "weak", "slump", "layoff", "bankrupt", "delay", "warn", "lower", "loss", "bearish", "decline",
       "tariff", "sanction", "fraud", "halt", "slows", "crash", "sell-off", "selloff"]
CAT = ["fda", "approval", "contract", "merger", "acquisition", "acquire", "earnings", "guidance", "ipo",
       "spin-off", "split", "pentagon", "defense budget", "rate cut", "fed"]


def _sentiment(title):
    t = title.lower()
    p = sum(w in t for w in POS)
    n = sum(w in t for w in NEG)
    cat = any(w in t for w in CAT)
    tag = "POSITIVO" if p > n else ("NEGATIVO" if n > p else ("CATALIZADOR" if cat else "NEUTRAL"))
    return tag, p - n


def _news_items(ticker):
    import yfinance as yf
    items = yf.Ticker(ticker).news or []
    out = []
    for it in items[:8]:
        c = it.get("content") if isinstance(it.get("content"), dict) else it
        title = c.get("title") or ""
        if not title:
            continue
        link = (c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")
        prov = (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else c.get("publisher")
        date = c.get("pubDate") or ""
        if not date and c.get("providerPublishTime"):
            date = datetime.fromtimestamp(c["providerPublishTime"], timezone.utc).isoformat()
        out.append({"title": title, "url": link or "", "source": prov or "", "date": str(date)[:10]})
    return out


def news(radar):
    targets = [(e["ticker"], e["name"]) for e in sector_etfs()[:30]]
    top = sorted([r for r in radar.get("results", []) if r.get("side") != "NEUTRAL" and r.get("market") == "Acciones"],
                 key=lambda r: -max(r["long_score"], r["short_score"]))[:12]
    targets += [(r["ticker"], r.get("sector") or r["ticker"]) for r in top]
    items, seen, by_sector = [], set(), {}
    for t, sector in targets:
        try:
            for n in _news_items(t):
                if n["title"] in seen:
                    continue
                seen.add(n["title"])
                tag, score = _sentiment(n["title"])
                items.append({**n, "ticker": t, "sector": sector, "tag": tag, "score": score})
                s = by_sector.setdefault(sector, {"sector": sector, "score": 0, "n": 0})
                s["score"] += score
                s["n"] += 1
        except Exception:
            continue
    if not items:
        raise RuntimeError("no se pudieron leer noticias")
    items.sort(key=lambda x: x["date"], reverse=True)
    sectors = sorted(by_sector.values(), key=lambda x: -x["score"])
    return {"items": items[:120], "sectors": sectors}


# ═══════════════════════════════════════════════════════════════════
# 6. CATALIZADORES (resultados próximos)
# ═══════════════════════════════════════════════════════════════════
def _nasdaq_earnings(day):
    r = requests.get("https://api.nasdaq.com/api/calendar/earnings", params={"date": day.strftime("%Y-%m-%d")},
                     headers={"User-Agent": UA_BROWSER, "Accept": "application/json"}, timeout=20)
    r.raise_for_status()
    return ((r.json() or {}).get("data") or {}).get("rows") or []


def catalysts(radar):
    rmap = {r["ticker"]: r for r in radar.get("results", [])}
    today = pd.Timestamp(NOW.date())
    out, seen = [], set()
    for k in range(0, 15):
        day = today + pd.Timedelta(days=k)
        if day.weekday() >= 5:
            continue
        try:
            rows = _nasdaq_earnings(day)
        except Exception:
            continue
        for row in rows:
            t = (row.get("symbol") or "").strip().upper()
            if t not in rmap or t in seen:
                continue
            seen.add(t)
            rr = rmap[t]
            tm = (row.get("time") or "").lower()
            out.append({"ticker": t, "name": rr.get("name") or row.get("name"), "sector": rr.get("sector"),
                        "date": day.strftime("%Y-%m-%d"), "days": k,
                        "when": "antes de abrir" if "pre" in tm else ("tras el cierre" if "after" in tm else ""),
                        "eps_est": row.get("epsForecast"), "short_pct": rr.get("short_pct"),
                        "side": rr.get("side"), "long_score": rr.get("long_score"), "short_score": rr.get("short_score")})
    if not out:   # respaldo: fechas de los fundamentales
        df = pd.read_csv(UNIVERSE_FULL, keep_default_na=False, na_values=[""])
        df["next_earnings_date"] = pd.to_datetime(df["next_earnings_date"], errors="coerce")
        soon = df[(df["next_earnings_date"] >= today) & (df["next_earnings_date"] <= today + pd.Timedelta(days=14))]
        for _, r in soon.iterrows():
            rr = rmap.get(r["ticker"], {})
            out.append({"ticker": r["ticker"], "name": r.get("name"), "sector": r.get("sector"),
                        "date": r["next_earnings_date"].strftime("%Y-%m-%d"), "days": int((r["next_earnings_date"] - today).days),
                        "when": "", "eps_est": None, "short_pct": _r(r.get("short_pct_float"), 1),
                        "side": rr.get("side"), "long_score": rr.get("long_score"), "short_score": rr.get("short_score")})
    out.sort(key=lambda x: x["date"])
    return out


# ═══════════════════════════════════════════════════════════════════
# 7. SHORT SQUEEZE
# ═══════════════════════════════════════════════════════════════════
def _profiles():
    try:
        df = pd.read_csv(PROFILES_CSV, keep_default_na=False, na_values=[""])
        return {r["ticker"]: r for r in df.to_dict("records")}
    except Exception:
        return {}


def squeeze(radar):
    """Nota de squeeze 0-100: combustible (short, días para cubrir, float) + chispa (precio y volumen)."""
    out = []
    prof = _profiles()
    for r in radar.get("results", []):
        if r.get("market") != "Acciones":
            continue
        p = prof.get(r["ticker"]) or {}
        sp = _f(p.get("short_pct_float")) or _f(r.get("short_pct"))
        if sp is None or sp < 10:
            continue
        dtc, fl, ch = _f(p.get("days_to_cover")), _f(p.get("float_shares")), _f(p.get("short_change"))
        fuel, spark, why = 0.0, 0.0, [f"Short {sp:.0f}% del float"]
        fuel += min(30, sp)
        if dtc is not None:
            fuel += 15 if dtc >= 5 else (8 if dtc >= 3 else 0)
            why.append(f"{dtc:.1f} días para cubrir")
        if fl is not None and fl < 50e6:
            fuel += 10 if fl < 20e6 else 6
            why.append(f"Float pequeño: {fl / 1e6:.0f} M acciones")
        if ch is not None:
            if ch > 0.1:
                fuel += 5
                why.append(f"Short subiendo {ch:+.0%} en el mes")
            elif ch < -0.2:
                why.append(f"Short bajando {ch:+.0%}: ya están cubriendo")
        if (r.get("dist200") or -1) > 0:
            spark += 10
            why.append("Sobre la media de 200")
        if (r.get("mom3") or 0) > 0.1:
            spark += 10
            why.append(f"{r['mom3']:+.0%} en 3 meses")
        if (r.get("rel_vol") or 0) >= 2:
            spark += 10
            why.append(f"Volumen {r['rel_vol']:.1f}x lo normal")
        if (r.get("udr") or 0) >= 1.3:
            spark += 5
            why.append(f"Volumen comprador {r['udr']:.1f}x")
        score = round(min(100, fuel + spark))
        stage = "Encendido" if spark >= 20 else ("Calentando" if spark >= 10 else "Solo combustible")
        out.append({"ticker": r["ticker"], "name": r.get("name"), "score": score, "stage": stage,
                    "short_pct": round(sp, 1), "days_to_cover": dtc, "float_m": round(fl / 1e6, 1) if fl else None,
                    "short_change": ch, "price": r.get("price"), "chg1d": r.get("chg1d"), "perf_1m": r.get("perf_1m"),
                    "rel_vol": r.get("rel_vol"), "reasons": why, "tv": r.get("tv"),
                    "long_score": r.get("long_score"), "short_score": r.get("short_score")})
    out.sort(key=lambda x: -x["score"])
    return out[:60]


# ═══════════════════════════════════════════════════════════════════
# 7b. CALENDARIO MACRO Y MIEDO/CODICIA
# ═══════════════════════════════════════════════════════════════════
MACRO_ES = [("cpi", "IPC (inflación)"), ("ppi", "IPP (precios de producción)"), ("non-farm", "Empleo (nóminas no agrícolas)"),
            ("unemployment", "Tasa de paro"), ("federal funds", "Decisión de tipos de la Fed"), ("fomc", "Fed (FOMC)"),
            ("gdp", "PIB"), ("retail sales", "Ventas minoristas"), ("pce", "PCE (inflación de la Fed)"),
            ("ism", "ISM (actividad)"), ("jobless", "Peticiones de paro semanales"), ("consumer confidence", "Confianza del consumidor"),
            ("powell", "Discurso de Powell"), ("jolts", "Ofertas de empleo (JOLTS)"), ("durable", "Pedidos de bienes duraderos")]


def macro():
    out = []
    for url in ("https://nfs.faireconomy.media/ff_calendar_thisweek.json", "https://nfs.faireconomy.media/ff_calendar_nextweek.json"):
        try:
            rows = _get(url).json()
        except Exception:
            continue
        for e in rows:
            if e.get("country") != "USD" or e.get("impact") not in ("High", "Medium"):
                continue
            t = e.get("title", "")
            es = next((v for k, v in MACRO_ES if k in t.lower()), "")
            out.append({"date": str(e.get("date", ""))[:16].replace("T", " "), "title": t, "es": es,
                        "impact": "Alto" if e["impact"] == "High" else "Medio",
                        "forecast": e.get("forecast", ""), "previous": e.get("previous", "")})
    if not out:
        raise RuntimeError("calendario no disponible")
    out.sort(key=lambda x: x["date"])
    return out


CNMV_URLS = ["https://www.cnmv.es/DocPortal/Posiciones-Cortas/NetShortPositions.xls",
             "https://www.cnmv.es/Portal/Consultas/EE/PosicionesCortas.aspx?lang=es"]


def _cnmv_header(t):
    """El Excel de la CNMV trae varias filas de título: busca la fila de cabecera real."""
    keys = ("emisor", "issuer", "sociedad", "tenedor", "holder", "titular")
    for i in range(min(40, len(t))):
        vals = [str(v).lower() for v in t.iloc[i].tolist()]
        if sum(any(k in v for k in keys) for v in vals) >= 2:
            df = t.iloc[i + 1:].copy()
            df.columns = [str(v).strip() for v in t.iloc[i].tolist()]
            return df.dropna(how="all")
    return None


def cnmv_shorts():
    """Posiciones cortas netas ≥ 0,5% publicadas por la CNMV (empresas españolas)."""
    from io import BytesIO, StringIO
    last = None
    for url in CNMV_URLS:
        try:
            r = _get(url, timeout=40)
            if url.endswith(".xls"):
                sheets = pd.read_excel(BytesIO(r.content), sheet_name=None, header=None)
                tables = [_cnmv_header(t) for t in sheets.values()]
            else:
                tables = pd.read_html(StringIO(r.text), flavor="lxml")
            for t in tables:
                if t is None:
                    continue
                cols = {c: str(c).lower() for c in t.columns}
                ce = next((c for c, l in cols.items() if "emisor" in l or "issuer" in l or "sociedad" in l), None)
                ch = next((c for c, l in cols.items() if "tenedor" in l or "holder" in l or "titular" in l), None)
                cp = (next((c for c, l in cols.items() if "%" in l), None)
                      or next((c for c, l in cols.items() if c != ch and ("posici" in l or "position" in l)), None))
                cd = next((c for c, l in cols.items() if "fecha" in l or "date" in l), None)
                if not (ce and ch and cp):
                    continue
                rows = []
                for _, x in t.iterrows():
                    try:
                        pctv = float(str(x[cp]).replace(",", ".").replace("%", ""))
                    except ValueError:
                        continue
                    rows.append({"company": str(x[ce]).strip(), "holder": str(x[ch]).strip(), "pct": pctv,
                                 "date": str(x[cd])[:10] if cd else ""})
                if rows:
                    agg = {}
                    for x in rows:
                        a = agg.setdefault(x["company"], {"company": x["company"], "total": 0.0, "holders": []})
                        a["total"] = round(a["total"] + x["pct"], 2)
                        a["holders"].append({"holder": x["holder"], "pct": x["pct"], "date": x["date"]})
                    return sorted(agg.values(), key=lambda a: -a["total"])
        except Exception as e:
            last = e
    raise RuntimeError(f"CNMV no disponible ({last})")


def feargreed():
    out = {}
    try:
        j = _get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata").json()["fear_and_greed"]
        out["stocks"] = {"score": round(float(j["score"])), "rating": j.get("rating"),
                         "week": round(float(j.get("previous_1_week") or 0)), "month": round(float(j.get("previous_1_month") or 0))}
    except Exception:
        pass
    try:
        j = _get("https://api.alternative.me/fng/?limit=8").json()["data"]
        out["crypto"] = {"score": int(j[0]["value"]), "rating": j[0]["value_classification"], "week": int(j[-1]["value"])}
    except Exception:
        pass
    if not out:
        raise RuntimeError("sin datos")
    return out


# ═══════════════════════════════════════════════════════════════════
# 8. CONGRESISTAS
# ═══════════════════════════════════════════════════════════════════
CONGRESS_SOURCES = [
    ("Cámara", "https://house-stock-watcher-data.s3-us-west-2.amazonaws.com/data/all_transactions.json"),
    ("Senado", "https://senate-stock-watcher-data.s3-us-west-2.amazonaws.com/aggregate/all_transactions.json"),
]


def congress():
    cutoff = NOW.date() - timedelta(days=60)
    out, errors = [], []
    for chamber, url in CONGRESS_SOURCES:
        try:
            rows = _get(url, timeout=60).json()
        except Exception as e:
            errors.append(f"{chamber}: {e}")
            continue
        for t in rows:
            typ = str(t.get("type", "")).lower()
            if "purchase" not in typ:
                continue
            tk = str(t.get("ticker", "")).strip().upper()
            if not tk or tk in ("--", "N/A"):
                continue
            d = pd.to_datetime(t.get("transaction_date"), errors="coerce")
            if pd.isna(d) or d.date() < cutoff:
                continue
            out.append({"chamber": chamber, "who": t.get("representative") or t.get("senator") or "",
                        "ticker": tk, "date": d.strftime("%Y-%m-%d"), "amount": t.get("amount", ""),
                        "party": t.get("party", "")})
    if not out and errors:
        raise RuntimeError("; ".join(errors))
    out.sort(key=lambda x: x["date"], reverse=True)
    counts = pd.Series([x["ticker"] for x in out]).value_counts().head(15) if out else pd.Series(dtype=int)
    return {"trades": out[:80], "most_bought": [{"ticker": k, "n": int(v)} for k, v in counts.items()]}


# ═══════════════════════════════════════════════════════════════════
# 9. CRIPTO: FUNDING Y OPEN INTEREST
# ═══════════════════════════════════════════════════════════════════
COINS = ["BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "ADA", "AVAX", "LINK", "SUI"]


def _okx(coin):
    inst = f"{coin}-USDT-SWAP"
    base = "https://www.okx.com/api/v5/public/"
    fr = _get(base + f"funding-rate?instId={inst}").json()["data"][0]
    hist = _get(base + f"funding-rate-history?instId={inst}&limit=90").json()["data"]
    oi = _get(base + f"open-interest?instType=SWAP&instId={inst}").json()["data"][0]
    rates = [float(h["realizedRate"] if h.get("realizedRate") else h["fundingRate"]) for h in hist]
    return {"funding": float(fr["fundingRate"]), "funding_30d": float(np.mean(rates)) if rates else None,
            "oi_usd": _f(oi.get("oiUsd")), "source": "OKX"}


def _binance_all():
    rows = _get("https://fapi.binance.com/fapi/v1/premiumIndex").json()
    return {r["symbol"].replace("USDT", ""): float(r["lastFundingRate"]) for r in rows if r["symbol"].endswith("USDT")}


def crypto():
    out, bn = [], None
    for c in COINS:
        d = None
        try:
            d = _okx(c)
        except Exception:
            try:
                bn = bn if bn is not None else _binance_all()
                if c in bn:
                    d = {"funding": bn[c], "funding_30d": None, "oi_usd": None, "source": "Binance"}
            except Exception:
                bn = {}
        if not d:
            continue
        f8 = d["funding"]
        f30 = d["funding_30d"]
        if f30 is not None and f30 < 0:
            sig = ("ALCISTA", "Funding medio de 30 días negativo: el mercado está corto y pagando (históricamente, buena zona de compra)")
        elif f8 < 0:
            sig = ("ALCISTA", "Funding negativo: los cortos pagan, posible squeeze al alza")
        elif f8 > 0.0003:
            sig = ("BAJISTA", "Funding muy positivo: largos apalancados, riesgo de liquidaciones")
        else:
            sig = ("NEUTRAL", "Funding normal")
        out.append({"coin": c, "funding_8h": _r(f8, 6), "funding_annual": _r(f8 * 3 * 365),
                    "funding_30d_annual": _r(f30 * 3 * 365) if f30 is not None else None,
                    "oi_usd": d["oi_usd"], "signal": sig[0], "why": sig[1], "source": d["source"]})
    if not out:
        raise RuntimeError("OKX y Binance no responden")
    return out


# ═══════════════════════════════════════════════════════════════════
def run(prices=None, fetchers=None):
    radar = load_radar()
    if prices is None:
        tickers = list(dict.fromkeys([t for t, _ in PULSE] + [e["ticker"] for e in sector_etfs()] + ["SPY", "^VIX"]))
        prices = download(tickers)
    f = fetchers or {}
    out = {
        "scan_date": NOW.isoformat(), "scan_date_human": NOW.strftime("%Y-%m-%d %H:%M"),
        "regime": section("Régimen", lambda: regime(prices, radar)),
        "rotation": section("Rotación de sectores", lambda: rotation(prices)),
        "insiders": section("Insiders", f.get("insiders", insiders)),
        "filings13d": section("SEC 13D", f.get("filings13d", filings13d)),
        "news": section("Noticias", f.get("news", lambda: news(radar))),
        "catalysts": section("Catalizadores", lambda: catalysts(radar)),
        "squeeze": section("Short squeeze", lambda: squeeze(radar)),
        "macro": section("Calendario macro", f.get("macro", macro)),
        "feargreed": section("Miedo y codicia", f.get("feargreed", feargreed)),
        "cnmv": section("Cortos CNMV", f.get("cnmv", cnmv_shorts)),
        "congress": section("Congresistas", f.get("congress", congress)),
        "crypto": section("Cripto derivados", f.get("crypto", crypto)),
    }
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(OUT_JSON, "w") as fh:
        json.dump(out, fh, default=str)
    print(f"✅ {OUT_JSON}")
    return out


if __name__ == "__main__":
    run()
